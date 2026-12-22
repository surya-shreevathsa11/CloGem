# Clogem Commands Reference

All commands available in a `clogem` session, sorted alphabetically.

---

## CLI entry points

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `clogem` | Start the interactive REPL | `npm install -g @shywolf/clogem` or `pip install -e .` |
| `clogem setup` | Install provider CLIs, save keys privately, then check that each provider works | Built-in subcommand. Quick (default), full or skip. `--yes` is unattended (keys from the environment or `--key-file`); `--shell-rc` also exports keys from your shell file. Exits non-zero while a needed provider is not working |
| `clogem doctor` | Report what works and the exact fix for each problem | `--json`, `--fix`, `--offline`. Exit code 1 when a provider your roles need is broken |
| `clogem cache status` | List what Clogem stores (indexes, logs, history, memory, downloaded model) with sizes and paths | Built-in subcommand. Works without any provider installed |
| `clogem cache clear <stores>` | Clear named stores: `vector`, `symbols`, `logs`, `history`, `memory`, `model`, or `all` (indexes and logs only) | `--yes` skips the confirmation (required without a terminal); `--all-repos` covers every repo's indexes. `history`, `memory` and `model` must be named and cannot be recovered |
| `clogem key` | Add or replace one API key later (typed hidden) | `clogem key gemini`, or `clogem key` to see which keys are saved (last four characters only). Also `claude`, `grok`, `openai`. A key can be piped in |
| `clogem update` | Check the newest version and update (`Already on x.y.z.` when current), then rebuild the app with progress | Uses the update command for how Clogem was installed (npm, pnpm, yarn, bun, volta). On a non-writable npm folder it offers an install into `~/.local`. Nothing changes if it fails. Does not apply to a git-clone install |
| `clogem --version` / `clogem version` | Print the version, Python version, install path and state folder | Works before the app is installed |
| `clogem install vector\|visual` | Add (or `--remove`) vector search or visual review in the private environment | Asks first, shows the download size, `--yes` skips the question. Never touches the system Python |
| `clogem uninstall` | Remove the app; `--purge` also removes memory, history, settings and keys | Lists exactly what will be deleted and asks; `--yes` skips the question. Never deletes outside Clogem's folders |
| `clogem update --check` | Report current and newest version only | Exit 0 current, 1 update available, 2 could not check |
| `clogem --god-mode` | Start with all permissions pre-granted (no approval prompts) | Pass the flag, or set `CLOGEM_GOD_MODE=1`, or `god_mode = true` in `.clogem.toml` |
| `clogem --role-provider ROLE=PROVIDER` | Map a role to a provider at startup (repeatable) | e.g. `--role-provider coder=claude reviewer=gemini` |
| `clogem --validation-docker` | Prefer Docker sandbox for test/lint/typecheck | Pass the flag, or set `CLOGEM_VALIDATION_DOCKER=1` |
| `clogem --verbose` | Enable INFO-level logging to stderr | Pass the flag, or set `CLOGEM_DEBUG=1` |
| `clogem --workspace PATH` | Use PATH as the project folder instead of the current directory | Pass the flag, or set `CLOGEM_WORKSPACE`. An invalid path exits with code 2 |
| `clogem-god-mode` | Alias entry point for `clogem --god-mode` | Install the package (`pip install -e .`) |
| `clogem run <task>` | Run a single non-interactive task and exit | Built-in subcommand |
| `clogem run --issue N <task>` | Link the run to GitHub issue N | Built-in subcommand flag |
| `clogem run --json-trace <task>` | Print the trace file path after the run | Built-in subcommand flag |
| `clogem run --task-file <path>` | Read task text from a file instead of inline | Built-in subcommand flag |
| `clogem resume` | Open the session picker before entering the REPL — equivalent to typing `/resume` on the first turn | Built-in subcommand |
| `clogem run --yes <task>` | Skip all confirmation prompts in non-interactive mode | Built-in subcommand flag |

---

## Session directives (turn mode)

