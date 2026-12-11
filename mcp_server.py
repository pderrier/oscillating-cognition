#!/usr/bin/env python3
"""
Oscillating Cognition MCP Server

Exposes the oscillating cognition system as tools for AI agents.
"""

import json
import asyncio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from memory_manager import (
    build_context, initialize_memory, load_crystallized, load_open_knots,
    append_crystallized, add_open_knots, get_knot_count
)
from divergent_generator import generate as dg_generate, get_last_divergence
from convergent_critic import critique as cc_critique
from tension_controller import TensionController
from grounding import ground as do_ground, format_grounding_result

# Global state
tc = TensionController()
history_texts = []
probe_directions = []
current_seed = None  # Store seed for grounding

from config import VERSION

app = Server("oscillating-cognition", version=VERSION)


def run_cycle(seed_topic: str = None, temperature: float = None,
              level: str = None, overgenerate: bool = None) -> dict:
    """Run a single oscillation cycle."""
    global history_texts, probe_directions

    context = build_context()
    if seed_topic:
        context["seed_topic"] = seed_topic
    if current_seed:
        context["anchor_topic"] = current_seed  # convergence stays tied to the question
    if probe_directions:
        context["probe_directions"] = probe_directions

    if temperature is None:
        temperature = tc.current_dg_temp

    # Divergent Generation
    artifacts = dg_generate(context, temperature=temperature, level=level, overgenerate=overgenerate)
    divergence = get_last_divergence()

    # Convergent Critique
    critique_result = cc_critique(artifacts, context, level=level)

    selected = critique_result.get("selected", [])
    compressed = critique_result.get("compressed_models", [])
    new_knots = critique_result.get("new_open_knots", [])
    probe_directions = critique_result.get("next_probe_directions", [])
    no_add = critique_result.get("no_add", False)

    # Update memory
    if not no_add:
        if compressed:
            append_crystallized(compressed)
        if new_knots:
            add_open_knots(new_knots)

    # Update metrics
    raw_text = " ".join(a.get("content", "") for a in artifacts)
    history_texts.append(raw_text)

    metrics = tc.compute_metrics({
        "raw_artifacts": artifacts,
        "compressed_models": compressed,
        "history": history_texts,
        "divergence": divergence,
    })

    tc.get_adjustments(metrics)

    return {
        "temperature": temperature,
        "divergence": divergence,
        "critic": critique_result.get("accounting", {}),
        "artifacts_generated": len(artifacts),
        "artifacts_selected": len(selected),
        "new_models": compressed,
        "new_knots": new_knots,
        "silence": no_add,
        "metrics": metrics
    }


