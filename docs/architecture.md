# Architecture

This document explains how the retrieval pipeline works, stage by stage. The
design follows [win4r/memory-lancedb-pro](https://github.com/win4r/memory-lancedb-pro);
this Python port preserves the same defaults so behavior is comparable.

## Why hybrid retrieval?

Pure vector search is great at semantic similarity but bad at exact-keyword
recall. If you store *"Postgres pool max is 20 in prod"* and later ask
*"postgres pool 20"*, vector search may rank an unrelated, semantically
similar memory above the literal match.

BM25-style keyword matching is the inverse: great at exact terms but blind
to semantics.

**Hybrid retrieval** runs both, then fuses the scores. This project uses a
lightweight fusion (RRF-style boost) rather than a full BM25 inverted index,
because the candidate set is small (top-40 from vector search) so we can
afford a brute-force keyword pass.

## Pipeline stages

### 1. Query expansion

Defined in `cmlp/__init__.py:DEFAULT_EXPANSION_MAP`. Maps colloquial trigger
terms to a list of technical equivalents, then concatenates the matches into
the query before embedding.

```python
# default
{"broken": ["error", "fail", "crash"], ...}
```

User-overridable via `CMLP_EXPANSION_MAP_PATH=path/to/expansions.json`.
Useful for non-English use cases.

### 2. Embedding

OpenAI `text-embedding-3-small` at 1536 dimensions by default. Override with
`CMLP_EMBEDDING_MODEL` / `CMLP_EMBEDDING_DIM`. The embedding cost is the only
recurring API cost — local LanceDB queries are free.

### 3. Vector search

`tbl.search(query_vec).limit(40)` — pull the top-40 closest entries by cosine
distance from LanceDB's IVF index. We pull more than the user's `limit` to
leave headroom for re-ranking and dedup.

### 4. BM25 keyword overlap

For each candidate, tokenize text and compute `len(query_tokens ∩ doc_tokens)
/ len(query_tokens)`. The tokenizer keeps CJK characters as individual tokens,
so this works for Chinese / Japanese / Korean queries too.

This is **not** a true BM25 (no IDF, no length normalization at the term
level), but on a 40-candidate set it's good enough as a tiebreaker.

### 5. RRF fusion

```
fused = vec_score + (bm25 × BM25_BONUS × vec_score)   if bm25 > 0
fused = vec_score                                      otherwise
```

The default `BM25_BONUS = 0.15` means a perfect keyword hit boosts the vector
score by 15%. Tunable via `CMLP_BM25_BONUS`.

### 6. Multi-stage ranking

After fusion, four more transformations are applied:

| Stage | Formula | Effect |
|---|---|---|
| Recency boost | `+ exp(-ln2 × age_days / 60) × 0.1` | Recent memories get up to +0.1 |
| Importance weight | `× (0.7 + 0.3 × importance)` | Range: 0.7–1.0 |
| Length normalization | `× 1 / (1 + log2(chars / 500))` | Long entries downweighted |
| Time decay | `× exp(-ln2 × age_days / effective_half_life)` | Old memories fade |

**Time decay with access reinforcement** is the interesting one:

```
access_age_days   = (now - lastAccessTime) / 1 day
access_freshness  = exp(-ln2 × access_age_days / 30)
access_boost      = access_freshness × log(1 + accessCount)
effective_half    = TIME_DECAY_HALF_LIFE × (1 + access_boost)  capped at 3×
```

In English: a memory accessed often and recently has its half-life
extended (up to 3× the base 60 days). This is the "spaced repetition"
trick — every retrieval reinforces the memory's permanence.

### 7. Filtering

- **Noise filter**: drop entries matching `NOISE_PATTERNS` (agent denials,
  meta-questions, conversational fillers) if they're shorter than 30 chars
- **Hard min-score cutoff**: drop anything with final score < 0.01 (default,
  tunable via `CMLP_HARD_MIN_SCORE`)

### 8. Sort + MMR diversity dedup

Sort by final score descending, then walk the list and skip any candidate
that is "too similar" to one already selected:

- **Vector similarity**: cosine sim > `CMLP_MMR_THRESHOLD` (default 0.85)
- **Token overlap**: > 80% of new entry's tokens already in a selected entry

This prevents the top-k from being filled with rephrasings of the same fact.

### 9. Access tracking write-back

For every memory returned to the caller, the entry's `metadata` is updated:

- `accessCount += 1`
- `lastAccessTime = now`

This feeds back into stage 6 next time. Wrapped in try/except so a write
failure doesn't break search.

## Storage schema

LanceDB table `memories` (default name) with these columns:

| Column | Type | Description |
|---|---|---|
| `id` | string | UUID |
| `text` | string | The memory content |
| `vector` | float32[1536] | Embedding |
| `category` | string | One of: preference / fact / decision / entity / reflection / other |
| `scope` | string | Currently always "default"; reserved for multi-tenant use |
| `importance` | float | 0.0–1.0, set on write (defaults from `CATEGORY_IMPORTANCE`) |
| `timestamp` | float | Unix ms when stored |
| `metadata` | string | JSON blob: `{source, accessCount, lastAccessTime}` |

## Memory lifecycle

The system has three layers of persistence with very different lifespans:

| Layer | Lives in | Lifespan | Pruned by |
|---|---|---|---|
| Raw stop-hook logs | `$CMLP_STOP_LOG_DIR/*.jsonl` | ~3 days | `cmlp cleanup` |
| Session summaries  | `$CMLP_SESSIONS_DIR/.../session_*.md` | ~14 days | `cmlp cleanup` |
| LanceDB vector store | `$CMLP_DB_PATH` | permanent* | importance × time-decay scoring at query time |

\* *"Permanent" here means "never deleted." The retrieval pipeline still
deprioritizes stale entries via `RECENCY_HALF_LIFE_DAYS` and
`TIME_DECAY_HALF_LIFE_DAYS`, so an old memory only surfaces if it's
still highly relevant.*

The reason raw logs (and any legacy session summaries) can be pruned
aggressively is that their **long-term value is already captured in LanceDB**
by the SessionEnd/PreCompact hooks and the nightly dream cycle. The files
on disk are mid-term scratch space — useful for "what did I do last week"
questions that grep is faster for than a vector search, not for long-term
recall.

The cleanup cycle (`cmlp cleanup`) runs via cron 30 minutes after the dream
cycle, so raw logs are always consumed before they're pruned. See
[claude-code-integration.md](claude-code-integration.md#5-cleanup-cycle-cron).

## Comparison with the original

| | win4r/memory-lancedb-pro (TypeScript) | This port (Python) |
|---|---|---|
| Vector search | `@lancedb/lancedb` | `lancedb` (Python) |
| BM25 | Built-in | Hand-rolled overlap |
| Cross-encoder rerank | ✅ via OpenAI rerank API | ❌ (not yet ported) |
| Long-context chunking | ✅ | ❌ (one entry = one memory) |
| Multi-scope isolation | ✅ | Reserved field, not enforced |
| Management CLI | ✅ Rich CLI | Minimal CLI |
| Dream cycle | ❌ (not in original) | ✅ |
| Cleanup cycle | ❌ (not in original) | ✅ |
| Claude Code Stop hook | ❌ (not in original) | ✅ (example) |

If you need the cross-encoder rerank, chunking, or scope isolation, **use
the original TypeScript plugin via OpenClaw.**

## Why a Python port?

Three reasons:

1. **Distribution.** Many Claude Code users don't run OpenClaw and can't
   use the original directly. A standalone Python library is easier to
   adopt.
2. **Embedding into other Python AI stacks** — LangChain, LlamaIndex,
   custom RAG pipelines.
3. **Native Claude Code integration** — Stop hooks, dream cron, slash
   command templates that match Claude Code's hook system. These need to
   be first-class, not bolted on.