Prefix your message with one of these. They do not change model settings for future turns. Only `/build` runs the implementation pipeline.

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/agent <task>` | Multi-step coding advice within your stated scope; does not edit the repo | Always available |
| `/ask <question>` | Answer directly — no build pipeline | Always available |
| `/build <task>` | Run the full build pipeline and write project files | Always available |
| `/debug <task>` | Debugging and root-cause conversation; does not edit the repo | Always available |
| `/plan <task>` | Planning and milestones emphasis; records the plan and a copy in `.clogem/plan.md` | Always available; `run_role` must be wired (it is in the REPL) |
| `/research <query>` | Each available model researches independently; the orchestrator verifies conflicts and compiles one answer. `@` files stay source-only | Always available |
| `/resume` | Show a numbered list of recent sessions; pick one to load its context (tasks done, files written, memory snapshot) into the current session | Always available |

---

## Model commands

Change which LLM is used for each provider mid-session. Changes apply from the next turn onward. Startup defaults come from `--codex-model` / `--gemini-model` / `--claude-model` / `--grok-model` flags or their `CLOGEM_*_MODEL` env vars.

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/claude/model` | Show current Claude model and startup default | Claude SDK must be configured (`ANTHROPIC_API_KEY`) |
| `/claude/model <MODEL_ID>` | Set Claude model for this session | Same as above |
| `/claude/model reset` | Restore Claude model to startup default | Same as above |
| `/codex/model` | Show current Codex model and startup default | Always available |
| `/codex/model <MODEL_ID>` | Set Codex model for this session | Always available |
| `/codex/model reset` | Restore Codex model to startup default | Always available |
| `/gemini/model` | Show current Gemini model and startup default | Always available |
| `/gemini/model <MODEL_ID>` | Set Gemini model for this session | Always available |
| `/gemini/model reset` | Restore Gemini model to startup default | Always available |
| `/grok/model` | Show current Grok model and startup default | Grok CLI on PATH, or `XAI_API_KEY` for the API |
| `/grok/model <MODEL_ID>` | Set Grok model for this session | Same as above |
| `/grok/model reset` | Restore Grok model to startup default | Same as above |

---

## Config and roles commands

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/config` | Show all effective runtime settings, their values, and which config sources (env, TOML file, CLI) set them | Always available |
| `/roles` | Show the current role-to-provider mapping for this session | Always available |
| `/roles/<role>/<provider>` | Remap a role to a different provider inline | Always available. Roles: `orchestrator` `planner` `coder` `reviewer` `summariser`. Providers: `codex` `gemini` `claude` `grok`. Example: `/roles/coder/grok` |

---

## Git workflow commands

Require `gh` on `PATH` for PR commands. Require `run_role` to be wired (true in the REPL, not in unit tests).

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/branch <name>` | Create and checkout a new feature branch (refuses if already on `main`/`master`) | Requires local git repo and run permissions |
| `/commit` | Draft a conventional commit message via the summariser role, confirm, then commit staged changes | Requires run permissions (`CLOGEM_ALLOW_LOCAL_COMMANDS=yes` or god mode) |
| `/diff` | Show a unified diff of all files written in the current session | Always available |
| `/pr` | Draft PR title and body via the summariser role, then run `gh pr create` | Requires `gh` on PATH and run permissions |

---

## Plan commands

