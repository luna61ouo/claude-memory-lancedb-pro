# Tuning the retrieval pipeline

All scoring constants are exposed as environment variables. This page tells
you what each one does and when you might want to change it.

**Defaults match `win4r/memory-lancedb-pro` and are sane for most users.**
Don't tune blindly — observe a problem first, then change one variable at a
time and test.

## Quick reference

| Env var | Default | What it does |
|---|---|---|
| `CMLP_VECTOR_WEIGHT` | `0.7` | Reserved (not currently active in fusion) |
| `CMLP_BM25_WEIGHT` | `0.3` | Reserved (not currently active in fusion) |
| `CMLP_BM25_BONUS` | `0.15` | How much a keyword hit boosts vector score |
| `CMLP_IMPORTANCE_BASE` | `0.7` | Importance weight floor (0.7 = importance ranges from 0.7×–1.0×) |
| `CMLP_LENGTH_NORM_ANCHOR` | `500` | Char count where length penalty starts |
| `CMLP_RECENCY_HALF_LIFE` | `60` | Days for recency boost to halve |
| `CMLP_TIME_DECAY_HALF_LIFE` | `60` | Days for time decay to halve (extended by access) |
| `CMLP_HARD_MIN_SCORE` | `0.01` | Drop results below this final score |
| `CMLP_MMR_THRESHOLD` | `0.85` | Cosine sim above which to dedup at MMR stage |
| `CMLP_DEDUP_THRESHOLD` | `0.95` | Cosine sim above which writes are blocked as duplicates |

## When to tune

### "Search returns garbage / unrelated entries"

Likely causes:
- Your store has too few memories — vector search needs density to work.
  **Check `cmlp stats`. Below ~50 entries, all rankings are noisy.**
- Your `CMLP_HARD_MIN_SCORE` is too low. Try `0.05` to filter aggressively.
- Bad query — try rephrasing. Vector search is unforgiving of vague queries.

### "Search misses obvious matches"

Likely causes:
- The matching entry has very low importance and got down-weighted.
  Set `CMLP_IMPORTANCE_BASE=0.85` (more uniform weighting).
- The matching entry is old and time decay buried it. Increase
  `CMLP_TIME_DECAY_HALF_LIFE=180` or even `365`.
- The query terms don't appear literally in the entry. Check by running
  `cmlp recall "..." --json` and inspecting the `bm25` field.

### "Recent memories dominate everything"

Likely causes:
- `CMLP_RECENCY_HALF_LIFE` is too short. Try `180` (six months).

### "Old memories never surface even when relevant"

Likely causes:
- `CMLP_TIME_DECAY_HALF_LIFE` is too short. Try `180` or `365`.
- Your access tracking isn't working. Check `metadata` field of an old
  entry: `cmlp recall "..." --json | jq '.[0].metadata'`. If
  `accessCount` is 0 for everything, the write-back step is failing
  silently. Check write permissions on the LanceDB directory.

### "Dedup on write blocks legitimate distinct memories"

Lower `CMLP_DEDUP_THRESHOLD`. Default `0.95` is fairly strict. Try `0.97`
to allow more variations.

### "Search returns near-duplicates in top-k"

MMR isn't aggressive enough. Lower `CMLP_MMR_THRESHOLD=0.75`.

## Per-language tips

### Chinese / Japanese / Korean

- `text-embedding-3-small` handles CJK well. No model change needed.
- Custom `CMLP_EXPANSION_MAP_PATH` is useful — see the win4r/memory-lancedb-pro
  defaults for an example Chinese expansion map.
- The BM25 tokenizer treats each CJK char as one token, which is roughly
  right for Chinese but not great for Japanese/Korean. If you need
  better CJK tokenization, replace `tokenize()` in `cmlp/search.py` with
  a proper segmenter (jieba for ZH, mecab for JA, kkma for KO).

### Mostly code / technical content

- Lower `CMLP_LENGTH_NORM_ANCHOR=200` so very long code-heavy entries are
  penalized less.
- Consider `text-embedding-3-large` for higher fidelity if you can afford
  the API cost: `CMLP_EMBEDDING_MODEL=text-embedding-3-large
  CMLP_EMBEDDING_DIM=3072`.

## Logging your tuning

If you change defaults, **document why** in your `~/.config/cmlp/config.env`
as comments. Future-you (or your colleagues) will thank you.
