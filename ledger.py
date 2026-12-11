"""
Append-only ledger: every generated item is recorded with its fate, nothing is deleted.

Records are JSON lines. Item records: {"type": "item", "id", "kind", "content", "fate", "run",
"cycle", "parent_ids", "grades", "tags", "tokens", "ts"}. Fate changes are appended as
{"type": "fate", "id", "fate"} events and folded on read.

Kinds: artifact, translation, model, knot, probe, grounding_item, raw_response.
Fates: crystallized, fed_model:<id>, knot, translated, translated_unmerged, duplicate_of:<id>,
unaccounted, held_no_add, probe, grounded, truncated, parse_failed, pending.
"""
import json
import os
import time
import uuid
from typing import Iterable, Optional

import config

_encoder = None


def count_tokens(text: str) -> int:
    global _encoder
    if not text:
        return 0
    try:
        if _encoder is None:
            import tiktoken
            _encoder = tiktoken.get_encoding("cl100k_base")
        return len(_encoder.encode(text))
    except Exception:
        return max(1, len(text) // 4)


def _path() -> str:
    return config.LEDGER_FILE


def _append(records: Iterable[dict]):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def new_id(kind: str) -> str:
    return f"{kind[:2]}_{uuid.uuid4().hex[:10]}"


def record(kind: str, content, fate: str = "pending", run: Optional[str] = None,
           cycle: Optional[int] = None, parent_ids: Optional[list] = None,
           grades: Optional[dict] = None, tags: Optional[list] = None,
           item_id: Optional[str] = None) -> str:
    """Append one item; returns its id."""
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    rid = item_id or new_id(kind)
    _append([{
        "type": "item", "id": rid, "kind": kind, "content": text, "fate": fate,
        "run": run, "cycle": cycle, "parent_ids": parent_ids or [], "grades": grades or {},
        "tags": tags or [], "tokens": count_tokens(text), "ts": time.time(),
    }])
    return rid


def set_fate(item_id: str, fate: str):
    _append([{"type": "fate", "id": item_id, "fate": fate, "ts": time.time()}])


def set_fates(pairs: Iterable[tuple]):
    _append([{"type": "fate", "id": i, "fate": f, "ts": time.time()} for i, f in pairs])


def items() -> list[dict]:
    """All item records with their latest fate, in write order."""
    path = _path()
    if not os.path.exists(path):
        return []
    by_id, order = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("type") == "item":
                by_id[r["id"]] = r
                order.append(r["id"])
            elif r.get("type") == "fate" and r.get("id") in by_id:
                by_id[r["id"]]["fate"] = r["fate"]
    return [by_id[i] for i in order]


STAKE_RANK = {"high": 0, "med": 1, "medium": 1, "low": 2}


def query(kind: Optional[str] = None, fate: Optional[str] = None, cycle: Optional[int] = None,
          run: Optional[str] = None, sort: str = "recent", limit: Optional[int] = None,
          offset: int = 0) -> dict:
    """Filter by fields the caller asked for, sort, then page. Paging never hides the total."""
    rows = items()
    if kind:
        rows = [r for r in rows if r["kind"] == kind]
    if fate:
        rows = [r for r in rows if r["fate"] == fate or r["fate"].startswith(fate + ":")]
    if cycle is not None:
        rows = [r for r in rows if r.get("cycle") == cycle]
    if run:
        rows = [r for r in rows if r.get("run") == run]
    if sort == "oldest":
        pass
    elif sort == "stake":
        rows = sorted(rows, key=lambda r: (STAKE_RANK.get(r["grades"].get("stake"), 1), -r["ts"]))
    else:
        rows = list(reversed(rows))
    total = len(rows)
    page = rows[offset: offset + limit] if limit else rows[offset:]
    return {"total": total, "offset": offset, "count": len(page), "items": page}


def report(run: Optional[str] = None, cycle: Optional[int] = None) -> dict:
    """Fate breakdown (counts and tokens) and compression ratio for a run or cycle."""
    rows = [r for r in items()
            if (run is None or r.get("run") == run) and (cycle is None or r.get("cycle") == cycle)]
    fates: dict = {}
    for r in rows:
        if r["kind"] == "raw_response":
            continue
        key = r["fate"].split(":")[0]
        f = fates.setdefault(key, {"count": 0, "tokens": 0})
        f["count"] += 1
        f["tokens"] += r["tokens"]
    generated = sum(f["tokens"] for f in fates.values())
    crystallized = sum(r["tokens"] for r in rows if r["kind"] == "model" and r["fate"] == "crystallized")
    unparsed = sum(r["tokens"] for r in rows if r["kind"] == "raw_response")
    return {
        "fates": fates,
        "generated_tokens": generated,
        "raw_kept_tokens": unparsed,
        "compression_ratio": round(crystallized / generated, 3) if generated else None,
    }
