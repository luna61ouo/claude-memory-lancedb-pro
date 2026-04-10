"""claude-memory-lancedb-pro

Hybrid retrieval LanceDB memory system for AI agents.
A Python reimplementation of win4r/memory-lancedb-pro tailored for Claude Code.

All configuration is read from environment variables with sensible defaults.
For persistent config, source a config file before running:

    set -a && source ~/.config/cmlp/config.env && set +a
"""

import os
from pathlib import Path

__version__ = "0.1.0"

# ── Storage ──────────────────────────────────────────────────────────────────
DB_PATH = os.environ.get(
    "CMLP_DB_PATH",
    str(Path.home() / ".local/share/cmlp/lancedb")
)
TABLE_NAME = os.environ.get("CMLP_TABLE_NAME", "memories")

# ── Embedding ────────────────────────────────────────────────────────────────
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
EMBEDDING_MODEL = os.environ.get("CMLP_EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_DIM = int(os.environ.get("CMLP_EMBEDDING_DIM", "1536"))

# ── Retrieval pipeline (matches win4r/memory-lancedb-pro defaults) ───────────
VECTOR_WEIGHT = float(os.environ.get("CMLP_VECTOR_WEIGHT", "0.7"))
BM25_WEIGHT = float(os.environ.get("CMLP_BM25_WEIGHT", "0.3"))
BM25_BONUS = float(os.environ.get("CMLP_BM25_BONUS", "0.15"))

IMPORTANCE_BASE_WEIGHT = float(os.environ.get("CMLP_IMPORTANCE_BASE", "0.7"))
LENGTH_NORM_ANCHOR = int(os.environ.get("CMLP_LENGTH_NORM_ANCHOR", "500"))
RECENCY_HALF_LIFE_DAYS = float(os.environ.get("CMLP_RECENCY_HALF_LIFE", "60"))
TIME_DECAY_HALF_LIFE_DAYS = float(os.environ.get("CMLP_TIME_DECAY_HALF_LIFE", "60"))
HARD_MIN_SCORE = float(os.environ.get("CMLP_HARD_MIN_SCORE", "0.01"))
MMR_SIMILARITY_THRESHOLD = float(os.environ.get("CMLP_MMR_THRESHOLD", "0.85"))

# Dedup threshold for store.py (cosine similarity above which a new entry is
# considered a duplicate of an existing one)
DEDUP_THRESHOLD = float(os.environ.get("CMLP_DEDUP_THRESHOLD", "0.95"))

# ── Category importance defaults ─────────────────────────────────────────────
CATEGORY_IMPORTANCE = {
    "preference": 0.85,
    "fact": 0.80,
    "decision": 0.85,
    "entity": 0.70,
    "reflection": 0.65,
    "other": 0.60,
}

# ── Query expansion map (colloquial → technical) ─────────────────────────────
# Defaults are English. To customize, set CMLP_EXPANSION_MAP_PATH to a JSON file:
#   {"broken": ["error", "fail", "crash"], ...}
DEFAULT_EXPANSION_MAP = {
    "broken": ["error", "fail", "crash"],
    "stuck": ["hang", "freeze", "timeout"],
    "slow": ["performance", "latency", "lag"],
    "missing": ["lost", "deleted", "not found"],
    "down": ["offline", "outage", "crash"],
}


def load_expansion_map() -> dict:
    """Load query expansion map from CMLP_EXPANSION_MAP_PATH (JSON), else default."""
    path = os.environ.get("CMLP_EXPANSION_MAP_PATH", "")
    if path and os.path.exists(path):
        import json
        try:
            with open(path) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return DEFAULT_EXPANSION_MAP


EXPANSION_MAP = load_expansion_map()

# ── Dream cycle ──────────────────────────────────────────────────────────────
# Path to the directory containing Claude Code transcript JSONL files.
# Defaults to ~/.claude/projects (Claude Code's standard location).
TRANSCRIPT_DIR = os.environ.get(
    "CMLP_TRANSCRIPT_DIR",
    str(Path.home() / ".claude" / "projects")
)
# Command to invoke for transcript summarization. Defaults to `claude` CLI
# (Anthropic's Claude Code CLI). Set to any command that accepts -p / --model.
SUMMARIZER_CMD = os.environ.get("CMLP_SUMMARIZER_CMD", "claude")
SUMMARIZER_MODEL = os.environ.get("CMLP_SUMMARIZER_MODEL", "opus")

# ── Notifications (optional) ─────────────────────────────────────────────────
DISCORD_WEBHOOK_URL = os.environ.get("CMLP_DISCORD_WEBHOOK", "")


def ensure_db_dir():
    """Create the parent directory for DB_PATH if it doesn't exist."""
    Path(DB_PATH).mkdir(parents=True, exist_ok=True)
