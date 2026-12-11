#!/usr/bin/env python3
"""
Oscillating Cognition MCP Server

Exposes the oscillating cognition system as tools for AI agents. Nothing generated is
discarded: every item is recorded in the ledger with its fate (see ledger.py, get_ledger).
"""

import json
import asyncio
import time
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

import ledger
from config import VERSION
from memory_manager import (
    initialize_memory, load_crystallized, load_open_knots, get_knot_count, rank_knots,
    archive_memory,
)
from cycle import run_cycle as _run_cycle, start_run, current_seed as _stored_seed, pending_translations
from tension_controller import TensionController
from grounding import ground as do_ground

# Process state (seed, cycle counter and probes persist in memory/state.json)
tc = TensionController()
history_texts = []

app = Server("oscillating-cognition", version=VERSION)


def run_cycle(seed_topic: str = None, temperature: float = None,
              level: str = None, overgenerate: bool = None) -> dict:
    """Run a single oscillation cycle (see cycle.run_cycle)."""
    r = _run_cycle(tc, history_texts, seed_topic=seed_topic, temperature=temperature,
                   level=level, overgenerate=overgenerate)
    return {k: r[k] for k in ("cycle", "temperature", "divergence", "critic", "artifacts_generated",
                              "artifacts_selected", "new_models", "new_knots", "silence",
                              "metrics", "ledger")}


def _models(level: str = None) -> dict:
    from config import resolve_role
    return {role: resolve_role(role, level)[0] for role in ("dg", "cc", "grounding")}


def _text(payload) -> list:
    return [TextContent(type="text", text=json.dumps(payload, indent=2, ensure_ascii=False))]


def _page(rows: list, arguments: dict) -> tuple[list, dict]:
    offset = int(arguments.get("offset") or 0)
    limit = arguments.get("limit")
    page = rows[offset: offset + int(limit)] if limit else rows[offset:]
    return page, {"total": len(rows), "offset": offset, "count": len(page)}


def _ground(seed: str, level: str = None, include_unmerged: bool = True) -> dict:
    unmerged = pending_translations(limit=None) if include_unmerged else None
    return do_ground(seed, load_crystallized(), load_open_knots(), level=level, unmerged=unmerged)


def _cycles_summary(results: list) -> dict:
    return {
        "divergence": [r["divergence"] for r in results],
        "critic": [r["critic"] for r in results],
        "ledger": [r["ledger"] for r in results],
    }


