#!/usr/bin/env bash
# install.sh — bootstrap claude-memory-lancedb-pro on a fresh system
#
# What it does:
#   1. Creates a Python venv at ./venv (or $VENV_DIR if set)
#   2. Installs cmlp into the venv
#   3. Creates ~/.config/cmlp/ and copies config.example.env if no config exists
#   4. Initializes the LanceDB store
#
# What it does NOT do (you do these manually after):
#   - Set OPENAI_API_KEY (edit ~/.config/cmlp/config.env)
#   - Install Stop hook into Claude Code settings.json
#   - Add dream cron job to crontab
#   - Set up Discord webhook
# See docs/claude-code-integration.md for those steps.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="${VENV_DIR:-$REPO_DIR/venv}"
CONFIG_DIR="${CMLP_CONFIG_DIR:-$HOME/.config/cmlp}"

echo "=== claude-memory-lancedb-pro installer ==="
echo "Repo:    $REPO_DIR"
echo "Venv:    $VENV_DIR"
echo "Config:  $CONFIG_DIR"
echo

# 1. Python check
if ! command -v python3 >/dev/null 2>&1; then
    echo "[!] python3 not found. Install Python 3.10+ first." >&2
    exit 1
fi

PY_VER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "[1/4] Python version: $PY_VER"

# 2. Create venv
if [ ! -d "$VENV_DIR" ]; then
    echo "[2/4] Creating venv at $VENV_DIR"
    python3 -m venv "$VENV_DIR"
else
    echo "[2/4] Venv already exists at $VENV_DIR (reusing)"
fi

# 3. Install cmlp into venv
echo "[3/4] Installing cmlp + dependencies"
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet -e "$REPO_DIR"

# 4. Set up config
mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"
if [ ! -f "$CONFIG_DIR/config.env" ]; then
    cp "$REPO_DIR/config.example.env" "$CONFIG_DIR/config.env"
    chmod 600 "$CONFIG_DIR/config.env"
    echo "[4/4] Created $CONFIG_DIR/config.env from template"
    echo "      ! Edit this file and set OPENAI_API_KEY before running cmlp"
else
    echo "[4/4] $CONFIG_DIR/config.env already exists (preserved)"
fi

echo
echo "=== Install complete ==="
echo
echo "Next steps:"
echo "  1. Edit $CONFIG_DIR/config.env and set OPENAI_API_KEY"
echo "  2. Activate the venv:"
echo "       source $VENV_DIR/bin/activate"
echo "  3. Source the config:"
echo "       set -a && source $CONFIG_DIR/config.env && set +a"
echo "  4. Initialize the LanceDB store:"
echo "       cmlp init"
echo "  5. Try a quick store + recall:"
echo "       cmlp store --text \"this is my first memory\" --category fact"
echo "       cmlp recall \"first memory\""
echo
echo "For Claude Code integration (Stop hook, dream cron, /save-session,"
echo "auto-recall in CLAUDE.md), see docs/claude-code-integration.md."
