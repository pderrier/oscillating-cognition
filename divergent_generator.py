import json
import random
import logging
from typing import Optional
from config import (
    DG_TEMPERATURE, DG_MAX_TOKENS, DG_ARTIFACT_COUNT,
    DG_PROMPT_FILE, USE_EMBEDDINGS, NOVELTY_REJECTION_THRESHOLD,
    DG_PERTURB, DG_OVERGENERATE, DG_OVERGENERATE_FACTOR, TC_FORCED_DIVERGENCE_TEMP,
    resolve_role,
)
from api_client import chat_completion, APIClientError, split_meta
import ledger
import salvage
from divergence import perturbation, farthest_subset, intra_distance, cross_novelty

logger = logging.getLogger(__name__)

# Module-level embedding history for artifact novelty
_artifact_embeddings_history = []
# Previous call's artifact embeddings and divergence metrics (Tension Controller logging)
_previous_cycle_embeddings = None
_last_divergence: dict = {}


class GenerationError(Exception):
    """Error during artifact generation."""
    pass


def load_prompt() -> str:
    """Load the divergent generator system prompt."""
    try:
        with open(DG_PROMPT_FILE, "r") as f:
            return f.read()
    except FileNotFoundError:
        raise GenerationError(f"DG prompt file not found: {DG_PROMPT_FILE}")
    except IOError as e:
        raise GenerationError(f"Error reading DG prompt file: {e}")


def generate(
    context: dict,
    temperature: float = None,
    artifact_count: int = None,
    level: Optional[str] = None,
    overgenerate: Optional[bool] = None,
    perturb: Optional[bool] = None,
    rng: Optional[random.Random] = None,
) -> list[dict]:
    """
    Generate divergent artifacts from the given context.

    Args:
        context: Dict with 'crystallized' and 'open_knots' lists
        temperature: Divergence level. Sent as API temperature when the model accepts it,
            and scales the prompt perturbation (forced divergence at TC_FORCED_DIVERGENCE_TEMP)
        artifact_count: Override default artifact count
        level: Per-call level (low | medium | high) for model choice
        overgenerate: Ask for DG_OVERGENERATE_FACTOR x artifacts and keep the most distant
            (default: DG_OVERGENERATE, "forced" = only on forced divergence)
        perturb: Add the random prompt perturbation (default: DG_PERTURB)
        rng: Random source (tests, reproducible evals)

    Returns:
        List of artifact dicts with id, type, content, novelty_estimate

    Raises:
        GenerationError: If generation fails after retries
    """
    global _previous_cycle_embeddings, _last_divergence

    if temperature is None:
        temperature = DG_TEMPERATURE
    if artifact_count is None:
        artifact_count = DG_ARTIFACT_COUNT
    if perturb is None:
        perturb = DG_PERTURB
    forced = temperature >= TC_FORCED_DIVERGENCE_TEMP
    if overgenerate is None:
        overgenerate = DG_OVERGENERATE == "always" or (DG_OVERGENERATE == "forced" and forced)
    rng = rng or random.Random()

    requested = artifact_count * max(1, DG_OVERGENERATE_FACTOR) if overgenerate else artifact_count
    model, effort = resolve_role("dg", level)

    system_prompt = load_prompt().format(artifact_count=requested)
    if perturb:
        system_prompt += perturbation(temperature, rng)
    user_prompt = build_user_prompt(context)

    try:
        content, meta = split_meta(chat_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=temperature,
            max_tokens=DG_MAX_TOKENS * (requested // artifact_count if artifact_count else 1),
            json_response=True,
            model=model,
            reasoning_effort=effort,
            return_meta=True,
        ))
    except APIClientError as e:
        logger.error(f"Divergent generation failed: {e}")
        raise GenerationError(f"API call failed: {e}") from e

    artifacts = [a for a in parse_artifacts(content) if isinstance(a, dict)]
    truncated = bool(meta.get("truncated"))
    parse_failed = not artifacts and bool((content or "").strip())

    if not artifacts:
        logger.warning("No artifacts parsed from response; raw reply kept for the ledger")

    # Unique ids across cycles: the critic and the ledger refer to them
    for artifact in artifacts:
        artifact["model_id"] = artifact.get("id")
        artifact["id"] = ledger.new_id("artifact")
        artifact.setdefault("tags", [])

    embeddings = _embed(artifacts) if USE_EMBEDDINGS else None

    front_embeddings = embeddings
    if overgenerate and len(artifacts) > artifact_count:
        # Order, never drop: the farthest subset goes first, the rest follows as reserve.
        keep = farthest_subset(list(range(len(artifacts))), artifact_count, embeddings, rng)
        rest = [i for i in range(len(artifacts)) if i not in keep]
        for i in rest:
            artifacts[i]["tags"].append("overgen_reserve")
        order = list(keep) + rest
        artifacts = [artifacts[i] for i in order]
        if embeddings is not None:
            embeddings = [embeddings[i] for i in order]
            front_embeddings = embeddings[:artifact_count]

    _last_divergence = {
        "model": model,
        "requested": requested,
        "front": min(artifact_count, len(artifacts)),
        "total": len(artifacts),
        "overgenerated": overgenerate,
        "perturbed": bool(perturb and temperature >= 0.8),
        "intra_distance": _round(intra_distance(front_embeddings)),
        "cross_novelty": _round(cross_novelty(front_embeddings, _previous_cycle_embeddings)),
        "truncated": truncated,
        "parse_failed": parse_failed,
        "raw": content if (truncated or parse_failed) else None,
        "usage": meta.get("usage", {}),
    }
    if front_embeddings is not None:
        _previous_cycle_embeddings = front_embeddings

    # Novelty scoring tags and orders (low novelty last); it never removes an artifact.
    if USE_EMBEDDINGS:
        artifacts = score_and_filter_artifacts(artifacts)

    return artifacts


