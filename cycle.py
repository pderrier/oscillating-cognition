"""
One oscillation cycle, shared by the MCP server, the CLI orchestrator and the web UI.

Every generated item lands in the ledger with its fate: artifacts, translations, models, knots,
probe directions, and raw replies that could not be parsed. Grades and novelty only order work.
"""
import logging

import ledger
from config import PENDING_TRANSLATIONS_MAX
from memory_manager import (
    build_context, append_crystallized, add_open_knots, load_state, save_state,
)
import divergent_generator
import convergent_critic

logger = logging.getLogger(__name__)


def start_run(seed: str) -> str:
    """New run for a seed; the cycle counter keeps counting across runs."""
    state = load_state()
    state["run"] = ledger.new_id("run")
    state["seed"] = seed
    save_state(state)
    return state["run"]


def current_seed():
    return load_state().get("seed")


def pending_translations(limit: int = PENDING_TRANSLATIONS_MAX) -> list[dict]:
    rows = ledger.query(kind="translation", fate="translated_unmerged", limit=limit)["items"]
    return [{"id": r["id"], "content": r["content"]} for r in rows]


def run_cycle(tc, history: list, seed_topic: str = None, temperature: float = None,
              level: str = None, overgenerate: bool = None) -> dict:
    """Run DG -> CC -> memory -> TC once and record every item's fate."""
    state = load_state()
    cycle = int(state.get("cycle", 0)) + 1
    run = state.get("run")
    forced = bool(getattr(tc, "forced_divergence", False))

    context = build_context(forced=forced)
    if seed_topic:
        context["seed_topic"] = seed_topic
    if state.get("seed"):
        context["anchor_topic"] = state["seed"]  # convergence stays tied to the question
    probes = tc.probe_directions(state.get("probes") or [], context["open_knots"])
    if probes:
        context["probe_directions"] = probes

    if temperature is None:
        temperature = tc.current_dg_temp

    artifacts = divergent_generator.generate(context, temperature=temperature, level=level,
                                             overgenerate=overgenerate)
    divergence = divergent_generator.get_last_divergence()
    for a in artifacts:  # results from older generators or mocks: give every artifact an id
        a.setdefault("id", ledger.new_id("artifact"))
    for a in artifacts:
        ledger.record("artifact", a.get("content", ""), fate="pending", run=run, cycle=cycle,
                      item_id=a["id"], tags=list(a.get("tags", [])) + [a.get("type", "")],
                      grades={"novelty": a.get("novelty_score")})
    if divergence.get("raw"):
        ledger.record("raw_response", divergence["raw"], run=run, cycle=cycle, tags=["dg"],
                      fate="truncated" if divergence.get("truncated") else "parse_failed")

    pending = pending_translations()
    crit = convergent_critic.critique(artifacts, context, level=level, pending=pending)
    crit.setdefault("translations", [])
    crit.setdefault("new_open_knots", [])
    crit["compressed_models"] = [convergent_critic._as_model(m) for m in crit.get("compressed_models", [])]
    meta = crit.get("_meta", {})
    if meta.get("raw"):
        ledger.record("raw_response", meta["raw"], run=run, cycle=cycle, tags=["cc"],
                      fate="truncated" if meta.get("truncated") else "parse_failed")

    no_add = bool(crit.get("no_add"))
    models = crit["compressed_models"]
    for m in models:
        m["id"] = ledger.record("model", m["text"], run=run, cycle=cycle, parent_ids=m["sources"],
                                fate="held_no_add" if no_add else "crystallized")
    fed_by = {s: m["id"] for m in models for s in m["sources"]}

    artifact_ids = {a["id"] for a in artifacts}
    seen = set()
    for t in crit["translations"]:
        if not isinstance(t, dict) or t.get("id") not in artifact_ids or t["id"] in seen:
            continue
        seen.add(t["id"])
        outcome = t.get("outcome")
        text = t.get("translation") or ""
        label = t.get("source") or ""
        content = f"{label} → {text}" if label and text else (text or label)
        if outcome == "model":
            fate = f"fed_model:{fed_by[t['id']]}" if t["id"] in fed_by else "translated_unmerged"
            a_fate = "translated"
        elif outcome == "knot":
            fate, a_fate = "knot", "knot"
        else:
            reason = t.get("reason") or "no reason given"
            fate = a_fate = f"dropped:{reason}"
        if content:
            ledger.record("translation", content, fate=fate, run=run, cycle=cycle,
                          parent_ids=[t["id"]], grades={"outcome": outcome})
        ledger.set_fate(t["id"], a_fate)
    ledger.set_fates((a["id"], "unaccounted") for a in artifacts if a["id"] not in seen)
    ledger.set_fates((p["id"], f"fed_model:{fed_by[p['id']]}") for p in pending if p["id"] in fed_by)

    knots = crit["new_open_knots"]
    if no_add:
        for k in knots:
            ledger.record("knot", k if isinstance(k, str) else k.get("text", ""), fate="held_no_add",
                          run=run, cycle=cycle)
        stored_knots = []
    else:
        if models:
            append_crystallized([{"text": m["text"], "sources": m["sources"], "id": m["id"]}
                                 for m in models], cycle=cycle)
        outcomes = add_open_knots(knots, cycle=cycle) if knots else []
        stored_knots = []
        for o in outcomes:
            k = o["knot"]
            text = k["content"] if o["merged_into"] is None else (k["variants"][-1] if k["variants"] else k["content"])
            ledger.record("knot", text, run=run, cycle=cycle, parent_ids=k.get("sources", []),
                          grades={"stake": k["stake"], "kind": k["kind"]},
                          fate="knot" if o["merged_into"] is None else f"knot_variant:{o['merged_into']}")
            stored_knots.append(k)

    new_probes = [p for p in crit.get("next_probe_directions", []) if isinstance(p, str) and p.strip()]
    for p in new_probes:
        ledger.record("probe", p, fate="probe", run=run, cycle=cycle)
    state.update({"cycle": cycle, "probes": new_probes})
    save_state(state)

    raw_text = " ".join(a.get("content", "") for a in artifacts)
    history.append(raw_text)
    metrics = tc.compute_metrics({
        "raw_artifacts": artifacts,
        "compressed_models": [m["text"] for m in models],
        "history": history,
        "divergence": divergence,
    })
    adjustments = tc.get_adjustments(metrics)

    return {
        "cycle": cycle,
        "temperature": temperature,
        "artifacts": artifacts,
        "divergence": {k: v for k, v in divergence.items() if k not in ("raw",)},
        "critic": crit.get("accounting", {}),
        "artifacts_generated": len(artifacts),
        "artifacts_selected": len(crit.get("selected", [])),
        "new_models": [m["text"] for m in models],
        "new_knots": [k.get("content") for k in stored_knots] if stored_knots else
                     [k if isinstance(k, str) else k.get("text", "") for k in knots],
        "silence": no_add,
        "metrics": metrics,
        "adjustments": adjustments,
        "ledger": ledger.report(run=run, cycle=cycle),
        "critique": crit,
    }
