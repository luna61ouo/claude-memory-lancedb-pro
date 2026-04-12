"""Single CLI entry point for cmlp.

Subcommands:
    cmlp init                   Initialize the LanceDB store (creates table)
    cmlp store --text "..."     Store a memory (see `cmlp store -h`)
    cmlp recall "query"         Search the memory store (alias: search)
    cmlp dream [--date ...]     Run a dream cycle
    cmlp cleanup [--dry-run]    Prune old raw logs / session summaries
    cmlp extract <file.jsonl>   Extract conversation text from a Claude transcript
    cmlp stats                  Show store statistics
"""

import sys

USAGE = """\
cmlp — claude-memory-lancedb-pro CLI

Usage:
    cmlp init                          Initialize the LanceDB store
    cmlp store --text "..." [opts]     Store a memory
    cmlp recall "query" [--limit N]    Search the memory store
    cmlp search "query" [--limit N]    (alias for recall)
    cmlp dream [--date YYYY-MM-DD]     Run a dream cycle
    cmlp cleanup [--dry-run] [opts]    Prune old raw logs & session summaries
    cmlp extract <file.jsonl>          Extract conversation text
    cmlp stats                         Show store statistics
    cmlp -h | --help                   Show this help

Set OPENAI_API_KEY for embedding access.
See README for full configuration via CMLP_* environment variables.
"""


def init_db():
    """Initialize the LanceDB store by opening (creating) the table."""
    from cmlp import DB_PATH, TABLE_NAME
    from cmlp.store import open_table
    tbl = open_table()
    n = tbl.count_rows()
    print(f"[+] Store ready at {DB_PATH}")
    print(f"    Table: {TABLE_NAME}")
    print(f"    Existing rows: {n}")


def main():
    if len(sys.argv) < 2:
        print(USAGE)
        sys.exit(1)

    cmd = sys.argv[1]
    # Consume the subcommand so the underlying module's argparse sees a clean argv
    sys.argv = [f"cmlp {cmd}"] + sys.argv[2:]

    if cmd == "store":
        from cmlp.store import main as store_main
        store_main()
    elif cmd in ("recall", "search"):
        from cmlp.search import main as search_main
        search_main()
    elif cmd == "stats":
        sys.argv = [sys.argv[0], "--stats"]
        from cmlp.search import main as search_main
        search_main()
    elif cmd == "dream":
        from cmlp.dream import main as dream_main
        dream_main()
    elif cmd == "cleanup":
        from cmlp.cleanup import main as cleanup_main
        cleanup_main()
    elif cmd == "extract":
        from cmlp.extract import main as extract_main
        extract_main()
    elif cmd == "init":
        init_db()
    elif cmd in ("-h", "--help", "help"):
        print(USAGE)
    else:
        print(f"Unknown command: {cmd}\n", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