def _round(x):
    return None if x is None else round(x, 3)


def _embed(artifacts: list[dict]):
    """Embeddings of artifact contents, or None if unavailable."""
    if not artifacts:
        return None
    try:
        from embeddings import get_embeddings_batch
        vectors = get_embeddings_batch([a.get("content", "") for a in artifacts])
    except Exception as e:
        logger.warning(f"Embeddings unavailable for divergence selection: {e}")
        return None
    if any(all(v == 0.0 for v in vec[:10]) for vec in vectors):
        return None
    return vectors


def get_last_divergence() -> dict:
    """Divergence metrics of the last generate() call."""
    return dict(_last_divergence)


def score_and_filter_artifacts(
    artifacts: list[dict],
    threshold: float = NOVELTY_REJECTION_THRESHOLD
) -> list[dict]:
    """
    Compute novelty scores for artifacts and filter out repetitive ones.

    Args:
        artifacts: List of artifact dicts
        threshold: Minimum novelty score to keep artifact

    Returns:
        Filtered list of artifacts with novelty_score added
    """
    global _artifact_embeddings_history

    if not artifacts:
        return artifacts

    try:
        from embeddings import get_embeddings_batch, compute_novelty_score

        # Extract content from artifacts
        contents = [a.get("content", "") for a in artifacts]

        # Get embeddings for all artifacts
        embeddings = get_embeddings_batch(contents)

        # Score each artifact against history
        filtered = []
        for artifact, content, embedding in zip(artifacts, contents, embeddings):
            # Check if embedding is valid (not zero vector)
            if all(v == 0.0 for v in embedding[:10]):
                # Keep artifact but mark as unscored
                artifact["novelty_score"] = None
                artifact["novelty_status"] = "unscored"
                filtered.append(artifact)
                continue

            # Compute novelty against history
            novelty = compute_novelty_score(content, _artifact_embeddings_history, embedding)
            artifact["novelty_score"] = round(novelty, 3)

            if novelty >= threshold:
                artifact["novelty_status"] = "novel"
                # Add to history for future comparisons
                _artifact_embeddings_history.append(embedding)
            else:
                artifact["novelty_status"] = "low_novelty"
                artifact.setdefault("tags", []).append("low_novelty")
                logger.info(f"Low-novelty artifact kept, ordered last (novelty={novelty:.3f}): {content[:50]}...")
            filtered.append(artifact)

        # Keep history bounded
        if len(_artifact_embeddings_history) > 50:
            _artifact_embeddings_history = _artifact_embeddings_history[-50:]

        # Stable sort: novel first, low novelty last; nothing removed
        filtered.sort(key=lambda a: a.get("novelty_status") == "low_novelty")
        logger.info(f"Artifacts: {len(filtered)} scored, "
                    f"{sum(a.get('novelty_status') == 'low_novelty' for a in filtered)} low novelty")
        return filtered

    except Exception as e:
        logger.warning(f"Novelty scoring failed, keeping all artifacts: {e}")
        return artifacts


def reset_artifact_history():
    """Reset the artifact embedding history (for new sessions)."""
    global _artifact_embeddings_history, _previous_cycle_embeddings, _last_divergence
    _artifact_embeddings_history = []
    _previous_cycle_embeddings = None
    _last_divergence = {}
    logger.debug("Artifact embedding history reset")


def build_user_prompt(context: dict) -> str:
    """Build the user prompt from context."""
    parts = []

    if context.get("crystallized"):
        parts.append("## CRYSTALLIZED MEMORY (existing compressed structures)")
        for i, item in enumerate(context["crystallized"][-5:]):  # Last 5
            parts.append(f"{i+1}. {item.get('content', str(item))}")
    else:
        parts.append("## CRYSTALLIZED MEMORY\n(empty - this is the first cycle)")

    parts.append("")

    if context.get("open_knots"):
        parts.append("## OPEN KNOTS (unresolved tensions to engage with)")
        for i, knot in enumerate(context["open_knots"]):
            parts.append(f"{i+1}. {knot.get('content', str(knot))}")
    else:
        parts.append("## OPEN KNOTS\n(none yet - generate material that creates tension)")

    if context.get("seed_topic"):
        parts.append(f"\n## SEED TOPIC\n{context['seed_topic']}")

    if context.get("probe_directions"):
        parts.append("\n## SUGGESTED PROBE DIRECTIONS")
        for direction in context["probe_directions"]:
            parts.append(f"- {direction}")

    parts.append("\nGenerate divergent artifacts now.")

    return "\n".join(parts)


def parse_artifacts(content: str) -> list[dict]:
    """Parse LLM response into artifact list; salvage complete items from a truncated reply."""
    data = salvage.loads(content)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("artifacts"), list):
            return data["artifacts"]
        if "type" in data and "content" in data:
            return [data]
        return []
    return salvage.array_items(content, "artifacts") or salvage.array_items(content)
