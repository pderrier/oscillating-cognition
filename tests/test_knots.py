"""Knot dedup keeps every wording; ranking orders without filtering."""
from unittest.mock import patch

import numpy as np

import memory_manager as mm


def test_exact_duplicate_merges_with_recurrence():
    mm.add_open_knots(["Speed vs safety: shipping weekly raises incident risk"], cycle=1)
    out = mm.add_open_knots(["speed vs safety:  shipping weekly raises incident risk"], cycle=2)
    knots = mm.load_open_knots()
    assert len(knots) == 1 and knots[0]["recurrence"] == 2 and knots[0]["cycle_last"] == 2
    assert out[0]["merged_into"] == knots[0]["id"]


def test_semantic_duplicate_keeps_variant_and_highest_stake():
    mm.add_open_knots([{"text": "Cost vs quality of reviews", "stake": "low"}], cycle=1)
    with patch.object(mm, "_similar", return_value=np.array([[0.95]])):
        mm.add_open_knots([{"text": "Review depth trades off against cost", "stake": "high",
                            "kind": "evidence_resolvable"}], cycle=2)
    [k] = mm.load_open_knots()
    assert k["variants"] == ["Review depth trades off against cost"]
    assert k["stake"] == "high" and k["recurrence"] == 2


def test_distinct_knots_are_not_merged():
    mm.add_open_knots(["A vs B"], cycle=1)
    with patch.object(mm, "_similar", return_value=np.array([[0.4]])):
        mm.add_open_knots(["C vs D"], cycle=1)
    assert len(mm.load_open_knots()) == 2


def test_grades_normalized():
    k = mm.normalize_knot({"text": "x", "stake": "Medium", "kind": "nonsense"})
    assert k["stake"] == "med" and k["kind"] == "trade_off"
    assert mm.normalize_knot("plain")["stake"] == "med"


def test_rank_orders_only():
    knots = [
        {"content": "low old", "stake": "low", "recurrence": 1, "cycle_last": 1, "kind": "trade_off"},
        {"content": "high", "stake": "high", "recurrence": 1, "cycle_last": 1, "kind": "trade_off"},
        {"content": "med recurring", "stake": "med", "recurrence": 3, "cycle_last": 1, "kind": "trade_off"},
        {"content": "med new", "stake": "med", "recurrence": 1, "cycle_last": 5, "kind": "untranslated_metaphor"},
    ]
    ranked = mm.rank_knots(knots)
    assert [k["content"] for k in ranked] == ["high", "med recurring", "med new", "low old"]
    forced = mm.rank_knots(knots, forced=True)
    assert forced[0]["content"] == "med new" and len(forced) == len(knots)


def test_upgrades_110_records():
    mm.save_open_knots([{"content": "old knot", "cycle_added": 0}])
    mm.add_open_knots(["new knot"], cycle=1)
    old, new = mm.load_open_knots()
    assert old["stake"] == "med" and old["variants"] == [] and new["cycle_added"] == 1


def test_archive_then_purge(tmp_path):
    mm.initialize_memory()
    mm.add_open_knots(["x vs y"], cycle=1)
    dest = mm.archive_memory()
    import os
    assert os.path.exists(os.path.join(dest, "memory", "open_knots.json"))
    mm.initialize_memory()
    assert mm.archive_memory(purge=True) == ""
