"""Cleanup cycle: prune old session artifacts that are no longer useful.

The memory system has three layers of persistence:

  1. Raw stop-hook logs (`*.jsonl`)
       Short-lived scratch records written by the Stop hook.
       The dream cycle consumes them overnight, after which they only have
       debug value.
  2. Session summaries (`session_*.md`)
       Legacy mid-term reconnect-context notes (from the retired
       `/save-session` slash command, or any user-written ones).
       Older content has already been consolidated into the vector store.
  3. LanceDB vector memory
       The long-term store. Never pruned by this module — use the store's own
       importance / time-decay scoring for that.

This module deletes files from layers (1) and (2) based on mtime, so they
don't accumulate forever. Designed to run daily via cron, after the dream
cycle, so raw logs are always consumed before they're pruned.

Usage (CLI):
    cmlp cleanup                          # use defaults, delete for real
    cmlp cleanup --dry-run                # list what would be deleted
    cmlp cleanup --raw-days 2 --session-days 7

Environment:
    CMLP_STOP_LOG_DIR       Directory holding raw-log *.jsonl files
                            (default: ~/.local/share/cmlp/stop-logs)
    CMLP_SESSIONS_DIR       Directory holding session_*.md summaries
                            (default: ~/.claude/projects — recursed for any
                            `memory/sessions/` subdir underneath)
    CMLP_RAW_LOG_RETENTION_DAYS   Default raw-log retention (default: 3)
    CMLP_SESSION_RETENTION_DAYS   Default session retention (default: 14)
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from cmlp import (
    RAW_LOG_RETENTION_DAYS,
    SESSION_RETENTION_DAYS,
    SESSIONS_DIR,
    STOP_LOG_DIR,
)


@dataclass
class CleanupResult:
    raw_log_deleted: list[Path] = field(default_factory=list)
    raw_log_kept: int = 0
    session_deleted: list[Path] = field(default_factory=list)
    session_kept: int = 0
    bytes_freed: int = 0

    def summary(self) -> str:
        return (
            f"raw-logs: deleted {len(self.raw_log_deleted)}, kept {self.raw_log_kept}\n"
            f"sessions: deleted {len(self.session_deleted)}, kept {self.session_kept}\n"
            f"bytes freed: {self.bytes_freed}"
        )


def _iter_raw_logs(stop_log_dir: Path) -> list[Path]:
    """Raw logs live directly under stop_log_dir as *.jsonl files."""
    if not stop_log_dir.exists():
        return []
    return sorted(p for p in stop_log_dir.glob("*.jsonl") if p.is_file())


def _iter_session_files(sessions_root: Path) -> list[Path]:
    """Session summaries are named `session_*.md`.

    The root may itself be a `memory/sessions/` directory, or a parent that
    contains one or more `memory/sessions/` subdirs (Claude Code's layout,
    which has one per encoded-cwd project). Match both.
    """
    if not sessions_root.exists():
        return []

    results: list[Path] = []
    # Direct match (root is already a sessions dir)
    results.extend(sessions_root.glob("session_*.md"))
    # Recursive match for projects layout
    results.extend(sessions_root.glob("**/memory/sessions/session_*.md"))
    # Dedup (the direct match and recursive match may overlap)
    seen: set[Path] = set()
    unique: list[Path] = []
    for p in results:
        if p.is_file() and p not in seen:
            seen.add(p)
            unique.append(p)
    return sorted(unique)


def _prune(
    files: list[Path],
    cutoff_ts: float,
    dry_run: bool,
) -> tuple[list[Path], int, int]:
    """Delete files whose mtime is older than cutoff_ts.

    Returns (deleted_paths, kept_count, bytes_freed).
    """
    deleted: list[Path] = []
    kept = 0
    freed = 0
    for p in files:
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff_ts:
            freed += st.st_size
            if not dry_run:
                try:
                    p.unlink()
                except OSError as e:
                    print(f"[!] failed to delete {p}: {e}", file=sys.stderr)
                    continue
            deleted.append(p)
        else:
            kept += 1
    return deleted, kept, freed


def run_cleanup(
    raw_days: int = RAW_LOG_RETENTION_DAYS,
    session_days: int = SESSION_RETENTION_DAYS,
    stop_log_dir: Path | None = None,
    sessions_dir: Path | None = None,
    dry_run: bool = False,
) -> CleanupResult:
    """Execute the cleanup pass. Returns a CleanupResult."""
    now = time.time()
    raw_cutoff = now - raw_days * 86400
    session_cutoff = now - session_days * 86400

    stop_log_dir = Path(stop_log_dir or STOP_LOG_DIR)
    sessions_dir = Path(sessions_dir or SESSIONS_DIR)

    result = CleanupResult()

    raw_files = _iter_raw_logs(stop_log_dir)
    deleted, kept, freed = _prune(raw_files, raw_cutoff, dry_run)
    result.raw_log_deleted = deleted
    result.raw_log_kept = kept
    result.bytes_freed += freed

    session_files = _iter_session_files(sessions_dir)
    deleted, kept, freed = _prune(session_files, session_cutoff, dry_run)
    result.session_deleted = deleted
    result.session_kept = kept
    result.bytes_freed += freed

    return result


def main() -> None:
    p = argparse.ArgumentParser(
        prog="cmlp cleanup",
        description="Prune old raw-log and session-summary files.",
    )
    p.add_argument(
        "--raw-days",
        type=int,
        default=RAW_LOG_RETENTION_DAYS,
        help=f"Raw-log retention in days (default: {RAW_LOG_RETENTION_DAYS}). "
             "Older files are deleted.",
    )
    p.add_argument(
        "--session-days",
        type=int,
        default=SESSION_RETENTION_DAYS,
        help=f"Session-summary retention in days (default: {SESSION_RETENTION_DAYS}). "
             "Older files are deleted.",
    )
    p.add_argument(
        "--stop-log-dir",
        default=None,
        help=f"Override raw-log directory (default: {STOP_LOG_DIR}).",
    )
    p.add_argument(
        "--sessions-dir",
        default=None,
        help=f"Override sessions directory (default: {SESSIONS_DIR}).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="List files that would be deleted without touching them.",
    )
    p.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Print the full path of each deleted file.",
    )
    args = p.parse_args()

    if args.raw_days < 0 or args.session_days < 0:
        print("[!] retention days must be >= 0", file=sys.stderr)
        sys.exit(2)

    result = run_cleanup(
        raw_days=args.raw_days,
        session_days=args.session_days,
        stop_log_dir=Path(args.stop_log_dir) if args.stop_log_dir else None,
        sessions_dir=Path(args.sessions_dir) if args.sessions_dir else None,
        dry_run=args.dry_run,
    )

    prefix = "[dry-run] would delete" if args.dry_run else "[deleted]"
    if args.verbose or args.dry_run:
        for path in result.raw_log_deleted:
            print(f"{prefix} raw-log  {path}")
        for path in result.session_deleted:
            print(f"{prefix} session  {path}")

    print(result.summary())
    if args.dry_run:
        print("(dry-run — no files were actually deleted)")


if __name__ == "__main__":
    main()
