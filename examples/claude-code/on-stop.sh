#!/usr/bin/env bash
# Stop hook for Claude Code — fires after every assistant turn.
#
# Writes a one-line entry per turn to a per-day raw log. Low value on its
# own; the cleanup cycle prunes these after a few days. Skip installing
# this hook if you don't want the log noise — SessionEnd + PreCompact
# (see on-session-end.sh) are the primary path for getting conversations
# into the vector store.
#
# Install:
#   cp this file to ~/.local/share/cmlp/hooks/on-stop.sh
#   chmod +x ~/.local/share/cmlp/hooks/on-stop.sh
#   Wire it up in ~/.claude/settings.json (see settings.hooks.json).

set -euo pipefail

LOGDIR="${CMLP_STOP_LOG_DIR:-$HOME/.local/share/cmlp/stop-logs}"
mkdir -p "$LOGDIR"
LOGFILE="$LOGDIR/$(date +%Y-%m-%d).jsonl"

# Read stdin (Claude Code passes hook event JSON)
INPUT=$(cat)

# Append a compact entry
python3 -c "
import json, sys, datetime

try:
    data = json.loads('''$INPUT''') if '''$INPUT'''.strip() else {}
except Exception:
    data = {}

entry = {
    'timestamp': datetime.datetime.now().isoformat(timespec='seconds'),
    'session_id': data.get('session_id', ''),
    'stop_hook_active': data.get('stop_hook_active', False),
}
entry = {k: v for k, v in entry.items() if v}
print(json.dumps(entry, ensure_ascii=False))
" >> "$LOGFILE" 2>/dev/null || {
  echo "{\"timestamp\":\"$(date -Iseconds)\"}" >> "$LOGFILE"
}
