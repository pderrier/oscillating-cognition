import json
import logging
from config import CC_TEMPERATURE, CC_MAX_TOKENS, CC_PROMPT_FILE, resolve_role
from memory_manager import get_knot_count
from api_client import chat_completion, APIClientError, split_meta
import salvage

logger = logging.getLogger(__name__)


class CritiqueError(Exception):
    """Error during critique."""
    pass


def load_prompt() -> str:
    """Load the convergent critic system prompt."""
    try:
        with open(CC_PROMPT_FILE, "r") as f:
            return f.read()
    except FileNotFoundError:
        raise CritiqueError(f"CC prompt file not found: {CC_PROMPT_FILE}")
    except IOError as e:
        raise CritiqueError(f"Error reading CC prompt file: {e}")


def critique(artifacts: list[dict], context: dict, level: str = None,
             pending: list[dict] = None) -> dict:
    """
    Critique artifacts and produce compressed output.

    Args:
        artifacts: List of artifacts from divergent generator (all of them, ordered)
        context: Dict with 'crystallized' and 'open_knots' lists
        level: Per-call level (low | medium | high) for model and reasoning effort
        pending: Earlier translations not yet folded into a model ({"id", "content"})

    Returns:
        Dict with translations, compressed_models ({"text", "sources"}), new_open_knots
        ({"text", "stake", "kind", "sources"}), next_probe_directions, no_add, selected,
        rejected, accounting, and _meta (truncated, parse_failed, raw)

    Raises:
        CritiqueError: If critique fails after retries
    """
    system_prompt = load_prompt()
    user_prompt = build_user_prompt(artifacts, context, pending)
    model, effort = resolve_role("cc", level)

    try:
        content, meta = split_meta(chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=CC_TEMPERATURE,
            max_tokens=CC_MAX_TOKENS,
            json_response=True,
            model=model,
            reasoning_effort=effort,
            return_meta=True,
        ))
    except APIClientError as e:
        logger.error(f"Critique failed: {e}")
        raise CritiqueError(f"API call failed: {e}") from e

    result, parse_failed = parse_critique_ex(content)
    truncated = bool(meta.get("truncated"))
    if parse_failed:
        logger.warning("Critique reply unparseable; raw reply kept for the ledger")

    result.setdefault("translations", [])
    result.setdefault("compressed_models", [])
    result.setdefault("new_open_knots", [])
    result.setdefault("next_probe_directions", [])
    result.setdefault("no_add", False)
    result["compressed_models"] = [_as_model(m) for m in result["compressed_models"]]
    result["compressed_models"] = [m for m in result["compressed_models"] if m["text"].strip()]
    result["new_open_knots"] = [k for k in result["new_open_knots"] if k]
    sources = {s for m in result["compressed_models"] for s in m["sources"]}
    result.setdefault("selected", sorted(sources))
    result.setdefault("rejected", [t.get("id") for t in result["translations"]
                                   if isinstance(t, dict) and t.get("outcome") == "dropped"])
    result["_meta"] = {"truncated": truncated, "parse_failed": parse_failed,
                       "raw": content if (truncated or parse_failed) else None,
                       "usage": meta.get("usage", {})}
    result["accounting"] = account(artifacts, result, pending)
    a = result["accounting"]
    logger.info(
        f"CC accounting: in={a['in']} translated={a['translated']} unmerged={a['unmerged']} "
        f"knots={a['knots']} dropped={a['dropped']} unaccounted={a['unaccounted']} "
        f"pending_merged={a['pending_merged']} drop_rate={a['drop_rate']} reasons={a['drop_reasons']}"
    )

    return result


def _as_model(m) -> dict:
    if isinstance(m, dict):
        return {"text": str(m.get("text") or m.get("content") or ""),
                "sources": [s for s in m.get("sources", []) if isinstance(s, str)]}
    return {"text": str(m), "sources": []}


