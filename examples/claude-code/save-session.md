# /save-session

Save this file to `~/.claude/commands/save-session.md` to enable the
`/save-session` slash command in Claude Code.

---

Summarize the current conversation into structured session notes and persist
them to the long-term memory store.

## Steps

1. Review the entire conversation and extract:
   - **Topic**: one-sentence summary of what was discussed
   - **Key decisions**: what was decided and why
   - **Change log**: which files were touched, what was created
   - **Unfinished**: outstanding items, next-session pickups
   - **Findings**: discoveries from debugging, surprising facts

2. Write the summary to a markdown file at:
   `~/.claude/projects/<encoded-cwd>/memory/sessions/session_{{YYYY-MM-DD}}_{{short-topic}}.md`

   Use this format:

   ```markdown
   ---
   date: {{today}}
   topic: {{topic}}
   status: completed | in-progress
   ---

   ## Topic
   (one sentence)

   ## Key decisions
   - ...

   ## Change log
   - ...

   ## Unfinished
   - ...

   ## Findings
   - ...
   ```

3. After writing the file, store each "Key decisions" and "Findings" bullet
   into the vector memory store as an individual entry:

   ```bash
   source ~/.config/cmlp/config.env

   # For each decision bullet:
   cmlp store --text "[{{date}}] ({{topic}}) {{bullet}}" --category decision

   # For each finding bullet:
   cmlp store --text "[{{date}}] ({{topic}}) {{bullet}}" --category fact
   ```

   - Only store "Key decisions" (`--category decision`) and "Findings"
     (`--category fact`). Topic / change log / unfinished are too noisy and
     low-value for vector recall.
   - Store each bullet as a **separate entry**, not a merged blob. Vector
     search works better on focused chunks.
   - If a `cmlp store` call returns "duplicate", that means the same memory
     already exists — skip silently. The cosine dedup is working as intended.
   - Run these `cmlp store` commands silently — don't dump the output into
     the assistant response.

4. Tell me the file path and how many vector entries were stored.
