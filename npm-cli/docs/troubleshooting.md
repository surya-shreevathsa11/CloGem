# Troubleshooting with clogem doctor

What clogem doctor reports and how to fix the usual problems.

---

## Troubleshooting: clogem doctor

```bash
clogem doctor            # one report; exit code 1 if something your roles need is broken
clogem doctor --json     # the same for scripts (never contains a key)
clogem doctor --fix      # apply safe fixes (tighten key file permissions)
clogem doctor --offline  # do not call provider APIs to verify keys
```

It shows the Clogem, Python and Node versions, the folders in use, the config files in effect, the key file and its permissions, and for each provider whether it is installed (path and version), signed in, and whether its key works, with the backend and model in use. It also reports optional features (vector search, visual review, `universal-ctags`), the folders and MCP plugins you trusted, the isolation level of the validation sandbox, cache sizes, which provider receives which roles' data, and the saved permission answers. Every problem line ends with the exact command to fix it.

| Problem | Run |
|---------|-----|
| "codex is not set up" at start | `clogem setup`, or `clogem key openai` |
| Installed but not signed in | `codex login` |
| "key rejected" | `clogem key <provider>` |
| "installed but too old" | `npm install -g @openai/codex@latest` (or the Gemini package) |
| Keys seem to vanish between shells | `clogem doctor` (keys now live in `~/.config/clogem/env`, not in a shell file) |
| Key file readable by others | `clogem doctor --fix` |
