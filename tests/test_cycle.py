"""cycle.run_cycle: every item lands in the ledger with its fate."""
from unittest.mock import patch

import pytest

import cycle
import ledger
import memory_manager as mm
from tension_controller import TensionController


def _arts():
    return [
        {"id": "a1", "type": "metaphor", "content": "glass river", "tags": []},
        {"id": "a2", "type": "image", "content": "slow bells", "tags": []},
        {"id": "a3", "type": "frame", "content": "inverted map", "tags": []},
        {"id": "a4", "type": "image", "content": "glass river again", "tags": ["overgen_reserve"]},
        {"id": "a5", "type": "frame", "content": "echo", "tags": ["low_novelty"]},
    ]


def _crit(no_add=False, extra_sources=()):
    return {
        "translations": [
            {"id": "a1", "source": "glass river", "translation": "release flow is visible", "outcome": "model"},
            {"id": "a2", "source": "slow bells", "translation": "cadence signals", "outcome": "model"},
            {"id": "a3", "source": "inverted map", "translation": "", "outcome": "knot"},
            {"id": "a4", "outcome": "dropped", "reason": "duplicate of a1"},
        ],
        "compressed_models": [{"text": "glass river → make releases visible", "sources": ["a1", *extra_sources]}],
        "new_open_knots": [{"text": "We don't yet know how inverted map maps to planning", "stake": "high",
                            "kind": "untranslated_metaphor"}],
        "next_probe_directions": ["P1"],
        "no_add": no_add,
        "accounting": {"in": 5},
    }


def _run(arts, crit, raw=None):
    div = {"raw": raw, "truncated": bool(raw)}
    with patch("divergent_generator.generate", return_value=arts), \
         patch("divergent_generator.get_last_divergence", return_value=div), \
         patch("convergent_critic.critique", return_value=crit):
        return cycle.run_cycle(TensionController(use_embeddings=False), [], seed_topic="Q")


@pytest.fixture
def run():
    mm.initialize_memory()
    cycle.start_run("How should we release?")


def _fates(kind):
    return {r["content"]: r["fate"] for r in ledger.items() if r["kind"] == kind}


def test_every_fate_recorded(run):
    r = _run(_arts(), _crit())
    arts = {r_["id"]: r_["fate"] for r_ in ledger.items() if r_["kind"] == "artifact"}
    assert arts == {"a1": "translated", "a2": "translated", "a3": "knot",
                    "a4": "dropped:duplicate of a1", "a5": "unaccounted"}
    low = [x for x in ledger.items() if x["id"] == "a5"][0]
    assert "low_novelty" in low["tags"]  # kept, just ordered last

    model_id = [x for x in ledger.items() if x["kind"] == "model"][0]["id"]
    tr = _fates("translation")
    assert tr["glass river → release flow is visible"] == f"fed_model:{model_id}"
    assert tr["slow bells → cadence signals"] == "translated_unmerged"
    assert tr["inverted map"] == "knot"
    assert _fates("model") == {"glass river → make releases visible": "crystallized"}
    assert list(_fates("knot").values()) == ["knot"]
    assert _fates("probe") == {"P1": "probe"}
    assert mm.load_state()["probes"] == ["P1"] and r["cycle"] == 1
    assert mm.load_crystallized()[0]["cycle_added"] == 1
    assert r["ledger"]["fates"]["translated_unmerged"]["count"] == 1


def test_unmerged_translation_is_reoffered_then_folded(run):
    _run(_arts(), _crit())
    pending = cycle.pending_translations()
    assert [p["content"] for p in pending] == ["slow bells → cadence signals"]
    seen = {}

    def critique(artifacts, context, level=None, pending=None):
        seen["pending"] = pending
        return _crit(extra_sources=[pending[0]["id"]])

    with patch("divergent_generator.generate", return_value=[dict(a, id=a["id"] + "b") for a in _arts()]), \
         patch("divergent_generator.get_last_divergence", return_value={}), \
         patch("convergent_critic.critique", side_effect=critique):
        cycle.run_cycle(TensionController(use_embeddings=False), [])
    assert seen["pending"][0]["content"] == "slow bells → cadence signals"
    folded = [x for x in ledger.items() if x["id"] == pending[0]["id"]][0]
    assert folded["fate"].startswith("fed_model:")


def test_no_add_holds_instead_of_discarding(run):
    _run(_arts(), _crit(no_add=True))
    assert mm.load_crystallized() == [] and mm.load_open_knots() == []
    assert set(_fates("model").values()) == {"held_no_add"}
    assert set(_fates("knot").values()) == {"held_no_add"}


def test_raw_replies_kept(run):
    crit = _crit()
    crit["_meta"] = {"raw": "{broken", "parse_failed": True, "truncated": False}
    _run(_arts(), crit, raw='{"artifacts": [{"content": "cut')
    raws = {r["fate"] for r in ledger.items() if r["kind"] == "raw_response"}
    assert raws == {"truncated", "parse_failed"}


def test_probes_come_from_critic_then_ranked_knots(run):
    mm.add_open_knots([{"text": "low k", "stake": "low"}, {"text": "high k", "stake": "high"}], cycle=0)
    mm.save_state({**mm.load_state(), "probes": ["critic probe"]})
    captured = {}

    def gen(context, **kw):
        captured["probes"] = context.get("probe_directions")
        captured["knots"] = [k["content"] for k in context["open_knots"]]
        return _arts()

    with patch("divergent_generator.generate", side_effect=gen), \
         patch("divergent_generator.get_last_divergence", return_value={}), \
         patch("convergent_critic.critique", return_value=_crit()):
        cycle.run_cycle(TensionController(use_embeddings=False), [])
    assert captured["probes"] == ["critic probe", "high k", "low k"]
    assert captured["knots"] == ["high k", "low k"]
