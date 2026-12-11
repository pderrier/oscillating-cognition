"""Divergent generator: perturbation, over-generation, metrics, JSON-object prompt."""
import json
import random
import pytest
from unittest.mock import patch

import divergent_generator as dgm


def _reply(n=10):
    return json.dumps({"artifacts": [
        {"id": f"a{i}", "type": "metaphor", "content": f"idea {i}"} for i in range(n)
    ]})


@pytest.fixture
def chat():
    dgm.reset_artifact_history()
    with patch.object(dgm, "USE_EMBEDDINGS", False), \
         patch.object(dgm, "DG_PERTURB", True), \
         patch.object(dgm, "DG_OVERGENERATE", "forced"), \
         patch.object(dgm, "DG_OVERGENERATE_FACTOR", 2), \
         patch.object(dgm, "resolve_role", return_value=("m", None)), \
         patch.object(dgm, "chat_completion", return_value=_reply()) as cc:
        yield cc


def _system(chat):
    return chat.call_args.kwargs["messages"][0]["content"]


def test_prompt_asks_for_json_object():
    assert '{"artifacts": [ ... ]}' in dgm.load_prompt().format(artifact_count=3)
    assert "JSON array" not in dgm.load_prompt()


def test_normal_cycle_perturbed_not_overgenerated(chat):
    dgm.generate({}, temperature=0.95, artifact_count=5, rng=random.Random(0))
    assert "exactly 5 artifacts" in _system(chat)
    assert "PERTURBATION" in _system(chat)
    assert chat.call_args.kwargs["temperature"] == 0.95
    assert chat.call_args.kwargs["model"] == "m"
    assert dgm.get_last_divergence()["overgenerated"] is False


def test_forced_divergence_overgenerates_and_trims(chat):
    out = dgm.generate({}, temperature=1.2, artifact_count=5, rng=random.Random(0))
    assert "exactly 10 artifacts" in _system(chat)
    assert len(out) == 5
    d = dgm.get_last_divergence()
    assert d["overgenerated"] and d["requested"] == 10 and d["kept"] == 5


def test_overgenerate_opt_in(chat):
    out = dgm.generate({}, temperature=0.95, artifact_count=5, overgenerate=True, rng=random.Random(0))
    assert len(out) == 5 and "exactly 10 artifacts" in _system(chat)


def test_perturb_off(chat):
    dgm.generate({}, temperature=1.2, artifact_count=5, perturb=False)
    assert "PERTURBATION" not in _system(chat)


def test_metrics_with_embeddings(chat):
    vecs = [[1.0 if j == i else 0.0 for j in range(12)] for i in range(10)]
    with patch.object(dgm, "USE_EMBEDDINGS", True), \
         patch.object(dgm, "_embed", return_value=vecs), \
         patch.object(dgm, "score_and_filter_artifacts", side_effect=lambda a: a):
        dgm.generate({}, temperature=1.2, artifact_count=5, rng=random.Random(0))
        first = dgm.get_last_divergence()
        dgm.generate({}, temperature=0.95, artifact_count=5, rng=random.Random(0))
        second = dgm.get_last_divergence()
    assert first["intra_distance"] == 1.0 and first["cross_novelty"] is None
    assert second["cross_novelty"] is not None
