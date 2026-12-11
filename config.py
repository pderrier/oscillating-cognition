import os
from pathlib import Path

VERSION = "1.2.0"

# Base directory (where this config file lives)
BASE_DIR = Path(__file__).parent.resolve()

# Load .env file if it exists
from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env")

# OpenAI Configuration
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
# Explicit model for every role (DG, CC, grounding). Unset = pick by OSC_LEVEL below.
OPENAI_MODEL = os.environ.get("OPENAI_MODEL") or None

# Reasoning models (gpt-5.x, o-series) reject max_tokens and, above reasoning effort "none",
# any temperature but 1. See api_client.build_request.
# auto | max_tokens | max_completion_tokens
OPENAI_TOKEN_PARAM = os.environ.get("OPENAI_TOKEN_PARAM", "auto").strip().lower()
# Glob patterns (comma-separated) of models sent max_completion_tokens up front in auto mode.
# Unlisted models still adapt after their first 400.
OPENAI_REASONING_MODELS = [
    p.strip().lower()
    for p in os.environ.get("OPENAI_REASONING_MODELS", "gpt-5*,gpt-6*,o1*,o3*,o4*").split(",")
    if p.strip()
]
# Extra completion tokens for hidden reasoning when an effort above "none" is sent.
OPENAI_REASONING_HEADROOM = int(os.environ.get("OPENAI_REASONING_HEADROOM", "4000"))

# Levels: the critic (CC) and grounding decide what persists, so they get the stronger tier;
# the divergent generator's output is filtered anyway, so it runs one tier cheaper.
OSC_LEVEL = os.environ.get("OSC_LEVEL", "medium").strip().lower()
OSC_MODEL_SOL = os.environ.get("OSC_MODEL_SOL", "gpt-5.6-sol")
OSC_MODEL_TERRA = os.environ.get("OSC_MODEL_TERRA", "gpt-5.6-terra")
OSC_MODEL_LUNA = os.environ.get("OSC_MODEL_LUNA", "gpt-5.6-luna")
LEVELS = {
    # level: (dg tier, cc/grounding tier, cc/grounding reasoning effort)
    "high": ("terra", "sol", "medium"),
    "medium": ("luna", "terra", "low"),
    "low": ("luna", "luna", None),
}
# Per-role overrides (beat OPENAI_MODEL and OSC_LEVEL, lose to a per-call level).
OSC_DG_MODEL = os.environ.get("OSC_DG_MODEL") or None
OSC_CC_MODEL = os.environ.get("OSC_CC_MODEL") or None
OSC_GROUNDING_MODEL = os.environ.get("OSC_GROUNDING_MODEL") or None
# Reasoning effort per side (none | minimal | low | medium | high); unset = level default.
# Only sent to reasoning models.
OSC_DG_EFFORT = (os.environ.get("OSC_DG_EFFORT") or "").strip().lower() or None
OSC_CC_EFFORT = (os.environ.get("OSC_CC_EFFORT") or "").strip().lower() or None


def resolve_role(role: str, level: str = None) -> tuple[str, str | None]:
    """(model, reasoning_effort) for role dg | cc | grounding.

    Order: per-call level > OSC_<ROLE>_MODEL > OPENAI_MODEL > OSC_LEVEL mapping.
    """
    import config as c  # read module globals at call time (tests and eval patch them)
    lvl = (level or c.OSC_LEVEL or "medium").lower()
    if lvl not in c.LEVELS:
        raise ValueError(f"Unknown level '{lvl}'. Use one of: {', '.join(c.LEVELS)}")
    dg_tier, cc_tier, cc_effort = c.LEVELS[lvl]
    tiers = {"sol": c.OSC_MODEL_SOL, "terra": c.OSC_MODEL_TERRA, "luna": c.OSC_MODEL_LUNA}
    if role == "dg":
        level_model, override, effort = tiers[dg_tier], c.OSC_DG_MODEL, c.OSC_DG_EFFORT
    elif role in ("cc", "grounding"):
        override = c.OSC_CC_MODEL if role == "cc" else c.OSC_GROUNDING_MODEL
        level_model, effort = tiers[cc_tier], c.OSC_CC_EFFORT or cc_effort
    else:
        raise ValueError(f"Unknown role '{role}'")
    model = level_model if level else (override or c.OPENAI_MODEL or level_model)
    return model, effort


