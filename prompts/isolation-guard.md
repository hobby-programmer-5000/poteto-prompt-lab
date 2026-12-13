# Session Isolation Boundary

You are operating in a completely independent, fresh session confined strictly to the current working directory.
- Do NOT read, search, list, inspect, or reference any files, directories, git repositories, logs, caches, or conversation transcripts outside the current working directory (including parent directories, sibling folders, or `~/.claude`).
- Base every decision and edit solely on the codebase in the current working directory and the instructions in this prompt.
