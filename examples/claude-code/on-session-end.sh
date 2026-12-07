#!/usr/bin/env bash
# SessionEnd / PreCompact hook for Claude Code.
#
# Fires when a Claude Code session ends (Ctrl+D / /exit / /clear / /new /
# process kill) or right before context compaction. Reads the transcript
# path from the hook's stdin JSON, then kicks off `cmlp dream` in the
# background so the hook returns immediately — the user doesn't see a
# delay when exiting.
#
# This is the *primary* path for getting each conversation into the vector
# store. The daily `cmlp dream` cron is a fallback that catches anything
# this hook missed (e.g. SIGKILL or a crash); cosine dedup keeps the two
# from double-writing.
#
# Install:
#   cp this file to ~/.local/share/cmlp/hooks/on-session-end.sh
#   chmod +x ~/.local/share/cmlp/hooks/on-session-end.sh
#   Wire it up in ~/.claude/settings.json — see settings.hooks.json.
#
# Requirements:
#   - jq (for parsing the hook's stdin JSON)
#   - cmlp on PATH (installed via `pipx install .` or `pip install -e .`)
#   - ~/.config/cmlp/config.env with OPENAI_API_KEY set

set -euo pipefail
umask 077   # the log and memory store hold conversation summaries

INPUT=$(cat)
TRANSCRIPT=$(printf '%s' "$INPUT" | jq -r '.transcript_path // empty' 2>/dev/null || echo "")
EVENT=$(printf '%s' "$INPUT" | jq -r '.hook_event_name // "Unknown"' 2>/dev/null || echo "Unknown")

[ -n "$TRANSCRIPT" ] && [ -f "$TRANSCRIPT" ] || exit 0

LOGDIR="${CMLP_HOOK_LOG_DIR:-$HOME/.local/share/cmlp}"
mkdir -p "$LOGDIR"
LOGFILE="$LOGDIR/session-end.log"

# Wait a few seconds before invoking cmlp dream. The hook fires while the
# parent Claude Code is still shutting down; if we spawn the Opus-powered
# summarizer immediately, its child `claude` CLI races the parent for the
# auth credentials file and can fail. The sleep lets the parent finish
# exit cleanly first. Tune via CMLP_HOOK_STARTUP_DELAY (seconds).
STARTUP_DELAY="${CMLP_HOOK_STARTUP_DELAY:-5}"

# Detach the dream cycle from this hook process.
#   - `cmlp dream` can take 30-60s (LLM call + embedding + vector write);
#     Claude Code will kill the hook if it blocks for too long.
#   - `nohup` + `disown` lets the background job outlive the parent session,
#     so even if the user quits immediately after the hook fires the
#     summary still gets written.
#   - `bash -lc` so PATH picks up cmlp from the user's shell init (pipx
#     installs under ~/.local/bin which isn't always in cron/hook PATH).
#   - Values go in as positional arguments ($1..$4), never pasted into the
#     command string, so a quote in a path cannot become a command.
nohup bash -lc '
  sleep "$1"
  set -a
  [ -f "$HOME/.config/cmlp/config.env" ] && source "$HOME/.config/cmlp/config.env"
  set +a
  echo "[$(date "+%F %T")] [$2] start: $(basename "$3")" >> "$4"
  cmlp dream --transcript "$3" --date "$(date +%F)" >> "$4" 2>&1
  echo "[$(date "+%F %T")] [$2] done" >> "$4"
' _ "$STARTUP_DELAY" "$EVENT" "$TRANSCRIPT" "$LOGFILE" >/dev/null 2>&1 &
disown

exit 0
