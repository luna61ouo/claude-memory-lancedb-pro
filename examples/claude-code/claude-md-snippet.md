# CLAUDE.md auto-recall snippet

Append this section to your `~/.claude/CLAUDE.md` (global) or project-specific
`CLAUDE.md`. The exact wording matters less than the **directive tone** —
Claude needs to be told this is a hard requirement, not a suggestion.

---

## Auto-recall (vector memory)

When my message matches any of these conditions, you **must** run a vector
memory search before answering:

- Mentions "before", "last time", "earlier", "remember when", "we talked about",
  "之前", "上次", "以前", "記得嗎"
- Asks "when did we...", "who said...", "where did we discuss..."
- Refers to a historical event, decision, or fact whose details you're not sure of
- File-based memory (this CLAUDE.md, project memory directory) doesn't have the answer

Search command:

```bash
source ~/.config/cmlp/config.env
cmlp recall "<keywords from my message>" --limit 5
```

Search order:
1. File-based memory (this CLAUDE.md → project memory dir)
2. If insufficient → vector search via `cmlp recall`
3. If still insufficient → tell me you couldn't find it. **Do not fabricate
   historical context that isn't there.**

When you do recall something, briefly mention which source it came from
("from vector memory: ..." vs "from project memory file: ...") so I can
trust-but-verify.