def account(artifacts: list[dict], result: dict, pending: list[dict] = None) -> dict:
    """Per-cycle fate of each artifact. Artifacts the critic did not mention count as
    unaccounted (still kept in the ledger) and add to drop_rate with explicit drops."""
    ids = [a.get("id") for a in artifacts]
    by_id = {}
    for t in result.get("translations") or []:
        if isinstance(t, dict) and t.get("id") in ids:
            by_id[t["id"]] = t
    sources = {s for m in result.get("compressed_models", []) for s in _as_model(m)["sources"]}
    model_out = [i for i, t in by_id.items() if t.get("outcome") == "model"]
    knots = sum(1 for t in by_id.values() if t.get("outcome") == "knot")
    dropped = [t for t in by_id.values() if t.get("outcome") not in ("model", "knot")]
    unaccounted = len([i for i in ids if i not in by_id])
    n = len(ids)
    return {
        "in": n,
        "translated": len(model_out),
        "unmerged": len([i for i in model_out if i not in sources]) if sources else 0,
        "knots": knots,
        "dropped": len(dropped),
        "unaccounted": unaccounted,
        "pending_merged": len([p for p in (pending or []) if p.get("id") in sources]),
        "drop_rate": round((len(dropped) + unaccounted) / n, 3) if n else 0.0,
        "drop_reasons": [t.get("reason") or "no reason given" for t in dropped],
    }


def build_user_prompt(artifacts: list[dict], context: dict, pending: list[dict] = None) -> str:
    """Build the user prompt for critique."""
    parts = []

    question = context.get("anchor_topic") or context.get("seed_topic")
    if question:
        parts.append(f"## QUESTION\n{question}\n")

    parts.append("## ARTIFACTS TO EVALUATE (all of them; account for every id)")
    for artifact in artifacts:
        parts.append(f"\n### Artifact: {artifact.get('id', 'unknown')}")
        parts.append(f"Type: {artifact.get('type', 'unknown')}")
        parts.append(f"Content: {artifact.get('content', '')}")
        tags = artifact.get("tags") or []
        if tags:
            parts.append(f"Tags: {', '.join(tags)} (ordering hint only, not a reason to drop)")

    if pending:
        parts.append("\n## PENDING MATERIAL (translated in earlier cycles, not yet in a model; "
                     "cite an id in a model's sources when you fold it in)")
        for p in pending:
            parts.append(f"- {p['id']}: {p['content']}")

    parts.append("\n---")

    if context.get("crystallized"):
        parts.append("\n## EXISTING CRYSTALLIZED MEMORY")
        for i, item in enumerate(context["crystallized"][-5:]):
            parts.append(f"{i+1}. {item.get('content', str(item))}")
    else:
        parts.append("\n## EXISTING CRYSTALLIZED MEMORY\n(empty)")

    knot_count = get_knot_count()
    parts.append(f"\n## OPEN KNOTS (current count: {knot_count}, highest stake first)")
    if context.get("open_knots"):
        for i, knot in enumerate(context["open_knots"]):
            label = f"[{knot.get('stake', 'med')}/{knot.get('kind', 'trade_off')}]"
            parts.append(f"{i+1}. {label} {knot.get('content', str(knot))}")
    else:
        parts.append("(none - YOU MUST create at least 1 new open knot)")

    parts.append("\nTranslate, compress and grade now.")

    return "\n".join(parts)


def parse_critique(content: str) -> dict:
    """Parse the critic reply (salvaging a truncated one); {} if nothing is recoverable."""
    return parse_critique_ex(content)[0]


def parse_critique_ex(content: str) -> tuple[dict, bool]:
    """Parse the critic reply; salvage complete items from a truncated one.
    Returns (result, parse_failed)."""
    data = salvage.loads(content)
    if isinstance(data, dict):
        return data, False
    rescued = salvage.salvage(
        content,
        ["translations", "compressed_models", "new_open_knots", "next_probe_directions",
         "selected", "rejected"],
        bool_keys=("no_add",),
    )
    return rescued, not rescued
