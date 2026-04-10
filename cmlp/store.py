"""Store memories into a LanceDB vector database with cosine deduplication.

Usage (as a CLI):
    python -m cmlp.store --text "memory content" [--category CAT] [--importance N]
    python -m cmlp.store --file /path/to/note.md
    python -m cmlp.store --session /path/to/session.md  (parse a session file)

Usage (as a module):
    from cmlp.store import store_one, open_table
    tbl = open_table()
    store_one(tbl, "memory text", category="fact")
"""

import argparse
import json
import re
import sys
import time
import urllib.request
import uuid

from cmlp import (
    DB_PATH,
    TABLE_NAME,
    OPENAI_API_KEY,
    EMBEDDING_MODEL,
    EMBEDDING_DIM,
    CATEGORY_IMPORTANCE,
    DEDUP_THRESHOLD,
    ensure_db_dir,
)


def get_embedding(text: str) -> list[float]:
    """Get an embedding vector for `text` from OpenAI."""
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


def check_duplicate(tbl, vec: list[float], text: str, threshold: float = DEDUP_THRESHOLD):
    """Check whether a similar memory already exists (cosine sim above threshold)."""
    results = tbl.search(vec).limit(3).to_arrow()
    for i in range(results.num_rows):
        dist = float(results.column("_distance")[i].as_py())
        sim = 1.0 - dist
        if sim > threshold:
            existing = results.column("text")[i].as_py()
            return True, existing[:100]
    return False, None


def store_one(tbl, text: str, category: str = "other", importance: float | None = None,
              source: str = "manual"):
    """Store a single memory entry. Returns (id, status).

    status is "ok" on success, otherwise an explanation string ("too short",
    "duplicate: ...", etc.).
    """
    if len(text.strip()) < 10:
        return None, "too short"

    if importance is None:
        importance = CATEGORY_IMPORTANCE.get(category, 0.60)

    vec = get_embedding(text)

    is_dup, dup_text = check_duplicate(tbl, vec, text)
    if is_dup:
        return None, f"duplicate: {dup_text}..."

    entry = {
        "id": str(uuid.uuid4()),
        "text": text,
        "vector": vec,
        "category": category,
        "scope": "default",
        "importance": importance,
        "timestamp": time.time() * 1000,
        "metadata": json.dumps({"source": source}),
    }

    tbl.add([entry])
    return entry["id"], "ok"


def open_table():
    """Open (or create) the LanceDB memories table."""
    import lancedb
    ensure_db_dir()
    db = lancedb.connect(DB_PATH)
    if TABLE_NAME in db.table_names():
        return db.open_table(TABLE_NAME)
    # Create with a placeholder row to define the schema, then delete it
    schema_row = {
        "id": "_schema",
        "text": "_schema",
        "vector": [0.0] * EMBEDDING_DIM,
        "category": "other",
        "scope": "default",
        "importance": 0.0,
        "timestamp": 0.0,
        "metadata": "{}",
    }
    tbl = db.create_table(TABLE_NAME, data=[schema_row])
    tbl.delete("id = '_schema'")
    return tbl


def parse_session_file(filepath: str) -> list[dict]:
    """Parse a session markdown file into memory entries.

    Sample parser for markdown files structured with frontmatter and `## Section`
    headers. Extracts bullet points from sections whose header contains
    "decision" / "fact" / "discovery" / "finding" as individual memories.
    Adapt to your own session format as needed.
    """
    with open(filepath) as f:
        content = f.read()

    entries = []

    fm_match = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
    date = ""
    topic = ""
    if fm_match:
        for line in fm_match.group(1).split("\n"):
            if line.startswith("date:"):
                date = line.split(":", 1)[1].strip()
            elif line.startswith("topic:"):
                topic = line.split(":", 1)[1].strip()

    sections = re.split(r'^## ', content, flags=re.MULTILINE)

    for section in sections:
        if not section.strip():
            continue

        lines = section.strip().split("\n")
        header = lines[0].strip().lower()
        body = "\n".join(lines[1:]).strip()

        if not body or len(body) < 15:
            continue

        if "decision" in header:
            category, importance = "decision", 0.88
        elif "discovery" in header or "finding" in header or "fact" in header:
            category, importance = "fact", 0.82
        elif "change" in header:
            category, importance = "other", 0.70
        elif "todo" in header or "unfinished" in header:
            category, importance = "decision", 0.75
        else:
            category, importance = "other", 0.65

        prefix = f"[{date}] " if date else ""
        if topic:
            prefix += f"({topic}) "

        if category in ("decision", "fact"):
            bullets = re.findall(r'^[-*]\s+(.+)$', body, re.MULTILINE)
            if bullets:
                for bullet in bullets:
                    if len(bullet.strip()) >= 15:
                        entries.append({
                            "text": prefix + bullet.strip(),
                            "category": category,
                            "importance": importance,
                        })
                continue

        entries.append({
            "text": prefix + body,
            "category": category,
            "importance": importance,
        })

    return entries


def main():
    parser = argparse.ArgumentParser(description="Store memories into LanceDB")
    parser.add_argument("--text", default=None, help="Memory text to store")
    parser.add_argument("--category", default="other",
                        choices=list(CATEGORY_IMPORTANCE.keys()))
    parser.add_argument("--importance", type=float, default=None)
    parser.add_argument("--file", default=None,
                        help="Store entire file content as one memory")
    parser.add_argument("--session", default=None,
                        help="Parse a session markdown file into multiple entries")
    args = parser.parse_args()

    if not OPENAI_API_KEY:
        print("Error: OPENAI_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    tbl = open_table()

    if args.session:
        entries = parse_session_file(args.session)
        print(f"Parsed {len(entries)} entries from session file")
        stored = 0
        for entry in entries:
            mem_id, status = store_one(tbl, entry["text"], entry["category"],
                                       entry["importance"])
            if status == "ok":
                stored += 1
                print(f"  [+] [{entry['category']}] {entry['text'][:80]}...")
            else:
                print(f"  [-] {status}: {entry['text'][:60]}...")
        print(f"\nStored {stored}/{len(entries)} entries")

    elif args.file:
        with open(args.file) as f:
            text = f.read()
        mem_id, status = store_one(tbl, text, args.category, args.importance)
        if status == "ok":
            print(f"[+] Stored (id={mem_id})")
        else:
            print(f"[-] {status}")

    elif args.text:
        mem_id, status = store_one(tbl, args.text, args.category, args.importance)
        if status == "ok":
            print(f"[+] Stored (id={mem_id})")
        else:
            print(f"[-] {status}")

    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
