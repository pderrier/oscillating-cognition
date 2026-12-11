"""
Prompt-level divergence for models with or without a usable temperature.

The divergent generator's "temperature" is a divergence level: it is still sent as the API
temperature when the model accepts it, and it also scales a random perturbation of the prompt.
Over-generation then keeps the most mutually distant candidates.
"""
import itertools
import random
from typing import Optional

import numpy as np

# Original oblique prompts; keep the pool varied, duplicates weaken the effect.
CARDS = [
    "Describe it from the point of view of its own waste product.",
    "Remove the most important part and see what still stands.",
    "Make the idea ten thousand times smaller, then ten thousand times older.",
    "Assume the opposite is already true and widely boring.",
    "Express it only through a failure that someone celebrated.",
    "Use the vocabulary of a trade that disappeared a century ago.",
    "Find what it is secretly negotiating with.",
    "Treat its boundary as the main character.",
    "Ask what it would cost if it were free.",
    "Replace every actor with a slower one.",
    "Describe the silence it leaves behind.",
    "Let the least powerful participant set the rules.",
]
DOMAINS = [
    "mycelial networks", "tidal mechanics", "medieval guild law", "free jazz",
    "immune tolerance", "sea-floor cartography", "beekeeping", "typesetting",
    "plate tectonics", "origami crease patterns", "monastic timekeeping", "lichen symbiosis",
    "railway signalling", "glacier dynamics", "bookbinding", "orbital mechanics",
]
PERSONAS = [
    "a hostile reviewer in 2200", "a child who distrusts adults", "a deep-sea biologist",
    "a forger of maps", "a retired air-traffic controller", "a translator of dead languages",
    "a night-shift baker", "an archivist of failed inventions",
]

HIGH_DIVERGENCE = 0.8
FORCED_DIVERGENCE = 1.1


def perturbation(level: float, rng: Optional[random.Random] = None) -> str:
    """Prompt suffix scaled by divergence level; empty below HIGH_DIVERGENCE."""
    rng = rng or random.Random()
    if level < HIGH_DIVERGENCE:
        return ""
    if level >= FORCED_DIVERGENCE:
        cards = rng.sample(CARDS, 2)
        return (
            "\n\n## PERTURBATION (obey it, never mention it)\n"
            f"- {cards[0]}\n- {cards[1]}\n"
            f"- Draw at least two artifacts from the domain of {rng.choice(DOMAINS)}.\n"
            f"- Voice one artifact as {rng.choice(PERSONAS)}.\n"
            "- Make the artifacts mutually incompatible: no two may share a framing."
        )
    return (
        "\n\n## PERTURBATION (obey it, never mention it)\n"
        f"- {rng.choice(CARDS)}\n"
        f"- Draw at least one artifact from the domain of {rng.choice(DOMAINS)}."
    )


def _unit(vectors) -> np.ndarray:
    m = np.asarray(vectors, dtype=float)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def farthest_subset(items: list, k: int, embeddings=None, rng: Optional[random.Random] = None) -> list:
    """Greedy max-min selection of k items by cosine distance; random sample without embeddings."""
    if len(items) <= k:
        return list(items)
    if embeddings is None:
        return (rng or random.Random()).sample(list(items), k)
    u = _unit(embeddings)
    sim = u @ u.T
    chosen = [0]
    while len(chosen) < k:
        rest = [i for i in range(len(items)) if i not in chosen]
        chosen.append(max(rest, key=lambda i: min(1 - sim[i, j] for j in chosen)))
    return [items[i] for i in sorted(chosen)]


def intra_distance(embeddings) -> Optional[float]:
    """Mean pairwise cosine distance within one cycle's artifacts."""
    if embeddings is None or len(embeddings) < 2:
        return None
    u = _unit(embeddings)
    return float(np.mean([1 - u[i] @ u[j] for i, j in itertools.combinations(range(len(u)), 2)]))


def cross_novelty(embeddings, previous) -> Optional[float]:
    """Mean over artifacts of (1 - max similarity to the previous cycle's artifacts)."""
    if embeddings is None or not len(embeddings) or previous is None or not len(previous):
        return None
    sim = _unit(embeddings) @ _unit(previous).T
    return float(np.mean(1 - sim.max(axis=1)))