Plans are recorded by Clogem in its state folder (keyed by repository) when you run `/plan`, with a readable copy in `.clogem/plan.md`. Only a recorded plan is included in build prompts, until it expires 48 hours after approval (`CLOGEM_PLAN_TTL_HOURS`). A `plan.md` that came with a clone or checkout is ignored, and so is an edited copy.

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/plan <task>` | Generate and approve a plan via the planner role | Always available |
| `/plan clear` | Delete the recorded plan and its copy | Always available |
| `/plan show` | Display the current plan if it hasn't expired | Always available |

---

## Local execution commands

Require user approval or `CLOGEM_ALLOW_LOCAL_COMMANDS=yes` (or god mode). Commands are validated against an allowlist (`safety/command_policy.py`) and shell operators (`&&`, `|`, `;`, etc.) are rejected.

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/lint` | Run the detected lint command for the repo (ruff, eslint, etc.) | `CLOGEM_ALLOW_LOCAL_COMMANDS=yes` or god mode |
| `/run <command>` | Run an arbitrary local shell command (allowlist and shell-operator restrictions apply). Refused in a restricted folder | `CLOGEM_ALLOW_LOCAL_COMMANDS=yes` or god mode |
| `/test` | Run the detected test command for the repo (pytest, npm test, etc.) | `CLOGEM_ALLOW_LOCAL_COMMANDS=yes` or god mode |

---

## Repo commands

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/repo/info` | Show git root, current branch, last commit hash and message, working tree status | Always available |

---

## GitHub commands

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/github/clone <url\|owner/repo> [dest]` | Clone a GitHub repo into the current directory | Requires `git` on PATH and run permissions |
| `/github/info <url\|owner/repo>` | Show public metadata for a GitHub repository (stars, description, language, topics) | Always available (uses GitHub API; no auth required for public repos) |

---

## MCP plugin commands

Require at least one MCP plugin to be configured via `CLOGEM_MCP_PLUGINS_JSON` (a JSON array of plugin definitions).

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/mcp/call <plugin> <tool> [json-args]` | Invoke a specific tool on a named MCP plugin | `CLOGEM_MCP_PLUGINS_JSON` must be set with plugin config |
| `/mcp/plugins` | List configured MCP plugins with their command, trust state and a warning for unpinned `npx` packages | `CLOGEM_MCP_PLUGINS_JSON` must be set |
| `/mcp/trust <plugin>` | Show what the plugin runs and trust it after confirming in a terminal; changing the command revokes trust | Required before a plugin is started |
| `/mcp/tools <plugin>` | List available tools on a named MCP plugin | `CLOGEM_MCP_PLUGINS_JSON` must be set |

---

## RAG / vector search commands

Require the `vector` feature (`clogem install vector`) and `CLOGEM_VECTOR_RAG=1`.

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/rag/search <query>` | Semantic search across the full local repo vector index | `clogem install vector` and `CLOGEM_VECTOR_RAG=1` |
| `/rag/status` | Show the vector index path, manifest stats, dependency availability, and why vector search is unavailable (for example, the model is not downloaded) | Always available (shows unavailable if deps missing) |

---

