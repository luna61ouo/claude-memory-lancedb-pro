"""Dream cycle: summarize a day's Claude Code transcripts and store the key
decisions/facts in the LanceDB memory store.

This is the unattended "consolidation" step. Run it daily via cron:

    0 4 * * * python -m cmlp.dream

Pipeline:
  1. Find Claude Code transcript JSONL files modified on the target date
     (defaults to yesterday)
  2. Extract conversation text via cmlp.extract
  3. Send to an LLM summarizer (default: Anthropic `claude` CLI) with a
     system prompt that asks for {"decisions": [...], "facts": [...]}
  4. Parse JSON, store each decision/fact via cmlp.store (cosine dedup)
  5. Append a dream log entry
  6. Optionally send a Discord webhook notification

Usage (CLI):
    python -m cmlp.dream                       # process yesterday
    python -m cmlp.dream --date 2026-04-10     # process a specific date
    python -m cmlp.dream --transcript file.jsonl  # process one specific file

Environment:
    CMLP_TRANSCRIPT_DIR    Where to look for *.jsonl (default: ~/.claude/projects)
    CMLP_SUMMARIZER_CMD    Summarizer command (default: claude)
    CMLP_SUMMARIZER_MODEL  Model name passed to summarizer (default: opus)
    CMLP_DISCORD_WEBHOOK   Discord webhook URL (optional)
    CMLP_DREAM_LOG         Path to dream log file (default: ~/.local/share/cmlp/dream-log.md)
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from cmlp import (
    TRANSCRIPT_DIR,
    SUMMARIZER_CMD,
    SUMMARIZER_MODEL,
    DISCORD_WEBHOOK_URL,
)
from cmlp.extract import extract_transcript
from cmlp.store import open_table, store_one


DEFAULT_SYSTEM_PROMPT = """You are a memory-cleanup assistant. Extract long-term-valuable \
key decisions and important findings from the conversation, and output as JSON.

Rules:
- Only extract information with long-term value (architectural decisions, debugging \
findings, configuration changes, persistent preferences, etc.)
- Skip casual chat, repeated confirmations, and intermediate debug attempts
- Keep each item concise (one sentence)
- Prefix each item with the date in [YYYY-MM-DD] format

Output format:
{
  "decisions": ["[YYYY-MM-DD] Decision content", ...],
  "facts": ["[YYYY-MM-DD] Finding content", ...]
}

