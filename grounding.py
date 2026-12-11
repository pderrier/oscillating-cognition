"""
Grounding phase: transform abstract insights into actionable proposals.

Takes crystallized insights and open knots, and generates concrete
actions, experiments, and questions in the context of the original seed.
"""
import json
import logging
from config import (
    CC_TEMPERATURE, CC_MAX_TOKENS, GROUNDING_MAX_TOKENS,
    BASE_DIR
)
from api_client import chat_completion, APIClientError, split_meta
import salvage

logger = logging.getLogger(__name__)

GROUNDING_PROMPT_FILE = BASE_DIR / "prompts" / "grounding_prompt.txt"

GROUNDING_MODES = {
    "default": BASE_DIR / "prompts" / "grounding_prompt.txt",
    "policy": BASE_DIR / "prompts" / "grounding_prompt.txt",
    "essay": BASE_DIR / "prompts" / "grounding_essay.txt",
    "strategy": BASE_DIR / "prompts" / "grounding_strategy.txt",
    "hypotheses": BASE_DIR / "prompts" / "grounding_hypotheses.txt",
    "provocations": BASE_DIR / "prompts" / "grounding_provocations.txt",
}


class GroundingError(Exception):
    """Error during grounding phase."""
    pass


# Appended to every mode: insights and knots may still be metaphorical; translate them first.
GROUNDING_ANCHOR = """

## TRANSLATE FIRST

Before proposing anything, restate each insight and open knot in the seed topic's own domain
terms (what it means for the people, decisions and measures the seed is about). Build every
proposal and rationale on those restatements and reference the seed directly. A rationale that
only quotes a metaphor is invalid.

Open knots are listed highest stake first: address them in that order. Knots marked
evidence_resolvable lead the experiments. Translations not yet in an insight are material too.
"""


def load_prompt(mode: str = "default") -> str:
    """Load the grounding system prompt for the given mode.

    Args:
        mode: Grounding mode name. One of: default, policy, essay,
              strategy, hypotheses, provocations.

    Returns:
        The system prompt text.

    Raises:
        GroundingError: If the mode is unknown or the file cannot be read.
    """
    if mode not in GROUNDING_MODES:
        available = ", ".join(sorted(GROUNDING_MODES.keys()))
        raise GroundingError(
            f"Unknown grounding mode '{mode}'. Available modes: {available}"
        )
    prompt_file = GROUNDING_MODES[mode]
    try:
        with open(prompt_file, "r") as f:
            return f.read() + GROUNDING_ANCHOR
    except FileNotFoundError:
        raise GroundingError(f"Grounding prompt file not found: {prompt_file}")
    except IOError as e:
        raise GroundingError(f"Error reading grounding prompt file: {e}")


def ground(
    seed_topic: str,
    crystallized: list[dict],
    open_knots: list[dict],
    temperature: float = None,
    mode: str = "default",
    level: str = None,
    unmerged: list[dict] = None,
    persist: bool = True,
) -> dict:
    """
    Ground abstract insights into actionable proposals.

    Args:
        seed_topic: The original topic that started the exploration
        crystallized: List of crystallized insight dicts
        open_knots: List of open knot dicts (all of them; ranked here, never filtered)
        temperature: Override temperature (default: same as CC)
        mode: Grounding mode — one of: default, policy, essay,
              strategy, hypotheses, provocations
        level: Per-call level (low | medium | high) for model and reasoning effort
        unmerged: Translations never folded into a model ({"id", "content"})
        persist: Record the result in the ledger

    Returns:
        Dict with grounding results (structure varies by mode)

    Raises:
        GroundingError: If grounding fails
    """
    if temperature is None:
        temperature = CC_TEMPERATURE

    if not seed_topic:
        raise GroundingError("Seed topic is required for grounding")

    from memory_manager import rank_knots
    system_prompt = load_prompt(mode)
    user_prompt = build_user_prompt(seed_topic, crystallized, rank_knots(open_knots), unmerged)
    from config import resolve_role
    model, effort = resolve_role("grounding", level)

    try:
        content, meta = split_meta(chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=temperature,
            max_tokens=GROUNDING_MAX_TOKENS,
            json_response=True,
            model=model,
            reasoning_effort=effort,
            return_meta=True,
        ))
    except APIClientError as e:
        logger.error(f"Grounding failed: {e}")
        raise GroundingError(f"API call failed: {e}") from e

    result, parse_failed = parse_grounding_ex(content)
    truncated = bool(meta.get("truncated"))

    # Ensure required fields
    result.setdefault("actions", [])
    result.setdefault("experiments", [])
    result.setdefault("questions", [])
    result.setdefault("synthesis", "")

    if persist:
        _persist(seed_topic, mode, result, content if (truncated or parse_failed) else None,
                 "truncated" if truncated else "parse_failed")
    if truncated or parse_failed:
        result["_meta"] = {"truncated": truncated, "parse_failed": parse_failed}

    return result