## PDF commands

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/pdf <text> [output.pdf]` | Generate a PDF from inline text | `reportlab` installed (included in default deps) |
| `/pdf @path/to/file.txt [output.pdf]` | Generate a PDF from a file's contents | Same as above |

---

## Utility commands

| Command | What it does | How to enable |
|---------|-------------|---------------|
| `/exit` | Exit the clogem session | Always available |
| `/quit` | Exit the clogem session (alias for `/exit`) | Always available |

---

## Environment variable quick reference

| Variable | Default | What it controls |
|----------|---------|-----------------|
| `ANTHROPIC_API_KEY` | — | Required for Claude SDK calls |
| `CLOGEM_ALLOW_LOCAL_COMMANDS` | `""` (ask) | Pre-approve local command execution (`yes`/`no`) |
| `CLOGEM_AUTO_PERMISSIONS` | `""` (ask once, remember) | Pre-approve Codex workspace write (`--approve-for-me`) and Gemini `--yolo` (`yes`/`no`) |
| `CLOGEM_CONFIG_DIR` | `~/.config/clogem` | Where the key file and user `config.toml` live |
| `CLOGEM_DOCTOR_OFFLINE` | `0` | `1` skips the key-verification network calls in `doctor` and setup |
| `CLOGEM_CLAUDE_MODEL` | — | Claude model ID at startup |
| `CLOGEM_CODEX_BACKEND` | `auto` | `auto` / `sdk` / `cli` — how Codex calls are made |
| `CLOGEM_CODEX_MODEL` | — | Codex model ID at startup |
| `CLOGEM_DEBUG` | `0` | Enable verbose INFO logging |
| `CLOGEM_GEMINI_BACKEND` | `auto` | `auto` / `sdk` / `cli` — how Gemini calls are made |
| `CLOGEM_GEMINI_MODEL` | — | Gemini model ID at startup |
| `CLOGEM_GOD_MODE` | `0` | Auto-grant all permissions, no prompts (`1` to enable) |
| `CLOGEM_MCP_PLUGINS_JSON` | `""` | JSON config for MCP plugins |
| `CLOGEM_PLAN_TTL_HOURS` | `48` | How long an approved plan stays active before expiring |
| `CLOGEM_MEMORY_AUTO` | `0` | `1` saves model-suggested memory without asking |
| `CLOGEM_ROLE_PROVIDER_MAP` | `""` | Startup role mapping, e.g. `coder=claude,reviewer=gemini` |
| `CLOGEM_STREAM_OUTPUT` | `1` | Enable streaming token output to stdout (`0` to disable) |
| `CLOGEM_WORKSPACE` | — | Project folder to use instead of the current directory (same as `--workspace`) |
| `CLOGEM_WRITE_APPROVAL` | `session` | `session` asks once per session, `always` asks for every write, `off` never asks for ordinary files. Protected files are always asked. With `always` and no terminal, ordinary files are written only with `--yes` or god mode |
| `CLOGEM_VALIDATION_DOCKER` | `0` | Use Docker sandbox for test/lint/typecheck |
| `CLOGEM_VECTOR_RAG` | `0` | Enable semantic vector search in build context |
| `CLOGEM_VECTOR_ALLOW_DOWNLOAD` | `0` | Allow a one-time download of the embedding model (never downloaded automatically) |
| `CLOGEM_HOME` | OS default | Folder for the app, environment and state |
| `CLOGEM_JOURNAL_MAX_DAYS` / `CLOGEM_JOURNAL_MAX_BYTES` | `90` / `5242880` | Session history retention |
| `CLOGEM_LOG_KEEP_TURNS` | `20` | Per-turn traces kept in `.clogem/logs/turns/` |
| `CLOGEM_PDF_OUTPUT_DIR` | current directory | Where generated PDFs are written (default: the launch directory); the folder may be anywhere, not just inside the project |

---

## Project config file

Settings can also be placed in `.clogem.toml` (project) or `~/.config/clogem/config.toml` (user). Project file takes precedence over user file; both are overridden by environment variables.

```toml
# .clogem.toml
god_mode = false
stream_output = true
build_timeout_sec = 300
validation_docker = true
vector_rag = true
log_dir = ".clogem/logs"
profile_name = "thorough"   # "default" | "fast" | "thorough"
```

## Memory commands

| Command | What it does |
|---------|--------------|
| `/memory` (or `/memory show`) | List what Clogem remembers, numbered, for this project and the shared list from older versions |
| `/memory forget <n>` | Forget entry `n` of this project's list (`/memory forget global <n>` for the shared list) |
| `/memory clear` | Forget everything for this project after you confirm; the shared list is untouched |

Memory the model suggests is saved only after you answer yes in a terminal. Entries containing secrets are never saved.

## Permission commands

| Command | What it does |
|---------|--------------|
| `/permissions` | Show the remembered answers for Codex/Gemini auto-approval and for local commands |
| `/permissions yes\|no\|ask` | Change the Codex/Gemini answer (saved as `auto_permissions` in your user `config.toml`) |
| `/permissions local yes\|no\|ask` | Change the local-commands answer (`local_commands`) |

The first `/build` explains exactly what is granted (Gemini `--yolo` auto-approves every tool call including shell commands; Codex `workspace-write` with `--approve-for-me` edits files in the workspace without asking) and asks once. A remembered yes for Codex and Gemini is only used in folders you trusted. Without a terminal and without an answer, it is denied.
