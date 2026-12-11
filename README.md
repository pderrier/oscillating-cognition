# Oscillating Cognition

**A cognitive orchestration system that thinks before it concludes.**

Human creativity doesn't follow a straight line. It oscillates between chaos and structure—generating wildly, then compressing ruthlessly, while deliberately preserving unresolved tensions.

This prototype simulates that dynamic. It's not a chatbot. It's a thinking tool.

```
Generate → Tension → Compress → Preserve ambiguity → Regenerate
```

## Why?

LLMs converge too fast. They summarize, conclude, and move on. Great for quick answers. Not great for deep exploration.

Oscillating Cognition holds contradictions instead of resolving them. It produces:
- **Compressed insights** — validated, structured models
- **Open knots** — paradoxes and tensions kept deliberately unresolved
- **Probe directions** — angles for further exploration

## Quick Start

```bash
# Clone
git clone https://github.com/YOUR_USERNAME/oscillating-cognition.git
cd oscillating-cognition

# Set your API key
export OPENAI_API_KEY='your-key'

# Run (creates virtualenv automatically)
./oscillate --seed "consciousness and recursion"

# Run with custom cycles
./oscillate --seed "emergence" --cycles 5

# Reset memory and start fresh
./oscillate --reset --seed "new topic"
```

Override the API endpoint if needed (any OpenAI-compatible endpoint or gateway):
```bash
export OPENAI_BASE_URL='https://your-proxy.com/v1'
```

Settings can also go in a `.env` file at the repository root (git-ignored, loaded by `config.py`).

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     ORCHESTRATOR LOOP                       │
│                                                             │
│    ┌──────────────┐              ┌──────────────┐          │
│    │   DIVERGENT  │──artifacts──▶│  CONVERGENT  │          │
│    │  GENERATOR   │              │    CRITIC    │          │
│    │  (temp 0.95) │              │  (temp 0.4)  │          │
│    └──────────────┘              └──────┬───────┘          │
│           ▲                             │                   │
│           │                             ▼                   │
│           │                    ┌────────────────┐          │
│           │                    │  MEMORY FABRIC │          │
│           │                    │  • crystallized│          │
│           │                    │  • open_knots  │          │
│           │                    └────────┬───────┘          │
│           │     ┌──────────────┐        │                   │
│           └─────│   TENSION    │◀───────┘                   │
│                 │  CONTROLLER  │                            │
│                 └──────────────┘                            │
└─────────────────────────────────────────────────────────────┘
```

### Components

| Component | Role |
|-----------|------|
| **Divergent Generator** | High-temperature generation. Produces fragments, metaphors, hypotheses. Forbidden from concluding. |
| **Convergent Critic** | Low-temperature analysis. Compresses insights, rejects noise. Must preserve at least one tension. |
| **Memory Fabric** | Three layers: `crystallized` (persistent insights), `open_knots` (unresolved tensions), `scratch` (volatile) |
| **Tension Controller** | Monitors compression ratio, novelty, knot count. Triggers forced divergence if system becomes too rigid. |

## Output

After running, check your results:

```bash
# Validated insights
cat memory/crystallized.json | jq '.[].content'

# Unresolved tensions
cat memory/open_knots.json | jq '.[].content'
```

Memory persists across runs. Use `--reset` to start fresh.

## Example Session

```
[CYCLE 2]
============================================================

[DG] Generating artifacts (temp=0.95)...
  1. [metaphor] Recursion as a mirror facing a mirror
  2. [inversion] What if understanding prevents thinking?
  3. [hypothesis] Consciousness requires forgetting to avoid collapse

[CC] Critiquing...
  Selected: 2, Rejected: 3
  Compressed: "Self-reference may require structural amnesia"
  New knot: "Does awareness of a process alter the process?"

[TC] Metrics:
  Compression: 0.38
  Novelty: 0.71
  Knot count: 2