# Divergence (prompt-level, works with or without API temperature)
DG_PERTURB = os.environ.get("DG_PERTURB", "true").lower() == "true"
# forced (only on forced divergence) | always | never
DG_OVERGENERATE = os.environ.get("DG_OVERGENERATE", "forced").strip().lower()
DG_OVERGENERATE_FACTOR = int(os.environ.get("DG_OVERGENERATE_FACTOR", "2"))

# Generation Parameters
DG_TEMPERATURE = 0.95  # High for divergent generation
DG_MAX_TOKENS = 2000
DG_ARTIFACT_COUNT = 5  # Number of artifacts per cycle

CC_TEMPERATURE = 0.4  # Low for analytical critique
CC_MAX_TOKENS = int(os.environ.get("CC_MAX_TOKENS", "3000"))  # translations + graded knots
# Grounding translates every insight/knot before proposing: needs more room than the critic.
GROUNDING_MAX_TOKENS = int(os.environ.get("GROUNDING_MAX_TOKENS", "3000"))
CC_MAX_SELECTED = 3  # Maximum compressed models per cycle (every artifact is still translated or knotted)

# Tension Controller Thresholds
TC_MIN_KNOTS = 1  # Minimum open knots to maintain
TC_COMPRESSION_TARGET = 0.4  # Target compression ratio (0.3-0.5 ideal)
TC_NOVELTY_THRESHOLD = 0.15  # Below this triggers diminishing returns
TC_FORCED_DIVERGENCE_TEMP = 1.2  # Temperature for chaos injection

# Embedding-based Novelty Scoring
USE_EMBEDDINGS = os.environ.get("USE_EMBEDDINGS", "true").lower() == "true"
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
SIMILARITY_THRESHOLD = 0.85  # Above this similarity = repetition
NOVELTY_REJECTION_THRESHOLD = 0.15  # Below this novelty score = reject artifact

# Orchestrator Settings
MAX_CYCLES = 10
DIMINISHING_RETURNS_CYCLES = 3  # Consecutive low-novelty cycles before stop

# File Paths (absolute, based on BASE_DIR)
MEMORY_DIR = str(BASE_DIR / "memory")
SCRATCH_DIR = str(BASE_DIR / "scratch")
PROMPTS_DIR = str(BASE_DIR / "prompts")
CRYSTALLIZED_FILE = str(BASE_DIR / "memory" / "crystallized.json")
OPEN_KNOTS_FILE = str(BASE_DIR / "memory" / "open_knots.json")
SCRATCH_FILE = str(BASE_DIR / "scratch" / "last_cycle.json")
LEDGER_FILE = str(BASE_DIR / "memory" / "ledger.jsonl")
STATE_FILE = str(BASE_DIR / "memory" / "state.json")
ARCHIVE_DIR = str(BASE_DIR / "archive")

# Knots closer than this (cosine) merge into one knot that keeps every wording as a variant.
KNOT_DEDUP_THRESHOLD = float(os.environ.get("KNOT_DEDUP_THRESHOLD", "0.9"))
# Unmerged translations re-offered to the next critic call (most recent first; older stay in the ledger).
PENDING_TRANSLATIONS_MAX = int(os.environ.get("PENDING_TRANSLATIONS_MAX", "10"))
DG_PROMPT_FILE = str(BASE_DIR / "prompts" / "dg_prompt.txt")
CC_PROMPT_FILE = str(BASE_DIR / "prompts" / "cc_prompt.txt")
