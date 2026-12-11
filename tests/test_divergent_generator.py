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
         patch.object(dgm, "chat_completion", return_value=(_reply(), {"truncated": False})) as cc:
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


def test_forced_divergence_overgenerates_and_keeps_all(chat):
    out = dgm.generate({}, temperature=1.2, artifact_count=5, rng=random.Random(0))
    assert "exactly 10 artifacts" in _system(chat)
    assert len(out) == 10  # ordered, never trimmed
    assert not any("overgen_reserve" in a["tags"] for a in out[:5])
    assert all("overgen_reserve" in a["tags"] for a in out[5:])
    d = dgm.get_last_divergence()
    assert d["overgenerated"] and d["requested"] == 10 and d["front"] == 5 and d["total"] == 10


def test_overgenerate_opt_in(chat):
    out = dgm.generate({}, temperature=0.95, artifact_count=5, overgenerate=True, rng=random.Random(0))
    assert len(out) == 10 and "exactly 10 artifacts" in _system(chat)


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


def test_ids_unique_across_calls(chat):
    a = dgm.generate({}, temperature=0.95, artifact_count=5)
    b = dgm.generate({}, temperature=0.95, artifact_count=5)
    ids = [x["id"] for x in a + b]
    assert len(set(ids)) == len(ids)
    assert a[0]["model_id"] == "a0"


def test_low_novelty_is_tagged_and_ordered_last_not_removed():
    arts = [{"id": "x", "content": "old idea"}, {"id": "y", "content": "new idea"}]
    with patch("embeddings.get_embeddings_batch", return_value=[[1.0] + [0.0] * 11, [0.0, 1.0] + [0.0] * 10]), \
         patch("embeddings.compute_novelty_score", side_effect=[0.01, 0.9]):
        out = dgm.score_and_filter_artifacts(arts)
    assert [a["id"] for a in out] == ["y", "x"]
    assert out[1]["novelty_status"] == "low_novelty" and "low_novelty" in out[1]["tags"]


def test_truncated_reply_salvaged_and_flagged():
    cut = '{"artifacts": [{"type": "image", "content": "one"}, {"type": "image", "content": "two"}, {"type": "ima'
    with patch.object(dgm, "USE_EMBEDDINGS", False), \
         patch.object(dgm, "resolve_role", return_value=("m", None)), \
         patch.object(dgm, "chat_completion", return_value=(cut, {"truncated": True})):
        out = dgm.generate({}, temperature=0.95, artifact_count=5, perturb=False)
    assert [a["content"] for a in out] == ["one", "two"]
    d = dgm.get_last_divergence()
    assert d["truncated"] and d["raw"] == cut


def test_unparseable_reply_kept_as_raw():
    with patch.object(dgm, "USE_EMBEDDINGS", False), \
         patch.object(dgm, "resolve_role", return_value=("m", None)), \
         patch.object(dgm, "chat_completion", return_value=("not json at all", {})):
        assert dgm.generate({}, temperature=0.95, artifact_count=5, perturb=False) == []
    d = dgm.get_last_divergence()
    assert d["parse_failed"] and d["raw"] == "not json at all"