```

## Configuration

Environment variables (or `.env`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `OPENAI_API_KEY` | — | Required (without it, calls go through the Codex CLI's login, if installed) |
| `OPENAI_BASE_URL` | OpenAI | Any OpenAI-compatible endpoint |
| `OPENAI_MODEL` | unset | One model for every role (e.g. `gpt-4o`, `DeepSeek-V4-Pro`). Unset = pick by level |
| `OSC_LEVEL` | `medium` | `low` / `medium` / `high`, see [Levels](#levels) |
| `OSC_MODEL_SOL` / `_TERRA` / `_LUNA` | `gpt-5.6-sol` / `-terra` / `-luna` | Models behind the three tiers (set them for your provider) |
| `OSC_DG_MODEL`, `OSC_CC_MODEL`, `OSC_GROUNDING_MODEL` | unset | Per-role model override |
| `OSC_DG_EFFORT`, `OSC_CC_EFFORT` | level default | `reasoning_effort` per side (reasoning models only) |
| `OPENAI_REASONING_MODELS` | `gpt-5*,gpt-6*,o1*,o3*,o4*` | Globs sent `max_completion_tokens` up front |
| `OPENAI_TOKEN_PARAM` | `auto` | Force `max_tokens` or `max_completion_tokens` |
| `OPENAI_REASONING_HEADROOM` | `4000` | Extra tokens for hidden reasoning when an effort is sent |
| `DG_PERTURB` | `true` | Prompt perturbation in the divergent generator |
| `DG_OVERGENERATE` | `forced` | `forced` / `always` / `never`: generate 2x and keep the most distant |
| `DG_OVERGENERATE_FACTOR` | `2` | Over-generation factor |
| `GROUNDING_MAX_TOKENS` | `3000` | Grounding output budget |
| `USE_EMBEDDINGS` | `true` | Semantic novelty, farthest-point selection and divergence metrics |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | Embedding model |

Edit `config.py` for fine-tuning:
- Temperature settings
- Artifact counts
- Tension thresholds
- Novelty rejection threshold
- Cycle limits

## Novelty Detection

The system uses **embedding-based novelty scoring** to detect semantic repetition:

1. Each generated artifact is converted to a vector embedding
2. Cosine similarity is computed against all previous artifacts
3. Artifacts too similar to existing content are filtered out
4. This prevents the system from "spinning its wheels" on the same ideas

```
Artifact: "Recursion might be conscious"     → novelty: 0.92 ✓ kept
Artifact: "Consciousness could be recursive" → novelty: 0.11 ✗ rejected (too similar)
Artifact: "Time is a construct of memory"    → novelty: 0.87 ✓ kept
```

Disable with `USE_EMBEDDINGS=false` to use lexical diversity fallback.

## File Structure

```
oscillate                  # CLI wrapper (uses .venv)
run.py                     # Entry point
orchestrator.py            # Main loop
divergent_generator.py     # Chaos module
convergent_critic.py       # Structure module
tension_controller.py      # Balance metrics
memory_manager.py          # Persistence layer
config.py                  # Settings
prompts/
  dg_prompt.txt            # Divergent system prompt
  cc_prompt.txt            # Convergent system prompt
```

## MCP Server

Run as an MCP server for AI agent integration:

```bash
./mcp-serve
```

The first start creates `.venv` and installs `requirements.txt`.

### Claude Code

```bash
claude mcp add --scope user oscillating-cognition -- /path/to/oscillating-cognition/mcp-serve
```

Put the API settings in `/path/to/oscillating-cognition/.env` so the key stays out of your Claude configuration. Check with `/mcp` (6 tools), then call `get_open_questions` (no LLM call).

### Claude Desktop Configuration

Add to `~/.claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "oscillating-cognition": {
      "command": "/path/to/oscillating-cognition/mcp-serve",
      "env": {
        "OPENAI_API_KEY": "your-key"
      }
    }
  }
}
```

### Available Tools

| Tool | Description |
|------|-------------|
| `oscillate` | Run N cycles on a seed topic. Returns insights, open questions, models used, per-cycle divergence and critic accounting. Optional `level`, `overgenerate`, `ground`. |
| `get_insights` | Retrieve crystallized models from memory. |
| `get_open_questions` | Retrieve unresolved tensions and paradoxes. |
| `continue_thinking` | Add more cycles without a new seed. Optional `level`, `overgenerate`. |
| `ground` | Turn insights and knots into actions, experiments and questions for the seed. Optional `level`. |
| `reset_cognition` | Clear memory and start fresh. |

### Agent Usage Example

```
Agent receives complex question
    ↓
Calls oscillate(seed="the question", cycles=3, ground=true)
    ↓
Reviews insights + open_questions + grounded actions
    ↓
Formulates response with answers, tensions, AND concrete next steps
```

### Grounding Phase

After oscillation, call `ground` to transform abstract insights into actionable proposals:

```
Calls ground(seed="the question")
    ↓
Returns:
  - actions: concrete things to do
  - experiments: hypotheses to test
  - questions: things to investigate
  - synthesis: summary connecting insights to seed
