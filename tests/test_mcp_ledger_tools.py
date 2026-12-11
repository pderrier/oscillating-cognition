"""MCP tools on top of the ledger: paging, sorting, archive."""
import json

import ledger
import memory_manager as mm


def _call(name, args):
    import asyncio
    import mcp_server
    return json.loads(asyncio.run(mcp_server.call_tool(name, args))[0].text)


def test_get_ledger_paging():
    for n in range(7):
        ledger.record("artifact", f"idea {n}", fate="translated", cycle=1)
    page = _call("get_ledger", {"kind": "artifact", "limit": 3, "offset": 6})
    assert page["total"] == 7 and page["count"] == 1 and page["items"][0]["content"] == "idea 0"


def test_get_open_questions_sorted_and_paged():
    mm.add_open_knots([{"text": "low", "stake": "low"}, {"text": "high", "stake": "high"},
                       {"text": "med", "stake": "med"}], cycle=1)
    out = _call("get_open_questions", {"limit": 2})
    assert out["open_questions"] == ["high", "med"] and out["total"] == 3
    assert _call("get_open_questions", {"limit": 2, "offset": 2})["open_questions"] == ["low"]


def test_get_insights_with_translations():
    mm.append_crystallized(["m1", "m2"], cycle=1)
    ledger.record("translation", "t unmerged", fate="translated_unmerged")
    out = _call("get_insights", {"include_translations": True, "limit": 1})
    assert out["insights"] == ["m2"] and out["total"] == 2
    assert out["translations_unmerged"] == ["t unmerged"]


def test_reset_archives_by_default():
    mm.initialize_memory()
    ledger.record("artifact", "keep me", fate="translated")
    out = _call("reset_cognition", {})
    assert "archived to" in out["status"] and out["archived_to"]
    import os
    assert os.path.exists(os.path.join(out["archived_to"], "memory", "ledger.jsonl"))
    assert ledger.items() == []
