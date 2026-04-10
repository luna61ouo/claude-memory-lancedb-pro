"""Hybrid retrieval over a LanceDB memory store.

Pipeline (matches win4r/memory-lancedb-pro defaults):
  1. Query expansion (colloquial → technical)
  2. Vector search + BM25-like keyword matching
  3. RRF fusion
  4. Multi-stage ranking (recency, importance, length norm, time decay)
  5. Noise filtering
  6. MMR diversity dedup
  7. Access tracking write-back

Usage (as a CLI):
    python -m cmlp.search "query" [--limit N] [--json]
    python -m cmlp.search --list-all [--limit N]
    python -m cmlp.search --stats

Usage (as a module):
    from cmlp.search import search
    results = search("how do I configure X?", limit=5)
"""

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.request

from cmlp import (
    DB_PATH,
    TABLE_NAME,
    OPENAI_API_KEY,
    EMBEDDING_MODEL,
    EMBEDDING_DIM,
    BM25_BONUS,
    IMPORTANCE_BASE_WEIGHT,
    LENGTH_NORM_ANCHOR,
    RECENCY_HALF_LIFE_DAYS,
    TIME_DECAY_HALF_LIFE_DAYS,
    HARD_MIN_SCORE,
    MMR_SIMILARITY_THRESHOLD,
    EXPANSION_MAP,
)


# ── Query expansion ──────────────────────────────────────────────────────────
def expand_query(query: str) -> str:
    """Expand colloquial trigger terms to technical equivalents.

    Triggers and expansions are loaded from cmlp.EXPANSION_MAP, which can be
    overridden via CMLP_EXPANSION_MAP_PATH (a JSON file).
    """
    extras = []
    for trigger, expansions in EXPANSION_MAP.items():
        if trigger in query:
            extras.extend(expansions)
    if extras:
        return query + " " + " ".join(extras[:5])
    return query


# ── Noise filter ─────────────────────────────────────────────────────────────
NOISE_PATTERNS = [
    # Agent denial / "I don't know" responses
    r"(?i)I don't have any information",
    r"(?i)I wasn't able to find",
    # Meta-questions
    r"(?i)do you remember",
    r"(?i)did I mention",
    # Short conversational boilerplate
    r"^(hi|hello|ok|okay|thanks|bye|sure)$",
]


def is_noise(text: str) -> bool:
    """Filter out noise entries (denials, meta-questions, very short greetings)."""
    if len(text.strip()) < 5:
        return True
    for pat in NOISE_PATTERNS:
        if re.search(pat, text.strip()):
            if len(text.strip()) < 30:
                return True
    return False


# ── Embedding ────────────────────────────────────────────────────────────────
def get_embedding(text: str) -> list[float]:
    body = json.dumps({
        "model": EMBEDDING_MODEL,
        "input": text,
        "dimensions": EMBEDDING_DIM,
    }).encode()
    req = urllib.request.Request(
        "https://api.openai.com/v1/embeddings",
        data=body,
        headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)["data"][0]["embedding"]


# ── BM25-like keyword matching ───────────────────────────────────────────────
def tokenize(text: str) -> set[str]:
    """Simple tokenizer that keeps CJK characters as individual tokens."""
    text = text.lower()
    return set(re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]', text))


def bm25_match(query_tokens: set[str], doc_text: str) -> float:
    """Simple BM25-like score: fraction of query tokens found in the document."""
    if not query_tokens:
        return 0.0
    doc_tokens = tokenize(doc_text)
    hits = query_tokens & doc_tokens
    return len(hits) / len(query_tokens)


# ── Scoring stages ───────────────────────────────────────────────────────────
def recency_boost(timestamp_ms: float) -> float:
    if not timestamp_ms:
        return 0.0
    age_days = (time.time() * 1000 - timestamp_ms) / (86400 * 1000)
    return math.exp(-math.log(2) * age_days / RECENCY_HALF_LIFE_DAYS) * 0.1