```

## Divergence without temperature

The oscillation relies on a hot generator and a cold critic. Recent reasoning models accept only the default temperature, so divergence no longer rests on temperature alone:

1. **Temperature, where supported.** The generator's temperature is a *divergence level*. It is still sent to models that accept it (gpt-4o, DeepSeek, …). For models that refuse it, the client drops it after the first refusal and adds a prompt-level note instead.
2. **Prompt perturbation.** Each generator call gets a random perturbation scaled by the divergence level: one oblique prompt and one analogy domain in normal cycles; two prompts, a domain, a persona and a "mutually incompatible" rule under forced divergence.
3. **Over-generate, keep the farthest.** The generator asks for 2x artifacts and keeps the most mutually distant ones (embedding max-min). On by default under forced divergence, opt-in otherwise (`DG_OVERGENERATE=always` or `overgenerate: true`).
4. **A cold critic.** The critic runs on the stronger tier with a reasoning effort (`medium` at `high` level, `low` at `medium` level).
5. **Translation, not rejection.** The critic keeps the generator's wildness: every artifact is translated into the seed's domain ("metaphor → concrete statement"), or becomes a concrete open knot when it cannot be translated yet. Only duplicates and empty artifacts are dropped. Grounding restates insights in the seed's terms before proposing actions.

Concreteness is enforced only at convergence; the generator stays free.

## Levels

| Level | Generator | Critic and grounding | Critic effort |
|-------|-----------|----------------------|---------------|
| `high` | Terra | Sol | medium |
| `medium` (default) | Luna | Terra | low |
| `low` | Luna | Luna | — |

The critic decides what persists, so it gets the stronger tier; the generator's output is filtered anyway. Tiers map to `gpt-5.6-sol` / `-terra` / `-luna` by default; set `OSC_MODEL_SOL` / `_TERRA` / `_LUNA` for another provider.

Model choice, most specific first: per-call `level` > `OSC_<ROLE>_MODEL` > `OPENAI_MODEL` > `OSC_LEVEL`.

## Metrics and evaluation

Each cycle reports:
- `divergence_intra`: mean pairwise cosine distance of the cycle's artifacts (spread)
- `divergence_cross`: novelty of the cycle's artifacts against the previous cycle
- critic `accounting`: artifacts in, translated, turned into knots, dropped (with reasons), unaccounted, `drop_rate`

Compare settings or checkouts on the same seeds:

```bash
.venv/bin/python -I eval/divergence_eval.py --repo . --label medium --level medium \
    --seed "your question" --seed-id remote-work --cycles 2 --out /tmp/medium.json
# same seeds against another checkout (e.g. a worktree of an older version)
.venv/bin/python -I eval/divergence_eval.py --repo ../oc-old --env-file .env --label before \
    --seed "your question" --seed-id remote-work --cycles 2
```

It reports divergence, drop rate, `anchor_lexical` (share of insights and knots naming a key term of the seed) and `anchor_judge` (share an LLM judge, `--judge-model`, rates as concrete in the seed's domain).

## Known limits

- **One global memory per install.** Every client of the same checkout shares `memory/`; `reset_cognition` wipes it without confirmation.
- **Latency.** Tool calls block until done: about 15-35 s per cycle depending on models and level, plus grounding. Raise your client's MCP tool timeout for many cycles.
- **Data leaves to your provider.** Seeds, artifacts and memory are sent to `OPENAI_BASE_URL`, and artifact texts to the embedding model.
- **Codex fallback** (no `OPENAI_API_KEY`) needs a Codex CLI with the `app-server` command.

## Web UI

Explore memory through a local web interface:

```bash
./web-serve
```

Then open http://localhost:8080

![Web UI Screenshot](assets/screenshot.png)

The UI shows:
- **Open Knots** (prominent, orange border) - Unresolved tensions deliberately preserved
- **Crystallized Insights** - Compressed, validated models
- **Raw Memory** - JSON view for debugging

Design philosophy: Don't over-signal closure. Keep tensions visible.

## Roadmap

### Completed
- [x] CLI with oscillation cycles
- [x] MCP server for AI agent integration
- [x] Web UI for exploring memory
- [x] Robust API client with retries and error handling
- [x] Embedding-based novelty scoring (detect repetition)
- [x] Grounding phase (transform insights into actions)
- [x] Test suite
- [x] Reasoning-model support, levels, temperature-free divergence, metaphor translation (1.1.0)

### Future Ideas
- [ ] Session export (markdown/JSON)
- [ ] Collaborative mode (multi-user)
- [ ] Timeline visualization of cycles
- [ ] Knot resolution tracking

## Philosophy

> Intelligence may not be structure. Intelligence may not be chaos.
> It may be sustained oscillation between incompatible regimes.

This is an experiment. It might be a dead end. But there's something worth exploring in systems that help you *think* rather than just *answer*.

## License

MIT

## Contributing

This is an early prototype. Issues, ideas, and PRs welcome.
