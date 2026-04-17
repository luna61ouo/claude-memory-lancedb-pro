# claude-memory-lancedb-pro

> **Hybrid retrieval LanceDB memory for AI agents — a Python port of [win4r/memory-lancedb-pro](https://github.com/win4r/memory-lancedb-pro), tailored for Claude Code.**

[繁體中文 README](./README.zh-TW.md)

A drop-in long-term memory layer for AI agents (especially [Claude Code](https://claude.com/claude-code)) that combines vector search, BM25 keyword matching, RRF fusion, multi-stage ranking, MMR diversity, and access reinforcement — all backed by a local [LanceDB](https://lancedb.com) store.

**No server, no Docker, no external service** beyond an OpenAI key for embeddings (and optionally an LLM CLI for the daily "dream cycle" summarization).

---

## Why this exists

[Claude Code](https://claude.com/claude-code) ships with file-based memory (`CLAUDE.md` + project memory directory) but lacks **cross-session vector recall**. If you want your agent to remember a decision you made three weeks ago in a totally different project session, files alone won't get you there.

[win4r/memory-lancedb-pro](https://github.com/win4r/memory-lancedb-pro) is an excellent OpenClaw plugin (TypeScript) that solves this with a hybrid retrieval pipeline. **This repo is a Python reimplementation of that pipeline**, packaged as a standalone CLI + Python library, with first-class Claude Code integration:

- **SessionEnd + PreCompact hooks** that capture every conversation into the vector store automatically — no slash commands, no manual steps
- **Dream cycle cron** that consolidates anything the hooks missed (SIGKILL, crashes, reboots)
- **Auto-recall snippet** for `CLAUDE.md`
- **Optional Stop hook** for a per-turn raw log (grep-friendly; pruned by cleanup)
- **Optional Discord webhook** for dream cycle notifications

If you're already running OpenClaw, use the original TypeScript plugin. If you're on plain Claude Code (or any other AI agent that needs a memory layer), this is for you.

---

## Features

| Feature | Detail |
|---|---|
| **Hybrid retrieval** | Vector search + BM25 keyword matching, fused with RRF |
| **Multi-stage ranking** | Recency boost, importance weighting, length normalization, time decay |
| **Access reinforcement** | Frequently retrieved memories decay slower (up to 3× base half-life) |
| **MMR diversity dedup** | Avoid returning near-duplicates in the top-k |
| **Cosine dedup on write** | Prevents storing semantically identical entries |
| **Query expansion** | Colloquial → technical term mapping (customizable) |
| **Noise filtering** | Drops agent denials, meta-questions, conversational fillers |
| **Local-only storage** | LanceDB on disk, no servers |
| **Dream cycle** | Daily unattended summarization of Claude Code transcripts |

---

## Quick start

```bash
# 1. Clone and install
git clone https://github.com/luna61ouo/claude-memory-lancedb-pro
cd claude-memory-lancedb-pro
./install.sh

# 2. Set your OpenAI key
$EDITOR ~/.config/cmlp/config.env   # set OPENAI_API_KEY=sk-...

# 3. Activate venv and load config
source venv/bin/activate
set -a && source ~/.config/cmlp/config.env && set +a

# 4. Initialize the store
cmlp init

# 5. Store and recall a memory
cmlp store --text "Postgres connection pool max is 20 in production" --category fact
cmlp recall "what's the postgres pool size?"
```

---

## CLI

```
cmlp init                          Initialize the LanceDB store
cmlp store --text "..." [opts]     Store a memory
cmlp recall "query" [--limit N]    Search the memory store
cmlp dream [--date YYYY-MM-DD]     Run a dream cycle (yesterday by default)
cmlp cleanup [--dry-run] [opts]    Prune old raw logs & session summaries
cmlp extract <file.jsonl>          Extract conversation text from a transcript
cmlp stats                         Show store statistics
```

You can also invoke any module directly: `python -m cmlp.search "query"`, `python -m cmlp.dream`, etc.

---

## Configuration

All config is via environment variables (typically loaded from `~/.config/cmlp/config.env`). See [`config.example.env`](./config.example.env) for the full list.

The only required variable is `OPENAI_API_KEY` (for embeddings). Everything else has sensible defaults.

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | *(required)* | OpenAI key for embeddings |
| `CMLP_DB_PATH` | `~/.local/share/cmlp/lancedb` | LanceDB store location |
| `CMLP_TABLE_NAME` | `memories` | Table name |
| `CMLP_EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI embedding model |
| `CMLP_EMBEDDING_DIM` | `1536` | Embedding dimension |
| `CMLP_TRANSCRIPT_DIR` | `~/.claude/projects` | Where dream cycle looks for transcripts |
| `CMLP_SUMMARIZER_CMD` | `claude` | LLM CLI used by dream cycle |
| `CMLP_STOP_LOG_DIR` | `~/.local/share/cmlp/stop-logs` | Where the Stop hook writes raw `*.jsonl` logs (pruned by cleanup) |
| `CMLP_SESSIONS_DIR` | `~/.claude/projects` | Where `session_*.md` summaries live (walked recursively by cleanup) |
| `CMLP_RAW_LOG_RETENTION_DAYS` | `3` | Days to keep raw Stop-hook logs |
| `CMLP_SESSION_RETENTION_DAYS` | `14` | Days to keep session summary files |
| `CMLP_DISCORD_WEBHOOK` | *(empty)* | Optional Discord webhook for notifications |

For tuning the retrieval pipeline (RRF weights, half-lives, MMR threshold, etc.), see [`docs/tuning.md`](./docs/tuning.md).

---

## Claude Code integration

The big win of this project is that it slots into [Claude Code](https://claude.com/claude-code) as a **persistent cross-session memory layer**. The integration has three main pieces (plus optional sugar):

1. **Auto-recall in `CLAUDE.md`** — your agent searches the memory store before answering "remember when..." questions
2. **SessionEnd + PreCompact hooks** — every time a session ends (`Ctrl+D` / `/exit` / `/clear` / `/new`) or context compacts (`/compact` or auto), the transcript is summarized into the vector store in the background. Zero manual effort.
3. **Dream cycle cron** — overnight fallback that catches anything the hooks missed (SIGKILL, crashes, reboots). Cosine dedup keeps hook + cron safe to run together.

See **[`docs/claude-code-integration.md`](./docs/claude-code-integration.md)** for the full step-by-step setup.

Example snippets are in [`examples/claude-code/`](./examples/claude-code/).

---

## Architecture

For a deep dive into how the retrieval pipeline works (and why each stage exists), see [`docs/architecture.md`](./docs/architecture.md).

```
query
  │
  ▼
[1] expand colloquialisms ──► expanded query
  │
  ▼
[2] OpenAI embedding ──► vector
  │
  ▼
[3] LanceDB vector search (top 40) ──► candidates
  │
  ▼
[4] BM25 keyword overlap ──► (vec_score, bm25)
  │
  ▼
[5] RRF fusion ──► fused
  │
  ▼
[6] multi-stage ranking
       ├─ + recency boost
       ├─ × importance weight
       ├─ × length normalization
       └─ × time decay (with access reinforcement)
  │
  ▼
[7] noise filter + min-score cutoff
  │
  ▼
[8] sort by score, MMR diversity dedup
  │
  ▼
[9] write back accessCount + lastAccessTime
  │
  ▼
top-k results
```

---

## Credits

This project is a Python reimplementation of [**win4r/memory-lancedb-pro**](https://github.com/win4r/memory-lancedb-pro), an OpenClaw plugin written in TypeScript by [@win4r](https://github.com/win4r). All credit for the retrieval pipeline design — vector + BM25, RRF fusion, multi-stage ranking with access reinforcement, MMR diversity — goes to the original project.

This Python port exists because:
- Many Claude Code users don't run OpenClaw and can't use the original plugin directly
- A standalone Python library is easier to embed in non-OpenClaw AI workflows
- Native Claude Code integration (Stop hook, dream cron, slash commands) needs first-class support

If you use OpenClaw, prefer the original TypeScript plugin.

---

## License

[MIT](./LICENSE) — same as the original project.

---

## Contributing

Issues and pull requests are welcome. Before opening a PR:
- Keep the retrieval pipeline behavior aligned with `win4r/memory-lancedb-pro` defaults unless there's a clear improvement (file an issue first to discuss)
- Add tests for new functionality
- Update both `README.md` and `README.zh-TW.md` for user-facing changes
