#!/usr/bin/env python3
"""
Divergence / concreteness eval: run a few seeds through the real DG -> CC -> grounding loop and
report how wild the generator is and how concrete and complete the convergence is.

Works against any checkout of this repo (pass --repo), so the same script compares a branch with
main ("before/after") on the same seeds:

    python -I eval/divergence_eval.py --repo . --env-file .env --label after --level medium \
        --seed "divergence without temperature" --seed-id remote-work --cycles 2

Metrics per run (mean over seeds):
- div_intra: mean pairwise cosine distance of a cycle's artifacts (spread within a cycle)
- div_cross: novelty of cycle N's artifacts vs cycle N-1's (1 - max similarity)
- drop_rate: share of artifacts the critic neither turned into a model nor a knot
  (accounting when the critic reports it, else 1 - selected / generated)
- anchor_lexical: share of insights + knots that mention a key term of the seed
- anchor_judge: share an LLM judge rates as concrete/actionable in the seed's domain (0/1)
Raw outputs go to --out (JSON). Never prints credentials.
"""
import argparse
import inspect
import itertools
import json
import os
import re
import shutil
import sys
import time

STOP = set("""about above after again against also because been before being between both could
does doing down during each from further have having into itself just more most other over same
should some such than that their them then there these they this those through under until very
what when where which while will with within without would your make made most will""".split())


def key_terms(seed):
    return {w[:5] for w in re.findall(r"[a-zA-Z][a-zA-Z-]{3,}", seed.lower()) if w not in STOP}


def mentions(text, terms):
    words = {w[:5] for w in re.findall(r"[a-zA-Z][a-zA-Z-]{3,}", text.lower())}
    return bool(words & terms)


