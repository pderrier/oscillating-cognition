# Changelog

All notable changes to this project are documented here. Versions follow [Semantic Versioning](https://semver.org/).

## [1.1.0] - 2026-12-11

### Added
- Reasoning-model support (gpt-5.x, o-series): `max_completion_tokens`, optional `reasoning_effort`, and temperature dropped only when the model refuses it. Request shape is learned from the API's own 400 errors, so unlisted models adapt too.
- Levels (`OSC_LEVEL` or a per-call `level` on the MCP tools): `high` / `medium` (default) / `low` map the generator and the critic to GPT-5.6 Luna / Terra / Sol. Per-role overrides: `OSC_DG_MODEL`, `OSC_CC_MODEL`, `OSC_GROUNDING_MODEL`.
- Divergence that does not depend on temperature: per-call prompt perturbation scaled by the divergence level, and over-generate / keep-farthest selection (on by default for forced divergence, opt-in otherwise).
- Divergence metrics per cycle (`divergence_intra`, `divergence_cross`) and critic accounting (artifacts translated, turned into knots, dropped, `drop_rate`) in the MCP results and logs.
- `eval/divergence_eval.py`: compares checkouts or settings on the same seeds (divergence, drop rate, seed anchoring, LLM-judge concreteness).

### Changed
- The convergent critic translates every artifact into the seed's domain ("metaphor → concrete statement") instead of rejecting what is distant from its own framing; untranslatable artifacts become concrete open knots. Only duplicates and empty artifacts are dropped.
- The critic now sees the original question on every cycle; grounding restates insights in the seed's terms before proposing actions.
- `OPENAI_MODEL` no longer defaults to `gpt-4o`: when unset, models come from the level. Set it to keep a single model for every role (any OpenAI-compatible model, e.g. DeepSeek).
- Grounding has its own token budget (`GROUNDING_MAX_TOKENS`, default 3000).

### Fixed
- The divergent-generator prompt asked for a JSON array while requesting JSON-object mode; models that follow the format strictly returned a single artifact. It now asks for `{"artifacts": [...]}`.
- `eval-run` no longer exports `.env` through an unquoted shell expansion.

## [1.0.0]

- Initial prototype: divergent generator, convergent critic, tension controller, memory fabric, grounding, MCP server, web UI, A/B evaluation.
