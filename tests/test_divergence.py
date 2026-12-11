"""Prompt perturbation, farthest-point selection and divergence metrics."""
import random

from divergence import (
    CARDS, PERSONAS, perturbation, farthest_subset, intra_distance, cross_novelty,
)


def _cards_in(text):
    return sum(c in text for c in CARDS)


def test_perturbation_scales_with_level():
    assert perturbation(0.4, random.Random(1)) == ""
    mid = perturbation(0.95, random.Random(1))
    assert _cards_in(mid) == 1 and "domain of" in mid
    forced = perturbation(1.2, random.Random(1))
    assert _cards_in(forced) == 2
    assert any(p in forced for p in PERSONAS)
    assert "mutually incompatible" in forced


def test_perturbation_reproducible():
    assert perturbation(1.2, random.Random(7)) == perturbation(1.2, random.Random(7))


def test_farthest_subset_drops_near_duplicate():
    items = ["a", "a-twin", "b", "anti-a"]
    vecs = [[1, 0], [0.99, 0.1], [0, 1], [-1, 0]]
    assert farthest_subset(items, 3, vecs) == ["a", "b", "anti-a"]


def test_farthest_subset_without_embeddings_samples():
    out = farthest_subset(list(range(10)), 4, None, random.Random(0))
    assert len(out) == 4 and len(set(out)) == 4


def test_farthest_subset_small_input():
    assert farthest_subset([1, 2], 5, None) == [1, 2]


def test_intra_distance():
    assert intra_distance([[1, 0], [0, 1]]) == 1.0
    assert intra_distance([[1, 0]]) is None
    assert intra_distance(None) is None


def test_cross_novelty():
    assert abs(cross_novelty([[1, 0]], [[1, 0]])) < 1e-9
    assert cross_novelty([[0, 1]], [[1, 0]]) == 1.0
    assert cross_novelty([[0, 1]], None) is None