@app.list_tools()
async def list_tools():
    return [
        Tool(
            name="oscillate",
            description="Run oscillating cognition cycles on a topic. Generates divergent ideas, then compresses into insights while preserving unresolved tensions. Use this for deep exploration of complex topics.",
            inputSchema={
                "type": "object",
                "properties": {
                    "seed": {
                        "type": "string",
                        "description": "The topic or question to explore"
                    },
                    "cycles": {
                        "type": "integer",
                        "description": "Number of oscillation cycles (default: 3)",
                        "default": 3
                    },
                    "ground": {
                        "type": "boolean",
                        "description": "Run grounding phase after oscillation to generate actionable proposals (default: false)",
                        "default": False
                    },
                    "level": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "Model tier: high = critic on sol, generator on terra; medium = terra/luna; low = luna. Default: server config"
                    },
                    "overgenerate": {
                        "type": "boolean",
                        "description": "Generate 2x artifacts and keep the most distant (default: only on forced divergence)"
                    }
                },
                "required": ["seed"]
            }
        ),
        Tool(
            name="ground",
            description="Transform abstract insights into actionable proposals. Takes the crystallized insights and open knots from previous oscillation cycles and generates concrete actions, experiments, and questions in the context of the original seed topic.",
            inputSchema={
                "type": "object",
                "properties": {
                    "seed": {
                        "type": "string",
                        "description": "The seed topic to ground insights to (uses last oscillation seed if not provided)"
                    },
                    "include_unmerged": {
                        "type": "boolean",
                        "description": "Also ground translations never folded into an insight (default true)",
                        "default": True
                    },
                    "level": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "Model tier: high = critic on sol, generator on terra; medium = terra/luna; low = luna. Default: server config"
                    }
                }
            }
        ),
        Tool(
            name="get_insights",
            description="Retrieve crystallized insights from previous oscillation cycles. These are compressed, validated models that emerged from the exploration.",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Page size (default: all, most recent first). The total is always returned"
                    },
                    "offset": {"type": "integer", "description": "Page offset (default 0)"},
                    "include_translations": {
                        "type": "boolean",
                        "description": "Also return translations not folded into an insight (default false)"
                    }
                }
            }
        ),
        Tool(
            name="get_open_questions",
            description="Retrieve open knots - unresolved tensions, sorted by stake for the question, then recurrence, then recency. Every knot is kept; limit/offset only page.",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Page size (default: all). The total is always returned"
                    },
                    "offset": {"type": "integer", "description": "Page offset (default 0)"}
                }
            }
        ),
        Tool(
            name="continue_thinking",
            description="Continue oscillation on existing context without a new seed. Builds on previous crystallized memory and open knots.",
            inputSchema={
                "type": "object",
                "properties": {
                    "cycles": {
                        "type": "integer",
                        "description": "Number of additional cycles (default: 2)",
                        "default": 2
                    },
                    "level": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "Model tier: high = critic on sol, generator on terra; medium = terra/luna; low = luna. Default: server config"
                    },
                    "overgenerate": {
                        "type": "boolean",
                        "description": "Generate 2x artifacts and keep the most distant (default: only on forced divergence)"
                    }
                }
            }
        ),
        Tool(
            name="reset_cognition",
            description="Start fresh. Memory, ledger included, is moved to archive/<timestamp>/ (purge=true deletes it instead). Use when switching to an unrelated topic.",
            inputSchema={
                "type": "object",
                "properties": {
                    "purge": {"type": "boolean", "description": "Delete instead of archiving (default false)", "default": False}
                }
            }
        ),
        Tool(
            name="get_ledger",
            description="Everything generated, with its fate: artifacts, translations, insights, knots, probes, grounding items, and raw replies that could not be parsed. Filter by kind/fate/cycle, sort, page.",
            inputSchema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["artifact", "translation", "model", "knot", "probe", "grounding_item", "raw_response"]},
                    "fate": {"type": "string", "description": "e.g. crystallized, fed_model, translated_unmerged, knot, knot_variant, unaccounted, held_no_add, dropped, truncated, parse_failed, grounded, probe"},
                    "cycle": {"type": "integer"},
                    "sort": {"type": "string", "enum": ["recent", "oldest", "stake"], "default": "recent"},
                    "limit": {"type": "integer", "description": "Page size (default 50)"},
                    "offset": {"type": "integer", "description": "Page offset (default 0)"}
                }
            }
        )
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict):
    global history_texts, tc

    if name == "oscillate":
        seed = arguments.get("seed")
        cycles = arguments.get("cycles", 3)
        do_grounding = arguments.get("ground", False)
        level = arguments.get("level")
        overgenerate = arguments.get("overgenerate")

        initialize_memory()
        run = start_run(seed)

        results = []
        for i in range(cycles):
            cycle_seed = seed if i == 0 else None
            results.append(run_cycle(seed_topic=cycle_seed, temperature=tc.current_dg_temp,
                                     level=level, overgenerate=overgenerate))
            if tc.detect_diminishing_returns():
                break

        summary = {
            "cycles_completed": len(results),
            "insights": [m for r in results for m in r.get("new_models", [])],
            "open_questions": [k for r in results for k in r.get("new_knots", [])],
            "final_knot_count": get_knot_count(),
            "models": _models(level),
            "run": run,
            **_cycles_summary(results),
            "run_ledger": ledger.report(run=run),
        }

        if do_grounding:
            time.sleep(1)  # avoid rate limits right after the cycles
            try:
                summary["grounding"] = _ground(seed, level, arguments.get("include_unmerged", True))
            except Exception as e:
                summary["grounding_error"] = str(e)
                summary["grounding_hint"] = "Try calling 'ground' tool separately"

        return _text(summary)

    elif name == "ground":
        seed = arguments.get("seed") or _stored_seed()
        if not seed:
            return _text({"error": "No seed topic provided and no previous oscillation seed found"})
        if not load_crystallized() and not load_open_knots():
            return _text({"error": "No insights to ground. Run oscillate first."})
        return _text(_ground(seed, arguments.get("level"), arguments.get("include_unmerged", True)))

    elif name == "get_insights":
        crystallized = list(reversed(load_crystallized()))
        page, info = _page(crystallized, arguments)
        payload = {"insights": [item.get("content", str(item)) for item in page], **info}
        if arguments.get("include_translations"):
            payload["translations_unmerged"] = [
                r["content"] for r in ledger.query(kind="translation", fate="translated_unmerged")["items"]]
        return _text(payload)

    elif name == "get_open_questions":
        knots = rank_knots(load_open_knots())
        page, info = _page(knots, arguments)
        return _text({
            "open_questions": [k.get("content", str(k)) for k in page],
            "knots": [{key: k.get(key) for key in ("id", "content", "stake", "kind", "recurrence", "variants", "cycle_added", "cycle_last")} for k in page],
            **info,
        })

    elif name == "get_ledger":
        res = ledger.query(kind=arguments.get("kind"), fate=arguments.get("fate"),
                           cycle=arguments.get("cycle"), sort=arguments.get("sort", "recent"),
                           limit=arguments.get("limit") or 50, offset=int(arguments.get("offset") or 0))
        return _text(res)

    elif name == "continue_thinking":
        cycles = arguments.get("cycles", 2)
        level = arguments.get("level")
        overgenerate = arguments.get("overgenerate")

        results = []
        for _ in range(cycles):
            results.append(run_cycle(temperature=tc.current_dg_temp, level=level, overgenerate=overgenerate))
            if tc.detect_diminishing_returns():
                break

        return _text({
            "cycles_completed": len(results),
            "new_insights": [m for r in results for m in r.get("new_models", [])],
            "new_questions": [k for r in results for k in r.get("new_knots", [])],
            "total_insights": len(load_crystallized()),
            "total_knots": get_knot_count(),
            "models": _models(level),
            **_cycles_summary(results),
        })

    elif name == "reset_cognition":
        from divergent_generator import reset_artifact_history
        from embeddings import get_cache

        purge = bool(arguments.get("purge", False))
        get_cache().clear()
        archived = archive_memory(purge=purge)

        tc = TensionController()
        history_texts = []
        reset_artifact_history()
        initialize_memory()

        where = "deleted" if purge else f"archived to {archived}"
        return _text({"status": f"Memory cleared ({where}). Ready for new exploration.",
                      "archived_to": archived or None})

    else:
        return _text({"error": f"Unknown tool: {name}"})


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