def _models(level: str = None) -> dict:
    from config import resolve_role
    return {role: resolve_role(role, level)[0] for role in ("dg", "cc", "grounding")}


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
                        "description": "Maximum number of insights to return (default: all)"
                    }
                }
            }
        ),
        Tool(
            name="get_open_questions",
            description="Retrieve open knots - unresolved tensions, paradoxes, and contradictions that were deliberately preserved. These reveal blind spots and unexplored angles.",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of questions to return (default: all)"
                    }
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
            description="Clear all memory and start fresh. Use when switching to an unrelated topic.",
            inputSchema={
                "type": "object",
                "properties": {}
            }
        )
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict):
    global history_texts, probe_directions, tc, current_seed

    if name == "oscillate":
        seed = arguments.get("seed")
        cycles = arguments.get("cycles", 3)
        do_grounding = arguments.get("ground", False)
        level = arguments.get("level")
        overgenerate = arguments.get("overgenerate")

        # Store seed for potential grounding
        current_seed = seed

        initialize_memory()

        results = []
        for i in range(cycles):
            cycle_seed = seed if i == 0 else None
            result = run_cycle(seed_topic=cycle_seed, temperature=tc.current_dg_temp,
                               level=level, overgenerate=overgenerate)
            results.append(result)

            # Check for diminishing returns
            if tc.detect_diminishing_returns():
                break

        # Summary
        all_models = []
        all_knots = []
        for r in results:
            all_models.extend(r.get("new_models", []))
            all_knots.extend(r.get("new_knots", []))

        summary = {
            "cycles_completed": len(results),
            "insights": all_models,
            "open_questions": all_knots,
            "final_knot_count": get_knot_count(),
            "models": _models(level),
            "divergence": [r["divergence"] for r in results],
            "critic": [r["critic"] for r in results],
        }

        # Optional grounding phase
        if do_grounding:
            import time
            # Small delay to avoid API rate limits after rapid oscillation cycles
            time.sleep(1)

            crystallized = load_crystallized()
            knots = load_open_knots()
            try:
                grounding_result = do_ground(seed, crystallized, knots, level=level)
                summary["grounding"] = grounding_result
            except Exception as e:
                summary["grounding_error"] = str(e)
                summary["grounding_hint"] = "Try calling 'ground' tool separately"

        return [TextContent(
            type="text",
            text=json.dumps(summary, indent=2, ensure_ascii=False)
        )]

    elif name == "ground":
        seed = arguments.get("seed") or current_seed
        if not seed:
            return [TextContent(
                type="text",
                text=json.dumps({"error": "No seed topic provided and no previous oscillation seed found"})
            )]

        crystallized = load_crystallized()
        knots = load_open_knots()

        if not crystallized and not knots:
            return [TextContent(
                type="text",
                text=json.dumps({"error": "No insights to ground. Run oscillate first."})
            )]

        grounding_result = do_ground(seed, crystallized, knots, level=arguments.get("level"))

        return [TextContent(
            type="text",
            text=json.dumps(grounding_result, indent=2, ensure_ascii=False)
        )]

    elif name == "get_insights":
        limit = arguments.get("limit")
        crystallized = load_crystallized()

        if limit:
            crystallized = crystallized[-limit:]

        insights = [item.get("content", str(item)) for item in crystallized]

        return [TextContent(
            type="text",
            text=json.dumps({"insights": insights}, indent=2, ensure_ascii=False)
        )]

    elif name == "get_open_questions":
        limit = arguments.get("limit")
        knots = load_open_knots()

        if limit:
            knots = knots[-limit:]

        questions = [item.get("content", str(item)) for item in knots]

        return [TextContent(
            type="text",
            text=json.dumps({"open_questions": questions}, indent=2, ensure_ascii=False)
        )]

    elif name == "continue_thinking":
        cycles = arguments.get("cycles", 2)
        level = arguments.get("level")
        overgenerate = arguments.get("overgenerate")

        results = []
        for _ in range(cycles):
            result = run_cycle(temperature=tc.current_dg_temp, level=level, overgenerate=overgenerate)
            results.append(result)

            if tc.detect_diminishing_returns():
                break

        all_models = []
        all_knots = []
        for r in results:
            all_models.extend(r.get("new_models", []))
            all_knots.extend(r.get("new_knots", []))

        summary = {
            "cycles_completed": len(results),
            "new_insights": all_models,
            "new_questions": all_knots,
            "total_insights": len(load_crystallized()),
            "total_knots": get_knot_count(),
            "models": _models(level),
            "divergence": [r["divergence"] for r in results],
            "critic": [r["critic"] for r in results],
        }

        return [TextContent(
            type="text",
            text=json.dumps(summary, indent=2, ensure_ascii=False)
        )]

    elif name == "reset_cognition":
        import shutil
        import os
        from config import MEMORY_DIR, SCRATCH_DIR
        from divergent_generator import reset_artifact_history
        from embeddings import get_cache

        for directory in [MEMORY_DIR, SCRATCH_DIR]:
            if os.path.exists(directory):
                shutil.rmtree(directory)

        # Reset global state
        tc = TensionController()
        history_texts = []
        probe_directions = []

        # Reset embedding history
        reset_artifact_history()
        get_cache().clear()

        initialize_memory()

        return [TextContent(
            type="text",
            text=json.dumps({"status": "Memory cleared. Ready for new exploration."})
        )]

    else:
        return [TextContent(
            type="text",
            text=json.dumps({"error": f"Unknown tool: {name}"})
        )]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
