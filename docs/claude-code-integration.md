# Claude Code integration

This guide walks you through wiring `cmlp` into [Claude Code](https://claude.com/claude-code)
as a persistent cross-session memory layer. After setup, your agent will:

- **Auto-recall** relevant past memories before answering "remember when..." questions
- **Capture every session automatically** — when a session ends or context is
  compacted, the transcript is summarized into the vector store in the background
- **Consolidate anything missed** unattended overnight via the dream cycle cron
- (Optional) **Notify you on Discord** when the dream cycle completes

All pieces are independent — adopt only the ones you want.

---

## Prerequisites

- Claude Code installed and working (`claude --version`)
- `cmlp` installed via `./install.sh` (see [README](../README.md))
- `OPENAI_API_KEY` set in `~/.config/cmlp/config.env`
- `cmlp init` has been run (LanceDB store exists)
- `jq` installed (used by the SessionEnd/PreCompact hook to parse Claude Code's stdin)

Verify:

```bash
set -a && source ~/.config/cmlp/config.env && set +a
cmlp store --text "test memory from setup" --category fact
cmlp recall "test memory"
# Should return your test memory
```

---

## 1. Auto-recall snippet for `CLAUDE.md`

Add this section to your `~/.claude/CLAUDE.md` (or a project-specific
`CLAUDE.md`):

```markdown
## Auto-recall (vector memory)

When my message matches any of these conditions, you **must** run a vector
memory search before answering:

- Mentions "before", "last time", "earlier", "remember when", "we talked about"
- Asks "when did we...", "who said...", "where did we discuss..."
- Refers to a historical event or decision whose details you're not sure of
- File-based memory (CLAUDE.md, project memory dir) doesn't have the answer

Search command:

```bash
source ~/.config/cmlp/config.env
cmlp recall "<keywords>" --limit 5
```

Search order:
1. File-based memory (CLAUDE.md → project memory dir)
2. If insufficient → vector search via `cmlp recall`
3. If still insufficient → tell me you couldn't find it. **Do not fabricate.**
```

The complete snippet is in [`examples/claude-code/claude-md-snippet.md`](../examples/claude-code/claude-md-snippet.md).

---

## 2. SessionEnd + PreCompact hooks (primary capture path)

This is the core integration — every time a Claude Code session ends or
context is compacted, the transcript gets summarized into the vector store
in the background. No slash commands to remember, no manual nudges.

**When it fires:**

| Event | Triggers hook? |
|---|---|
| `Ctrl+D` / `/exit` | ✅ SessionEnd |
| `/clear` / `/new` | ✅ SessionEnd (Claude Code treats these as "end old session, start new") |
| `/compact` (manual) | ✅ PreCompact |
| Auto-compact (context near full) | ✅ PreCompact |
| SIGTERM / SSH disconnect | ✅ SessionEnd (usually) |
| `kill -9` / hard crash / power loss | ❌ — falls through to the dream cron |

**Install:**

```bash
mkdir -p ~/.local/share/cmlp/hooks
cp examples/claude-code/on-session-end.sh ~/.local/share/cmlp/hooks/
chmod +x ~/.local/share/cmlp/hooks/on-session-end.sh
```

**Wire it up in `~/.claude/settings.json`:**

```json
{
  "hooks": {
    "SessionEnd": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/home/YOU/.local/share/cmlp/hooks/on-session-end.sh",
            "timeout": 5
          }
        ]
      }
    ],
    "PreCompact": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/home/YOU/.local/share/cmlp/hooks/on-session-end.sh",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

Replace `/home/YOU/` with your actual home directory. The same script is
bound to both events — it dispatches based on `hook_event_name` from stdin.

**How it stays fast:** the hook reads the transcript path from stdin, then
uses `nohup … &` + `disown` to fork `cmlp dream --transcript <path>` into
the background and return immediately. Claude Code sees the hook complete
in milliseconds, so there's no user-visible delay when quitting. The
background job runs against `init` as its parent and completes on its own
(typically 20–60s for the LLM call).

A complete example is in [`examples/claude-code/settings.hooks.json`](../examples/claude-code/settings.hooks.json).

---

## 3. Stop hook (optional raw log)

The Stop hook fires after every assistant turn. The example hook writes a
compact one-line entry per turn to a per-day JSONL file — useful for
"what did I do this week" grep-style queries, but not required for the
memory system itself. The cleanup cycle prunes these after a few days.

Skip this hook if you don't want the log noise. The SessionEnd +
PreCompact hooks above are the real capture path.

**Install:**

```bash
cp examples/claude-code/on-stop.sh ~/.local/share/cmlp/hooks/
chmod +x ~/.local/share/cmlp/hooks/on-stop.sh
```

**Add to `~/.claude/settings.json`:**

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/home/YOU/.local/share/cmlp/hooks/on-stop.sh",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

Merge this with the SessionEnd/PreCompact block from section 2 — your
final `settings.json` should have all three under `"hooks"`.

---

## 4. Dream cycle cron (fallback consolidation)

With the SessionEnd + PreCompact hooks installed, most conversations
land in the vector store in real time. The dream cycle is the **fallback**
for anything the hooks missed — SIGKILL'd processes, system crashes,
reboots between `kill` and the hook firing.

Cosine dedup inside `cmlp store` makes the two paths safe to combine:
running both never produces duplicates, so install both without worry.

Run the dream cycle once a day:

```bash
crontab -e
```

Add:

```
0 4 * * * bash -lc 'set -a && source ~/.config/cmlp/config.env && set +a && /home/YOU/path/to/venv/bin/cmlp dream >> ~/.local/share/cmlp/dream.log 2>&1'
```

This runs daily at 04:00. The cron job:

1. Sources your config (so `OPENAI_API_KEY` and `CMLP_*` are set)
2. Runs `cmlp dream` (defaults to processing yesterday's transcripts)
3. Appends stdout/stderr to a log

**The dream cycle requires the `claude` CLI to be on PATH** by default
(it uses Claude itself as the summarizer). If you don't want that, set
`CMLP_SUMMARIZER_CMD` to your own LLM wrapper.

The complete crontab example is in [`examples/claude-code/crontab.example`](../examples/claude-code/crontab.example).

---

## 5. Cleanup cycle cron

Raw Stop-hook logs accumulate forever unless pruned. The dream cycle
consumes them each morning, so they're safe to drop on a short window.

Add a second cron entry, 30 minutes after the dream cycle:

```
30 4 * * * bash -lc 'set -a && source ~/.config/cmlp/config.env && set +a && /home/YOU/path/to/venv/bin/cmlp cleanup >> ~/.local/share/cmlp/cleanup.log 2>&1'
```

Defaults:

| Layer | Retention | Rationale |
|---|---|---|
| Raw logs (`*.jsonl`)       | 3 days  | Dream consumes them within 24h; buffer is for debug |
| Session summaries (`session_*.md`) | 14 days | Legacy artifacts from the retired `/save-session` flow, if present |
| LanceDB vector store       | permanent | Pruned only by the store's importance / time-decay scoring |

Override via environment (set in `~/.config/cmlp/config.env`):

```bash
CMLP_RAW_LOG_RETENTION_DAYS=3
CMLP_SESSION_RETENTION_DAYS=14
CMLP_STOP_LOG_DIR=$HOME/.local/share/cmlp/stop-logs
CMLP_SESSIONS_DIR=$HOME/.claude/projects
```

The sessions directory is walked recursively for every `memory/sessions/`
subdir it finds, matching Claude Code's per-project layout.

**Always test with `--dry-run` first**:

```bash
cmlp cleanup --dry-run --verbose
```

---

## 6. Optional: Discord webhook notifications

Get a Discord notification when the dream cycle completes:

1. Create a webhook in your Discord channel: **Server Settings → Integrations → Webhooks → New Webhook**, copy the URL
2. Add to `~/.config/cmlp/config.env`:

```bash
CMLP_DISCORD_WEBHOOK=https://discord.com/api/webhooks/.../...
```

That's it. Next dream cycle run will post a summary like:

> Dream cycle complete (2026-04-10) — scanned 3 / new 12 / dup 4

---

## Order of operations recommendation

If this is your first install:

1. ✅ Auto-recall snippet in `CLAUDE.md` (zero-cost, immediately useful)
2. ✅ SessionEnd + PreCompact hooks (the main event — every session now
   captured automatically)
3. ✅ Dream cycle cron (fallback; catches what the hooks missed)
4. ✅ Cleanup cycle cron (turn on once the dream cycle is proven — verify with
   `cmlp cleanup --dry-run --verbose` first)
5. ✅ Stop hook (optional raw log; only if you like grepping per-turn history)
6. ✅ Discord webhook (sugar — only after the rest is solid)

---

## Verifying the integration

After everything is set up, do a quick smoke test:

```bash
# 1. Manual store
cmlp store --text "Decided to use Postgres 17 for the new project" --category decision

# 2. Recall in a Claude Code session
# Open Claude Code, ask: "remember what database we picked for the new project?"
# The agent should run `cmlp recall` and find your stored decision.

# 3. SessionEnd hook smoke test
# Open Claude Code, have a real conversation for a few turns, then exit with
# Ctrl+D or /clear. Check the hook log:
tail ~/.local/share/cmlp/session-end.log
# You should see a "start" line and a "done" line, plus +N new memories.

# 4. Manual dream cycle
cmlp dream --date $(date +%Y-%m-%d)
# Check ~/.local/share/cmlp/dream-log.md for a new entry
```

---

## Troubleshooting

### `cmlp recall` returns nothing

- Check `cmlp stats` — is the store populated?
- Check `OPENAI_API_KEY` is set in the shell where you're running `cmlp`
- Check `CMLP_DB_PATH` matches the location where data was written

### SessionEnd / PreCompact hook doesn't fire

- Validate `~/.claude/settings.json` is valid JSON (`jq . ~/.claude/settings.json`)
- Hook script must be executable (`chmod +x`)
- Test the script manually:
  ```bash
  echo '{"transcript_path":"/path/to/some/transcript.jsonl","hook_event_name":"SessionEnd"}' \
    | ~/.local/share/cmlp/hooks/on-session-end.sh
  ```
  It should return in < 1s; a background `cmlp dream` will log to
  `~/.local/share/cmlp/session-end.log`.
- Check `~/.local/share/cmlp/session-end.log` for errors after a real session ends.
- `jq` must be on PATH — if `which jq` returns nothing, install it
  (`sudo apt install jq` / `brew install jq`).

### Hook fires but no memories get stored

- Check `cmlp` is on PATH inside `bash -lc` (the hook runs in a login shell):
  ```bash
  bash -lc 'which cmlp'
  ```
- Check `OPENAI_API_KEY` is in `~/.config/cmlp/config.env` and the hook
  picks it up (it sources the file before running `cmlp dream`).
- Check the log: `tail ~/.local/share/cmlp/session-end.log`.

### Dream cycle finds no transcripts

- Check `CMLP_TRANSCRIPT_DIR` matches your Claude Code projects path
- Claude Code stores transcripts under `~/.claude/projects/<encoded-cwd>/<session-id>.jsonl`
- The dream cycle filters by **mtime**, not filename, so make sure your system clock is correct

### Dream cycle summarization fails

- Default summarizer is `claude` CLI. Run `claude --version` to verify it's
  installed and on PATH
- The cron job needs `bash -lc` (login shell) to pick up PATH from `~/.profile`
  or `~/.bashrc`
- Check the log: `tail ~/.local/share/cmlp/dream.log`

### Cleanup deleted files you didn't want deleted

- Always test with `cmlp cleanup --dry-run --verbose` before enabling cron
- Check `CMLP_STOP_LOG_DIR` and `CMLP_SESSIONS_DIR` point at the right paths —
  they may differ from cmlp's defaults if your Stop hook writes elsewhere
- Raise retention if you find yourself grepping old summaries: set
  `CMLP_SESSION_RETENTION_DAYS=30` in `config.env`
- Cleanup only touches `*.jsonl` (for raw logs) and `session_*.md` (for
  session summaries) — other files in those directories are left alone
