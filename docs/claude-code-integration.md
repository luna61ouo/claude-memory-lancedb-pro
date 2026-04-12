# Claude Code integration

This guide walks you through wiring `cmlp` into [Claude Code](https://claude.com/claude-code)
as a persistent cross-session memory layer. After setup, your agent will:

- **Auto-recall** relevant past memories before answering "remember when..." questions
- **Save key decisions/facts** when you run `/save-session`
- **Get nudged** every 10 conversation turns to save the session
- **Summarize yesterday's transcripts** unattended overnight via cron
- (Optional) **Notify you on Discord** when the dream cycle completes

All four pieces are independent — adopt only the ones you want.

---

## Prerequisites

- Claude Code installed and working (`claude --version`)
- `cmlp` installed via `./install.sh` (see [README](../README.md))
- `OPENAI_API_KEY` set in `~/.config/cmlp/config.env`
- `cmlp init` has been run (LanceDB store exists)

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

## 2. `/save-session` slash command

Create `~/.claude/commands/save-session.md` with the content from
[`examples/claude-code/save-session.md`](../examples/claude-code/save-session.md).

Then in any Claude Code session, run `/save-session` and the agent will:

1. Summarize the conversation into key decisions, facts, change log, and todos
2. Write a markdown file under `~/.claude/projects/<encoded-cwd>/memory/sessions/`
3. Pipe each "decision" and "fact" bullet through `cmlp store` (with cosine
   dedup so re-running is idempotent)

---

## 3. Stop hook (per-turn nudge)

The Stop hook fires after every assistant turn. The example hook does two
things:

1. **Appends a one-line entry** to a per-day raw log (optional, low value)
2. **Every 10 turns, injects a `systemMessage`** that nudges you to
   `/save-session` before context grows too large

Install:

```bash
mkdir -p ~/.local/share/cmlp/hooks
cp examples/claude-code/on-stop.sh ~/.local/share/cmlp/hooks/
chmod +x ~/.local/share/cmlp/hooks/on-stop.sh
```

Add to `~/.claude/settings.json`:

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

Replace `/home/YOU/` with your actual home directory.

A complete example is in [`examples/claude-code/settings.hooks.json`](../examples/claude-code/settings.hooks.json).

---

## 4. Dream cycle cron

Run the dream cycle once a day to summarize yesterday's transcripts unattended:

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

Raw Stop-hook logs and session summaries accumulate forever unless pruned.
The dream cycle consumes raw logs each morning, and session summaries have
already been consolidated into the vector store — so both layers are safe to
prune on a short window.

Add a second cron entry, 30 minutes after the dream cycle:

```
30 4 * * * bash -lc 'set -a && source ~/.config/cmlp/config.env && set +a && /home/YOU/path/to/venv/bin/cmlp cleanup >> ~/.local/share/cmlp/cleanup.log 2>&1'
```

Defaults:

| Layer | Retention | Rationale |
|---|---|---|
| Raw logs (`*.jsonl`)       | 3 days  | Dream consumes them within 24h; buffer is for debug |
| Session summaries (`session_*.md`) | 14 days | Older content has already landed in LanceDB |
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
2. ✅ `/save-session` slash command (use it manually for a few sessions to get
   a feel for what gets stored)
3. ✅ Stop hook (turn this on after you've used `/save-session` enough to know
   when you want the nudge)
4. ✅ Dream cycle cron (turn on last; verify a manual `cmlp dream` works first)
5. ✅ Cleanup cycle cron (turn on once the dream cycle is proven — verify with
   `cmlp cleanup --dry-run --verbose` first)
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

# 3. Manual dream cycle
cmlp dream --date $(date +%Y-%m-%d)
# Check ~/.local/share/cmlp/dream-log.md for a new entry

# 4. Stop hook nudge
# Have 10+ turns in a Claude Code session and watch for the systemMessage
# "Consider running /save-session"
```

---

## Troubleshooting

### `cmlp recall` returns nothing

- Check `cmlp stats` — is the store populated?
- Check `OPENAI_API_KEY` is set in the shell where you're running `cmlp`
- Check `CMLP_DB_PATH` matches the location where data was written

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

### Stop hook doesn't fire

- Validate `~/.claude/settings.json` is valid JSON
- Hook script must be executable (`chmod +x`)
- Hook script must finish within `timeout` seconds
- Test the script manually: `echo '{}' | ~/.local/share/cmlp/hooks/on-stop.sh`

### Cleanup deleted files you didn't want deleted

- Always test with `cmlp cleanup --dry-run --verbose` before enabling cron
- Check `CMLP_STOP_LOG_DIR` and `CMLP_SESSIONS_DIR` point at the right paths —
  they may differ from cmlp's defaults if your Stop hook or `/save-session`
  command writes elsewhere
- Raise retention if you find yourself grepping old summaries: set
  `CMLP_SESSION_RETENTION_DAYS=30` in `config.env`
- Cleanup only touches `*.jsonl` (for raw logs) and `session_*.md` (for
  session summaries) — other files in those directories are left alone
