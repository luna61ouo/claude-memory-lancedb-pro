"""Extract conversation text from a Claude Code transcript JSONL file.

Reads user/assistant messages from a Claude Code session transcript and
returns a compact plain-text version suitable for LLM summarization.
Tool calls are reduced to a placeholder, tool results are dropped, and
the output is truncated from the head to fit within `--max-chars`.

Usage (CLI):
    python -m cmlp.extract <file.jsonl> [--max-chars 80000]

Usage (module):
    from cmlp.extract import extract_transcript
    text = extract_transcript("/path/to/session.jsonl", max_chars=80000)
"""

import argparse
import json
import re
import sys

# Strip system-injected tags so they don't appear in the summary input
TAG_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL)
COMMAND_TAG_RE = re.compile(
    r"<command-name>.*?</command-name>"
    r"|<command-message>.*?</command-message>"
    r"|<command-args>.*?</command-args>"
    r"|<local-command-stdout>.*?</local-command-stdout>"
    r"|<local-command-caveat>.*?</local-command-caveat>",
    re.DOTALL,
)


def clean_text(text: str) -> str:
    """Remove system-reminder and command tags from message text."""
    text = TAG_RE.sub("", text)
    text = COMMAND_TAG_RE.sub("", text)
    return text.strip()


def extract_text(content) -> str:
    """Extract plain text from a message `content` field.

    Claude transcript content blocks may be a string or a list of dicts
    with type "text", "tool_use", or "tool_result".
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "tool_use":
                    parts.append(f"[tool: {block.get('name', '?')}]")
                # tool_result skipped (often very long, low signal for summary)
            elif isinstance(block, str):
                parts.append(block)
        return " ".join(parts)
    return ""


def extract_transcript(filepath: str, max_chars: int = 80000) -> str:
    """Read a Claude Code transcript JSONL and return compact text.

    The output is `\\n\\n`-joined `[role] message` lines, truncated from the
    head if it exceeds `max_chars`, so the most recent conversation is kept.
    """
    messages = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            msg = entry.get("message", {})
            role = msg.get("role", "")
            if role not in ("user", "assistant"):
                continue

            content = extract_text(msg.get("content", ""))
            if not content.strip():
                continue

            if len(content) > 2000:
                content = content[:2000] + "..."

            content = clean_text(content)
            if not content:
                continue

            messages.append(f"[{role}] {content}")

    output = "\n\n".join(messages)

    if len(output) > max_chars:
        output = "...(earlier conversation truncated)...\n\n" + output[-max_chars:]

    return output


def main():
    parser = argparse.ArgumentParser(
        description="Extract conversation text from a Claude Code transcript JSONL"
    )
    parser.add_argument("file", help="Transcript JSONL file")
    parser.add_argument("--max-chars", type=int, default=80000,
                        help="Maximum output characters (default: 80000)")
    args = parser.parse_args()

    try:
        print(extract_transcript(args.file, args.max_chars))
    except FileNotFoundError:
        print(f"Error: file not found: {args.file}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