If the conversation has nothing worth recording, output {"decisions": [], "facts": []}"""


DREAM_LOG = os.environ.get(
    "CMLP_DREAM_LOG",
    str(Path.home() / ".local/share/cmlp/dream-log.md")
)


# ── Find transcripts ─────────────────────────────────────────────────────────
def find_transcripts(target_date: datetime.date, transcript_dir: str = TRANSCRIPT_DIR,
                     min_size: int = 1024) -> list[Path]:
    """Find *.jsonl files in transcript_dir whose mtime falls on target_date."""
    base = Path(transcript_dir)
    if not base.exists():
        return []

    found = []
    for jsonl in base.rglob("*.jsonl"):
        try:
            stat = jsonl.stat()
            mtime = datetime.date.fromtimestamp(stat.st_mtime)
            if mtime == target_date and stat.st_size > min_size:
                found.append(jsonl)
        except OSError:
            continue
    return found


# ── Summarize via external LLM CLI ───────────────────────────────────────────
def summarize(transcript_text: str, target_date_str: str) -> dict:
    """Send transcript to the configured summarizer and parse JSON response.

    Default invocation targets Anthropic's `claude` CLI. To use a different
    summarizer, set CMLP_SUMMARIZER_CMD to your wrapper command.

    Returns a dict with "decisions" and "facts" keys (possibly empty lists),
    or raises RuntimeError on failure.
    """
    user_prompt = (
        f"Below is a Claude Code conversation from {target_date_str}. "
        f"Extract key decisions and important findings:\n\n{transcript_text}"
    )

    cmd = [
        SUMMARIZER_CMD,
        "-p",
        "--model", SUMMARIZER_MODEL,
        "--output-format", "json",
        "--no-session-persistence",
        "--tools", "",
        "--system-prompt", DEFAULT_SYSTEM_PROMPT,
    ]

    # The conversation goes in on stdin, not as an argument: arguments are
    # visible to other users via ps / /proc, and Linux caps a single argument
    # at 128 KiB (about 43k CJK characters), which raised E2BIG and stopped
    # the whole dream run.
    try:
        proc = subprocess.run(cmd, input=user_prompt, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"Summarizer invocation failed: {e}")

    if proc.returncode != 0:
        raise RuntimeError(f"Summarizer returned exit {proc.returncode}: {proc.stderr[:200]}")

    raw = proc.stdout
    try:
        # Outer wrapper from --output-format json
        wrapper = json.loads(raw)
        content = wrapper.get("result", raw) if isinstance(wrapper, dict) else raw
        # Strip optional markdown code fence
        if isinstance(content, str):
            content = re.sub(r'^\s*```(?:json)?\s*\n?', '', content)
            content = re.sub(r'\n?\s*```\s*$', '', content)
        data = json.loads(content) if isinstance(content, str) else content
    except (json.JSONDecodeError, TypeError) as e:
        raise RuntimeError(f"Failed to parse summarizer output as JSON: {e}")

    return {
        "decisions": data.get("decisions", []),
        "facts": data.get("facts", []),
    }


# ── Store summarized items ───────────────────────────────────────────────────
def store_summary(tbl, summary: dict) -> tuple[int, int]:
    """Store decisions and facts. Returns (new_count, dup_count)."""
    new_count = 0
    dup_count = 0
    for category, items in [("decision", summary["decisions"]),
                            ("fact", summary["facts"])]:
        for text in items:
            if not text or not text.strip():
                continue
            _id, status = store_one(tbl, text, category=category, source="dream")
            if "duplicate" in status.lower():
                dup_count += 1
            elif status == "ok":
                new_count += 1
    return new_count, dup_count


# ── Dream log ────────────────────────────────────────────────────────────────
def append_dream_log(target_date_str: str, n_transcripts: int,
                     new_count: int, dup_count: int) -> None:
    log_path = Path(DREAM_LOG)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a") as f:
        f.write(f"\n## Dream — {target_date_str}\n")
        f.write(f"- Time: {datetime.datetime.now().isoformat(timespec='seconds')}\n")
        f.write(f"- Scanned: {n_transcripts} transcript(s)\n")
        f.write(f"- New memories: {new_count}\n")
        f.write(f"- Duplicates skipped: {dup_count}\n")


# ── Discord webhook (optional) ───────────────────────────────────────────────
def notify_discord(message: str) -> None:
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        from cmlp.notify import send_discord
        send_discord(message)
    except Exception:
        pass  # non-critical


# ── Main entry ───────────────────────────────────────────────────────────────
def run_dream(target_date: datetime.date, single_file: Path | None = None) -> dict:
    """Run a dream cycle for `target_date`. Returns a summary dict."""
    target_date_str = target_date.isoformat()

    if single_file:
        transcripts = [single_file]
    else:
        transcripts = find_transcripts(target_date)

    if not transcripts:
        return {
            "date": target_date_str,
            "transcripts": 0,
            "new": 0,
            "duplicates": 0,
            "message": "no transcripts found",
        }

    tbl = open_table()
    total_new = 0
    total_dup = 0

    for jsonl in transcripts:
        try:
            text = extract_transcript(str(jsonl), max_chars=80000)
        except Exception as e:
            print(f"  [skip] {jsonl.name}: extract failed: {e}", file=sys.stderr)
            continue

        if len(text) < 100:
            continue

        try:
            summary = summarize(text, target_date_str)
        except RuntimeError as e:
            print(f"  [skip] {jsonl.name}: summarize failed: {e}", file=sys.stderr)
            continue

        new_count, dup_count = store_summary(tbl, summary)
        total_new += new_count
        total_dup += dup_count
        print(f"  [ok] {jsonl.name}: +{new_count} new / {dup_count} dup")

    append_dream_log(target_date_str, len(transcripts), total_new, total_dup)

    notify_discord(
        f"Dream cycle complete ({target_date_str}) — "
        f"scanned {len(transcripts)} / new {total_new} / dup {total_dup}"
    )

    return {
        "date": target_date_str,
        "transcripts": len(transcripts),
        "new": total_new,
        "duplicates": total_dup,
    }


def main():
    parser = argparse.ArgumentParser(description="Run a dream cycle")
    parser.add_argument("--date", default=None,
                        help="Target date YYYY-MM-DD (default: yesterday)")
    parser.add_argument("--transcript", default=None,
                        help="Process a single specific transcript file")
    args = parser.parse_args()

    if args.date:
        try:
            target = datetime.date.fromisoformat(args.date)
        except ValueError:
            print(f"Error: invalid date format '{args.date}', expected YYYY-MM-DD",
                  file=sys.stderr)
            sys.exit(1)
    else:
        target = datetime.date.today() - datetime.timedelta(days=1)

    single = Path(args.transcript) if args.transcript else None
    if single and not single.exists():
        print(f"Error: transcript file not found: {single}", file=sys.stderr)
        sys.exit(1)

    print(f"=== Dream cycle for {target.isoformat()} ===")
    result = run_dream(target, single_file=single)
    print(f"\nDone. {result}")


if __name__ == "__main__":
    main()