def load_env_file(path):
    for line in open(path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--env-file")
    ap.add_argument("--label", default="run")
    ap.add_argument("--level", help="per-call level (ignored by checkouts without levels)")
    ap.add_argument("--seed", action="append", default=[], help="free-text seed (repeatable)")
    ap.add_argument("--seed-id", action="append", default=[], help="id from eval/seeds.json")
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--judge-model", default="gpt-5.4-mini")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.env_file:
        load_env_file(args.env_file)
    repo = os.path.abspath(args.repo)
    sys.path.insert(0, repo)
    here_seeds = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "seeds.json")))["seeds"]
    seeds = list(args.seed) + [s["topic"] for s in here_seeds if s["id"] in args.seed_id]

    import numpy as np
    import config
    from openai import OpenAI
    from memory_manager import (build_context, initialize_memory, append_crystallized,
                                add_open_knots, load_crystallized, load_open_knots)
    from divergent_generator import generate, reset_artifact_history
    from convergent_critic import critique
    from grounding import ground
    from tension_controller import TensionController
    from embeddings import get_embeddings_batch

    client = OpenAI(base_url=config.OPENAI_BASE_URL, api_key=config.OPENAI_API_KEY, timeout=180)

    def kw(fn):
        return {"level": args.level} if args.level and "level" in inspect.signature(fn).parameters else {}

    def unit(v):
        m = np.asarray(v, dtype=float)
        return m / np.linalg.norm(m, axis=1, keepdims=True)

    def judge(seed, items):
        if not items:
            return []
        prompt = (f"QUESTION: {seed}\n\nFor each statement below, answer 1 if it is concrete in the "
                  "QUESTION's own domain (names a mechanism, actor, measure, decision or trade-off of "
                  "that domain that someone could act on or test), 0 if it stays metaphorical or "
                  "generic. Reply as JSON {\"scores\": [0 or 1, ...]} in order.\n\n"
                  + "\n".join(f"{i+1}. {t}" for i, t in enumerate(items)))
        r = client.chat.completions.create(
            model=args.judge_model, messages=[{"role": "user", "content": prompt}],
            max_completion_tokens=400, response_format={"type": "json_object"})
        scores = json.loads(r.choices[0].message.content).get("scores", [])
        return [int(bool(s)) for s in scores][:len(items)]

    runs = []
    for seed in seeds:
        for d in (config.MEMORY_DIR, config.SCRATCH_DIR):
            shutil.rmtree(d, ignore_errors=True)
        initialize_memory()
        reset_artifact_history()
        tc = TensionController()
        history, probes, cycles, t0 = [], [], [], time.time()
        for i in range(args.cycles):
            ctx = build_context()
            if i == 0:
                ctx["seed_topic"] = seed
            ctx["anchor_topic"] = seed
            if probes:
                ctx["probe_directions"] = probes
            temp = tc.current_dg_temp
            arts = generate(ctx, temperature=temp, **kw(generate))
            crit = critique(arts, ctx, **kw(critique))
            models, knots = crit.get("compressed_models", []), crit.get("new_open_knots", [])
            probes = crit.get("next_probe_directions", [])
            if not crit.get("no_add"):
                if models:
                    append_crystallized(models)
                if knots:
                    add_open_knots(knots)
            text = " ".join(a.get("content", "") for a in arts)
            history.append(text)
            tc.get_adjustments(tc.compute_metrics({"raw_artifacts": arts, "compressed_models": models,
                                                   "history": history}))
            acc = crit.get("accounting")
            if acc is None:  # checkouts without critic accounting
                n = len(arts)
                acc = {"in": n, "drop_rate": round(1 - min(len(crit.get("selected", [])), n) / n, 3) if n else 0.0}
            cycles.append({"temperature": temp, "artifacts": [a.get("content", "") for a in arts],
                           "models": models, "knots": knots, "accounting": acc,
                           "translations": crit.get("translations")})
        g = ground(seed, load_crystallized(), load_open_knots(), **kw(ground))
        elapsed = time.time() - t0

        intra, cross, prev = [], [], None
        for c in cycles:
            if len(c["artifacts"]) > 1:
                u = unit(get_embeddings_batch(c["artifacts"]))
                intra.append(float(np.mean([1 - u[a] @ u[b] for a, b in itertools.combinations(range(len(u)), 2)])))
                if prev is not None:
                    cross.append(float(np.mean(1 - (u @ prev.T).max(axis=1))))
                prev = u
        items = [m for c in cycles for m in c["models"]] + [k for c in cycles for k in c["knots"]]
        items = [i if isinstance(i, str) else json.dumps(i, ensure_ascii=False) for i in items]
        terms = key_terms(seed)
        jscores = judge(seed, items)
        runs.append({
            "seed": seed, "seconds": round(elapsed, 1), "cycles": cycles, "grounding": g,
            "div_intra": round(float(np.mean(intra)), 3) if intra else None,
            "div_cross": round(float(np.mean(cross)), 3) if cross else None,
            "drop_rate": round(float(np.mean([c["accounting"]["drop_rate"] for c in cycles])), 3),
            "anchor_lexical": round(sum(mentions(i, terms) for i in items) / len(items), 3) if items else None,
            "anchor_judge": round(sum(jscores) / len(jscores), 3) if jscores else None,
        })

    def mean(key):
        vals = [r[key] for r in runs if r[key] is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    summary = {"label": args.label, "level": args.level, "model_env": config.OPENAI_MODEL,
               **{k: mean(k) for k in ("div_intra", "div_cross", "drop_rate", "anchor_lexical",
                                       "anchor_judge", "seconds")}}
    print(json.dumps(summary))
    for r in runs:
        first = next((m for c in r["cycles"] for m in c["models"]), None)
        print(f"  [{args.label}] {r['seed'][:50]!r}: {r['seconds']}s intra={r['div_intra']} "
              f"cross={r['div_cross']} drop={r['drop_rate']} lex={r['anchor_lexical']} "
              f"judge={r['anchor_judge']}\n     first insight: {first}")
    if args.out:
        json.dump({"summary": summary, "runs": runs}, open(args.out, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
