#!/usr/bin/env bash
# Stop hook for Claude Code — fires after every assistant turn.
#
# Two responsibilities:
#   1. Append a one-line entry to a per-day raw log (low value, skip if you
#      don't want noise)
#   2. Every 10 turns, inject a systemMessage nudging /save-session
#
# Install:
#   cp this file to ~/.local/share/cmlp/hooks/on-stop.sh
#   chmod +x ~/.local/share/cmlp/hooks/on-stop.sh
#   add to ~/.claude/settings.json (see settings.hooks.json in this dir)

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

# Every 10 turns, inject a nudge
COUNT=$(wc -l < "$LOGFILE" 2>/dev/null || echo "0")
if [ "$((COUNT % 10))" -eq "0" ] && [ "$COUNT" -gt "0" ]; then
  cat << 'EOF'
{
  "decision": "approve",
  "systemMessage": "[reminder] You've had ${COUNT} turns in this session. Consider running /save-session before context grows too large, and /compact or starting a new session if context usage is high."
}
EOF
fi
