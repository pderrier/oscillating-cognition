import json
import os
from typing import Any
import shutil
import time
import config
from config import CRYSTALLIZED_FILE, OPEN_KNOTS_FILE, SCRATCH_FILE, MEMORY_DIR, SCRATCH_DIR


def _ensure_dirs():
    """Create memory and scratch directories if they don't exist."""
    os.makedirs(MEMORY_DIR, exist_ok=True)
    os.makedirs(SCRATCH_DIR, exist_ok=True)


def _load_json(filepath: str, default: Any = None) -> Any:
    """Load JSON file, returning default if file doesn't exist."""
    if default is None:
        default = []
    try:
        with open(filepath, "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _save_json(filepath: str, data: Any):
    """Save data to JSON file."""
    _ensure_dirs()
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# Crystallized Memory (persistent compressed structures)
def load_crystallized() -> list[dict]:
    """Load crystallized memory - compressed, validated structures."""
    return _load_json(CRYSTALLIZED_FILE, [])


def save_crystallized(data: list[dict]):
    """Save crystallized memory."""
    _save_json(CRYSTALLIZED_FILE, data)


def append_crystallized(models: list, cycle: int = None) -> list[dict]:
    """Append compressed models (strings or {"text", "sources", "id"}); returns the stored items."""
    current = load_crystallized()
    added = []
    for model in models:
        if isinstance(model, dict):
            item = {"content": model.get("text") or model.get("content", ""),
                    "sources": model.get("sources", []), "id": model.get("id")}
        else:
            item = {"content": model}
        item["cycle_added"] = cycle
        current.append(item)
        added.append(item)
    save_crystallized(current)
    return added


# Open Knots (persistent unresolved tensions)
def load_open_knots() -> list[dict]:
    """Load open knots - unresolved tensions that must be preserved."""
    return _load_json(OPEN_KNOTS_FILE, [])


def save_open_knots(data: list[dict]):
    """Save open knots."""
    _save_json(OPEN_KNOTS_FILE, data)


STAKES = ("high", "med", "low")
KINDS = ("trade_off", "evidence_resolvable", "untranslated_metaphor")


def normalize_knot(knot) -> dict:
    """Knot from the critic: a string or {"text", "stake", "kind", "sources"}."""
    if isinstance(knot, dict):
        text = knot.get("text") or knot.get("content") or ""
        stake = str(knot.get("stake", "med")).lower()
        kind = str(knot.get("kind", "trade_off")).lower()
        sources = knot.get("sources", [])
    else:
        text, stake, kind, sources = str(knot), "med", "trade_off", []
    stake = "med" if stake == "medium" else stake
    return {"content": text, "stake": stake if stake in STAKES else "med",
            "kind": kind if kind in KINDS else "trade_off", "sources": sources}


def _similar(texts_a: list[str], texts_b: list[str]):
    """Cosine similarity matrix via embeddings, or None (caller falls back to exact match)."""
    if not config.USE_EMBEDDINGS or not texts_a or not texts_b:
        return None
    try:
        import numpy as np
        from embeddings import get_embeddings_batch
        a = np.asarray(get_embeddings_batch(texts_a), dtype=float)
        b = np.asarray(get_embeddings_batch(texts_b), dtype=float)
        if not a.any() or not b.any():
            return None
        a /= np.linalg.norm(a, axis=1, keepdims=True) + 1e-12
        b /= np.linalg.norm(b, axis=1, keepdims=True) + 1e-12
        return a @ b.T
    except Exception:
        return None


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def add_open_knots(knots: list, cycle: int = None) -> list[dict]:
    """Add knots; a knot close to an existing one (cosine >= KNOT_DEDUP_THRESHOLD, or same text)
    merges into it: its wording is kept in "variants", recurrence grows, stake keeps the highest.
    Returns [{"knot": stored knot, "merged_into": id or None}] in input order."""
    current = load_open_knots()
    for k in current:  # upgrade 1.1.0 records
        k.setdefault("id", f"kn_{len(current)}_{hash(k.get('content', '')) & 0xffffff:x}")
        k.setdefault("stake", "med")
        k.setdefault("kind", "trade_off")
        k.setdefault("variants", [])
        k.setdefault("recurrence", 1)
        k.setdefault("cycle_last", k.get("cycle_added"))
    new = [normalize_knot(k) for k in knots]
    new = [k for k in new if k["content"].strip()]
    sim = _similar([k["content"] for k in new], [k["content"] for k in current])
    outcomes = []
    for i, k in enumerate(new):
        target = None
        for j, old in enumerate(current):
            same = _norm(old["content"]) == _norm(k["content"]) or any(
                _norm(v) == _norm(k["content"]) for v in old["variants"])
            close = sim is not None and j < sim.shape[1] and sim[i, j] >= config.KNOT_DEDUP_THRESHOLD
            if same or close:
                target = old
                break
        if target is not None:
            if _norm(k["content"]) != _norm(target["content"]) and all(
                    _norm(v) != _norm(k["content"]) for v in target["variants"]):
                target["variants"].append(k["content"])
            target["recurrence"] += 1
            target["cycle_last"] = cycle
            if STAKES.index(k["stake"]) < STAKES.index(target["stake"]):
                target["stake"] = k["stake"]
            target["sources"] = list(dict.fromkeys(target.get("sources", []) + k["sources"]))
            outcomes.append({"knot": target, "merged_into": target["id"]})
        else:
            item = {**k, "id": f"kn_{int(time.time() * 1000) % 10**10}_{i}", "variants": [],
                    "recurrence": 1, "cycle_added": cycle, "cycle_last": cycle}
            current.append(item)
            outcomes.append({"knot": item, "merged_into": None})
    save_open_knots(current)
    return outcomes


def rank_knots(knots: list[dict], forced: bool = False) -> list[dict]:
    """Order only, never filter: stake, then recurrence, then recency.
    Under forced divergence, untranslated metaphors come first."""
    def key(k):
        stake = STAKES.index(k.get("stake", "med")) if k.get("stake", "med") in STAKES else 1
        recency = k.get("cycle_last") if isinstance(k.get("cycle_last"), int) else -1
        first = 0 if (forced and k.get("kind") == "untranslated_metaphor") else 1
        return (first, stake, -k.get("recurrence", 1), -recency)
    return sorted(knots, key=key)


def get_knot_count() -> int:
    """Return count of active open knots."""
    return len(load_open_knots())


# Scratch Memory (volatile per-cycle data)
def write_scratch(data: dict):
    """Write current cycle data to scratch."""
    _save_json(SCRATCH_FILE, data)


def load_scratch() -> dict:
    """Load last cycle scratch data."""
    return _load_json(SCRATCH_FILE, {})


def clear_scratch():
    """Clear scratch memory."""
    if os.path.exists(SCRATCH_FILE):
        os.remove(SCRATCH_FILE)


# Run state (persists the seed, cycle counter and probe directions across restarts)
def load_state() -> dict:
    return _load_json(config.STATE_FILE, {})


def save_state(state: dict):
    _save_json(config.STATE_FILE, state)


# Context Building
def build_context(forced: bool = False) -> dict:
    """Context from memory; knots ranked (all of them, only reordered)."""
    return {
        "crystallized": load_crystallized(),
        "open_knots": rank_knots(load_open_knots(), forced=forced)
    }


def archive_memory(purge: bool = False) -> str:
    """Move memory/ and scratch/ to archive/<timestamp>/ (or delete them when purge=True)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(config.ARCHIVE_DIR, stamp)
    for d in (config.MEMORY_DIR, config.SCRATCH_DIR):
        if not os.path.exists(d):
            continue
        if purge:
            shutil.rmtree(d)
        else:
            os.makedirs(dest, exist_ok=True)
            shutil.move(d, os.path.join(dest, os.path.basename(d)))
    return "" if purge else dest


# Initialization
def initialize_memory():
    """Initialize empty memory files if they don't exist."""
    _ensure_dirs()
    if not os.path.exists(CRYSTALLIZED_FILE):
        save_crystallized([])
    if not os.path.exists(OPEN_KNOTS_FILE):
        save_open_knots([])
    clear_scratch()