def time_decay(timestamp_ms: float, access_count: int = 0,
               last_access_ms: float = 0) -> float:
    """Time decay with access reinforcement.

    Frequently/recently accessed memories decay more slowly, up to 3x the
    base half-life.
    """
    if not timestamp_ms:
        return 1.0
    age_days = (time.time() * 1000 - timestamp_ms) / (86400 * 1000)

    access_boost = 0.0
    if access_count > 0 and last_access_ms > 0:
        access_age_days = (time.time() * 1000 - last_access_ms) / (86400 * 1000)
        access_freshness = math.exp(-math.log(2) * access_age_days / 30.0)
        access_boost = access_freshness * math.log(1 + access_count)

    effective_half_life = TIME_DECAY_HALF_LIFE_DAYS * (1 + access_boost)
    effective_half_life = min(effective_half_life, TIME_DECAY_HALF_LIFE_DAYS * 3)

    return math.exp(-math.log(2) * age_days / effective_half_life)


def length_norm(text: str) -> float:
    char_len = len(text)
    if char_len <= LENGTH_NORM_ANCHOR:
        return 1.0
    return 1.0 / (1.0 + math.log2(char_len / LENGTH_NORM_ANCHOR))


def cosine_sim(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


# ── Main search ──────────────────────────────────────────────────────────────
def search(query: str, limit: int = 5):
    """Run hybrid retrieval over the memory store and return ranked results."""
    import lancedb

    # 1. Query expansion
    expanded = expand_query(query)
    query_tokens = tokenize(expanded)

    # 2. Get embedding
    query_vec = get_embedding(expanded)

    # 3. Vector search (more candidates than `limit` to leave room for fusion)
    db = lancedb.connect(DB_PATH)
    tbl = db.open_table(TABLE_NAME)
    candidate_n = min(40, max(1, tbl.count_rows()))
    results = tbl.search(query_vec).limit(candidate_n).to_arrow()

    candidates = []
    for i in range(results.num_rows):
        text = results.column("text")[i].as_py()
        vec_distance = float(results.column("_distance")[i].as_py())
        vec_score = max(0.0, 1.0 - vec_distance)

        # 4. BM25 matching
        bm25 = bm25_match(query_tokens, text)

        # 5. RRF fusion
        fused = vec_score + (bm25 * BM25_BONUS * vec_score) if bm25 > 0 else vec_score

        cat = results.column("category")[i].as_py()
        importance = float(results.column("importance")[i].as_py())
        ts = float(results.column("timestamp")[i].as_py())
        mem_id = results.column("id")[i].as_py()
        raw_meta = results.column("metadata")[i].as_py()
        try:
            meta = json.loads(raw_meta) if raw_meta and raw_meta != "{}" else {}
        except (json.JSONDecodeError, TypeError):
            meta = {}
        access_count = meta.get("accessCount", 0)
        last_access = meta.get("lastAccessTime", 0)

        # 6. Multi-stage ranking
        score = fused + recency_boost(ts)
        score *= (IMPORTANCE_BASE_WEIGHT + (1 - IMPORTANCE_BASE_WEIGHT) * importance)
        score *= length_norm(text)
        score *= time_decay(ts, access_count, last_access)

        if is_noise(text):
            continue
        if score < HARD_MIN_SCORE:
            continue

        candidates.append({
            "id": mem_id,
            "text": text,
            "category": cat,
            "importance": importance,
            "score": round(score, 4),
            "vec_sim": round(vec_score, 4),
            "bm25": round(bm25, 4),
            "fused": round(fused, 4),
            "timestamp": ts,
            "vector": [float(results.column("vector")[i].as_py()[j])
                       for j in range(EMBEDDING_DIM)] if limit <= 10 else [],
        })

    candidates.sort(key=lambda x: x["score"], reverse=True)

    # 7. MMR diversity dedup
    selected = []
    for cand in candidates:
        if len(selected) >= limit:
            break
        is_dup = False
        for sel in selected:
            if cand.get("vector") and sel.get("vector"):
                sim = cosine_sim(cand["vector"], sel["vector"])
                if sim > MMR_SIMILARITY_THRESHOLD:
                    is_dup = True
                    break
            overlap = len(tokenize(cand["text"]) & tokenize(sel["text"])) / max(1, len(tokenize(cand["text"])))
            if overlap > 0.8:
                is_dup = True
                break
        if not is_dup:
            selected.append(cand)

    for s in selected:
        s.pop("vector", None)

    # 8. Access tracking write-back
    if selected:
        _update_access(tbl, [s["id"] for s in selected])

    return selected


def _update_access(tbl, mem_ids: list[str]):
    """Increment accessCount and update lastAccessTime for retrieved memories."""
    try:
        now_ms = time.time() * 1000
        for mem_id in mem_ids:
            row = tbl.search().where(f"id = '{mem_id}'").limit(1).to_arrow()
            if row.num_rows == 0:
                continue
            raw_meta = row.column("metadata")[0].as_py()
            try:
                meta = json.loads(raw_meta) if raw_meta and raw_meta != "{}" else {}
            except (json.JSONDecodeError, TypeError):
                meta = {}

            meta["accessCount"] = meta.get("accessCount", 0) + 1
            meta["lastAccessTime"] = now_ms

            tbl.update(where=f"id = '{mem_id}'", values={"metadata": json.dumps(meta)})
    except Exception:
        pass  # non-critical, don't break search


def list_all(limit: int = 40):
    """List the most recent memories (excluding noise)."""
    import lancedb
    db = lancedb.connect(DB_PATH)
    tbl = db.open_table(TABLE_NAME)
    rows = tbl.to_arrow()
    memories = []
    for i in range(rows.num_rows):
        text = rows.column("text")[i].as_py()
        if is_noise(text):
            continue
        memories.append({
            "id": rows.column("id")[i].as_py(),
            "text": text[:200],
            "category": rows.column("category")[i].as_py(),
            "importance": float(rows.column("importance")[i].as_py()),
            "timestamp": float(rows.column("timestamp")[i].as_py()),
        })
    memories.sort(key=lambda x: x["timestamp"], reverse=True)
    return memories[:limit]


def stats():
    """Return summary stats about the memory store."""
    import lancedb
    db = lancedb.connect(DB_PATH)
    tbl = db.open_table(TABLE_NAME)
    rows = tbl.to_arrow()
    categories: dict[str, int] = {}
    noise_count = 0
    for i in range(rows.num_rows):
        text = rows.column("text")[i].as_py()
        if is_noise(text):
            noise_count += 1
            continue
        cat = rows.column("category")[i].as_py()
        categories[cat] = categories.get(cat, 0) + 1
    return {
        "total_memories": rows.num_rows,
        "clean_memories": rows.num_rows - noise_count,
        "noise_filtered": noise_count,
        "categories": categories,
        "db_path": DB_PATH,
    }


def main():
    parser = argparse.ArgumentParser(description="Search the LanceDB memory store")
    parser.add_argument("query", nargs="?", default=None)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--list-all", action="store_true")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.stats:
        result = stats()
    elif args.list_all:
        result = list_all(args.limit)
    elif args.query:
        if not OPENAI_API_KEY:
            print("Error: OPENAI_API_KEY not set", file=sys.stderr)
            sys.exit(1)
        result = search(args.query, args.limit)
    else:
        parser.print_help()
        sys.exit(1)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if isinstance(result, dict) and "total_memories" in result:
            print(f"Total: {result['total_memories']} | "
                  f"Clean: {result['clean_memories']} | "
                  f"Noise: {result['noise_filtered']}")
            for cat, count in result["categories"].items():
                print(f"  {cat}: {count}")
        elif isinstance(result, list):
            if not result:
                print("(no relevant memories)")
            for i, mem in enumerate(result):
                print(f"\n{'='*60}")
                score_info = f"score={mem.get('score', '-')}"
                if 'vec_sim' in mem:
                    score_info += f" vec={mem['vec_sim']} bm25={mem['bm25']}"
                print(f"[{i+1}] {score_info} | {mem['category']} | "
                      f"importance={mem['importance']}")
                text = mem["text"]
                if len(text) > 500:
                    text = text[:500] + "..."
                print(text)


if __name__ == "__main__":
    main()