def _persist(seed: str, mode: str, result: dict, raw: str, raw_fate: str):
    import ledger
    from memory_manager import load_state
    state = load_state()
    run, cycle = state.get("run"), state.get("cycle")
    for section in ("actions", "experiments", "questions"):
        for item in result.get(section, []):
            ledger.record("grounding_item", item, fate="grounded", run=run, cycle=cycle,
                          tags=[section, mode], grades={"seed": seed[:200]})
    if result.get("synthesis"):
        ledger.record("grounding_item", result["synthesis"], fate="grounded", run=run,
                      cycle=cycle, tags=["synthesis", mode])
    if raw:
        ledger.record("raw_response", raw, fate=raw_fate, run=run, cycle=cycle, tags=["grounding"])


def build_user_prompt(
    seed_topic: str,
    crystallized: list[dict],
    open_knots: list[dict],
    unmerged: list[dict] = None,
) -> str:
    """Build the user prompt for grounding."""
    parts = []

    parts.append(f"## ORIGINAL SEED TOPIC\n{seed_topic}")
    parts.append("")

    if crystallized:
        parts.append("## CRYSTALLIZED INSIGHTS")
        for i, item in enumerate(crystallized):
            content = item.get("content", str(item))
            parts.append(f"{i+1}. {content}")
    else:
        parts.append("## CRYSTALLIZED INSIGHTS\n(none)")

    parts.append("")

    if open_knots:
        parts.append("## OPEN KNOTS (unresolved tensions, highest stake first)")
        for i, knot in enumerate(open_knots):
            content = knot.get("content", str(knot))
            label = f"[{knot.get('stake', 'med')}/{knot.get('kind', 'trade_off')}]"
            recur = f" (raised {knot['recurrence']}x)" if knot.get("recurrence", 1) > 1 else ""
            parts.append(f"{i+1}. {label}{recur} {content}")
    else:
        parts.append("## OPEN KNOTS\n(none)")

    if unmerged:
        parts.append("")
        parts.append("## TRANSLATIONS NOT YET IN AN INSIGHT")
        for i, t in enumerate(unmerged):
            parts.append(f"{i+1}. {t.get('content', str(t))}")

    parts.append("\nGround these insights into actionable proposals for the seed topic.")

    return "\n".join(parts)


def parse_grounding(content: str) -> dict:
    """Parse the grounding reply (salvaging a truncated one); {} if nothing is recoverable."""
    return parse_grounding_ex(content)[0]


def parse_grounding_ex(content: str) -> tuple[dict, bool]:
    """Parse the grounding reply; salvage complete items from a truncated one.
    Returns (result, parse_failed)."""
    data = salvage.loads(content)
    if isinstance(data, dict):
        return data, False
    rescued = salvage.salvage(content, ["actions", "experiments", "questions"],
                              string_keys=("synthesis",))
    if not rescued:
        logger.warning("Failed to parse grounding response; raw reply kept for the ledger")
    return rescued, not rescued


def format_grounding_result(result: dict) -> str:
    """Format grounding result for display."""
    lines = []

    if result.get("synthesis"):
        lines.append("## Synthesis")
        lines.append(result["synthesis"])
        lines.append("")

    if result.get("actions"):
        lines.append("## Actions")
        for i, action in enumerate(result["actions"], 1):
            desc = action.get("description", str(action))
            effort = action.get("effort", "?")
            rationale = action.get("rationale", "")
            lines.append(f"{i}. [{effort}] {desc}")
            if rationale:
                lines.append(f"   → {rationale}")
        lines.append("")

    if result.get("experiments"):
        lines.append("## Experiments")
        for i, exp in enumerate(result["experiments"], 1):
            desc = exp.get("description", str(exp))
            effort = exp.get("effort", "?")
            rationale = exp.get("rationale", "")
            lines.append(f"{i}. [{effort}] {desc}")
            if rationale:
                lines.append(f"   → {rationale}")
        lines.append("")

    if result.get("questions"):
        lines.append("## Questions")
        for i, q in enumerate(result["questions"], 1):
            desc = q.get("description", str(q))
            effort = q.get("effort", "?")
            rationale = q.get("rationale", "")
            lines.append(f"{i}. [{effort}] {desc}")
            if rationale:
                lines.append(f"   → {rationale}")

    return "\n".join(lines)
