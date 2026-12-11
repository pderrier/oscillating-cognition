"""Grounding results persist in the ledger; truncated replies are salvaged and kept."""
import json
from unittest.mock import patch

import grounding
import ledger
import memory_manager as mm


def _ground(reply, meta=None):
    with patch.object(grounding, "chat_completion", return_value=(reply, meta or {})), \
         patch("config.resolve_role", return_value=("m", None)):
        return grounding.ground("Q?", [{"content": "insight"}],
                                [{"content": "k low", "stake": "low"}, {"content": "k high", "stake": "high"}],
                                unmerged=[{"id": "tr_1", "content": "pending translation"}])


def test_items_persisted():
    reply = json.dumps({"actions": [{"description": "do x", "rationale": "Q", "effort": "low"}],
                        "experiments": [], "questions": [{"description": "ask y"}], "synthesis": "s"})
    out = _ground(reply)
    assert out["actions"][0]["description"] == "do x"
    rows = ledger.query(kind="grounding_item")["items"]
    assert {r["fate"] for r in rows} == {"grounded"} and len(rows) == 3


def test_truncated_salvaged_and_raw_kept():
    cut = '{"actions": [{"description": "a1"}, {"description": "a2"}], "experiments": [{"descr'
    out = _ground(cut, {"truncated": True})
    assert [a["description"] for a in out["actions"]] == ["a1", "a2"]
    assert out["_meta"]["truncated"] is True
    assert ledger.query(kind="raw_response")["items"][0]["fate"] == "truncated"


def test_prompt_ranks_knots_and_includes_unmerged():
    p = grounding.build_user_prompt("Q?", [], mm.rank_knots([{"content": "k low", "stake": "low"},
                                                           {"content": "k high", "stake": "high"}]),
                                    [{"content": "pending translation"}])
    assert p.index("k high") < p.index("k low")
    assert "TRANSLATIONS NOT YET IN AN INSIGHT" in p and "pending translation" in p
