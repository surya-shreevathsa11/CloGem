# Clogem Features

This document is a detailed feature map of what Clogem can do today.

## 1) Multi-model orchestration

Clogem is an orchestrator, not a single-model wrapper.

- Supports providers: `codex`, `gemini`, `claude`
- Supports roles: `orchestrator`, `planner`, `coder`, `reviewer`, `summariser`
- Default behavior emphasizes independent review:
  - Codex for orchestration/planning/coding
  - Gemini for review/summaries
- Role routing is configurable via:
  - CLI flags (`--role-provider role=provider`)
  - Env var (`CLOGEM_ROLE_PROVIDER_MAP`)
  - In-session command (`/roles/<role>/<provider>`)

## 2) Build vs chat turn routing

A normal message is a conversation. `/build` runs the planning/coding/review/improvement pipeline and writes project files.

Other session commands stay conversational or do their own job:

- `/plan`, `/debug`, `/agent`, `/ask`, `/research`

## 3) End-to-end code pipeline

For build turns, Clogem can run a loop like:

1. Draft implementation
2. Independent review
3. Improvement pass
4. Summary output

The goal is to reduce single-model blind spots and make improvements more traceable.

## 4) Provider backends (CLI + SDK)

Clogem supports both CLI and SDK paths depending on provider and configuration.

- Codex: CLI and OpenAI SDK
- Gemini: CLI and Google GenAI SDK
- Claude: Anthropic SDK (SDK-only)

Backend controls include:

- `CLOGEM_CODEX_BACKEND=auto|sdk|cli`
- `CLOGEM_GEMINI_BACKEND=auto|sdk|cli`
- `CLOGEM_CLAUDE_BACKEND=sdk`

In `auto`, Clogem prefers SDK when credentials are available.

## 5) Runtime model control

Models can be set at startup and changed during a live session.

- Startup: `--codex-model`, `--gemini-model`, `--claude-model`
- In-session:
  - `/codex/model`
  - `/gemini/model`
  - `/claude/model`

## 6) In-session command surface

Clogem includes operational commands for repo work and tooling:

- Role and model commands: `/roles`, `/roles/<role>/<provider>`, `/codex/model`, `/gemini/model`, `/claude/model`
- Repo/info: `/repo/info`
- Verification: `/test`, `/lint`
- Local execution (guarded): `/run <cmd>`
- Utility: `/pdf`
- GitHub helpers: `/github/info`, `/github/clone`
- MCP plugin controls: `/mcp/plugins`, `/mcp/tools`, `/mcp/call`
- Semantic retrieval: `/rag/search`

## 7) Claude integration UX

When mapping any role to `claude`, Clogem uses Anthropic SDK.

- If `ANTHROPIC_API_KEY` is missing and user chooses Claude via `/roles/<role>/claude`, Clogem prompts for the key in-session.
- Key can be set permanently through shell profile as well.

## 8) Context expansion with @ mentions

Users can mention files/folders in prompts:

- `@file.py`, `@folder/`, `@docs/spec.pdf`
- Mention handling includes size/page limits and safe path constraints
- Optional symbol mention support (ctags) for `@SymbolName`

This helps inject relevant context directly into build prompts.

## 9) Repo awareness and dependency context

Clogem can auto-build contextual snippets from repository source:

- Keyword-based retrieval from local code
- Python/JS dependency-aware expansion
- Optional symbol dependency context injection

Goal: reduce missing-context mistakes during code generation.

## 10) Vector RAG (smart default when deps installed)

Clogem can enable semantic retrieval over the full repo:

- Uses LanceDB + sentence-transformers (optional deps)
- On by default once `clogem install vector` has added the packages, unless `CLOGEM_VECTOR_RAG=0`
- Index lives in the Clogem state folder (per repo), is updated incrementally, and never includes `.clogem/` or secret-looking files
- Never downloads the embedding model automatically (`CLOGEM_VECTOR_ALLOW_DOWNLOAD=1` allows a one-time download)
- Background index warmup on startup when enabled, only inside a git project (not your home folder)
- Injects top semantic chunks into build context
- `/rag/search <query>` and `/rag/status`

## 11) Validation loop and safe execution

On `/build`, Clogem can execute repo checks and feed failures into correction passes.

- Test/lint/typecheck detection (best effort by stack)
- Iterative attempts controlled by `CLOGEM_VALIDATION_MAX_ATTEMPTS`
- Validation in temporary sandbox copy
- Optional Docker-preferred validation mode
- Strict mode behavior configurable through env

## 12) Frontend rules

For `/build` tasks that name a frontend toolchain (Tailwind, React, Vue, ...), Clogem adds the strict rules in `clogem/ai/FRONTEND.md` (semantic HTML, accessibility, responsive CSS, a consistent visual system) to the build prompts.

## 13) Visual review (frontend)

For frontend outputs, Clogem can run screenshot-based review:

- Headless screenshot capture (Playwright path)
- Gemini vision review of layout and UI quality
- Findings can be fed back into a fix pass

## 14) MCP plugin ecosystem

Clogem can call external MCP servers:

- Built-in aliases for providers like Jira/Sentry/Datadog/DB schema
- Custom plugin registry via JSON env config
- Runtime discovery and invocation via `/mcp/*` commands

## 15) Memory and continuity

Clogem maintains session/project continuity:

- Uses persisted memory context (`memory.json` in the state folder, preserved across updates)
- Session history for `/resume` is size- and age-limited; `clogem cache status|clear` shows and removes what Clogem stores
- Applies memory during routing and responses
- Designed for iterative multi-turn project work

## 16) CLI UX and discoverability

- Rich terminal output and status traces
- Turn traces written to `.clogem/logs/last-turn.json`
- Prompt-toolkit completion for `/` and `@` menus
- Session command hints in the REPL
- Boot checks for required providers before workflow starts
- `clogem run` for CI/scripts (same pipeline as REPL)

## 17) Git workflow (in-session)

- `/diff`, `/branch`, `/commit`, `/pr` with safeguards (no commits on `main`)
- `clogem run --issue N` loads GitHub issue context via `gh`

## 18) Plan-first and MCP context

- `/plan` records an approved plan in the state folder (plus a copy in `.clogem/plan.md`); only recorded, unexpired plans prepend to BUILD prompts
- BUILD auto-injects MCP context when Jira/GitHub refs match configured plugins

## 19) Config profiles

- TOML config + `fast` / `thorough` profiles
- Per-stage timeouts: router, build, PDF, validation

---

For command-specific usage, see [`help.md`](help.md).

---

# Reference: validation, directives, mentions, vision, MCP and RAG

(Moved from the README.)

## Automated Validation Loop (Execution):

When you use `/build`, clogem now attempts to "close the loop" by running the detected repo checks and feeding failures back into Codex for a second pass.

- It runs the detected test command (Python: `python -m pytest`, Node: `npm test`).
- It runs the detected lint command when available (Python: `ruff` or `flake8`; Node: `npm run lint`/`npm run eslint`).
- If `tsconfig.json` exists in a Node repo, it also runs `npx tsc --noEmit` (best-effort).
- Safety: it executes these checks inside a temporary copy of your repo to reduce the risk of host file deletion.
- The loop stops after `CLOGEM_VALIDATION_MAX_ATTEMPTS` (default `2`) attempts.

### Docker-Preferred, Fallback to Sandbox

By default, validation uses the filesystem sandbox (fast, zero Docker setup).

If you want Docker validation (preferred when available), enable it explicitly:

- CLI: `clogem --validation-docker`
- Env: `CLOGEM_VALIDATION_DOCKER=yes`

Strict mode:

- If `CLOGEM_STRICT_SANDBOX=1` and Docker is not available, validation **fails** (strict mode is a hard gate).

Docker base images:

- Python: `python:3.12-slim` (override with `CLOGEM_DOCKER_PY_IMAGE`)
- Node: `node:20-slim` (override with `CLOGEM_DOCKER_NODE_IMAGE`)

### Faster Filesystem Sandbox

To avoid copying huge projects, the sandbox copies **only git-tracked files** (falls back to a conservative full copy if the repo is not a git checkout).

### Session directives (task mode)

Prefix the **first line** of your message with one of these. A message without `/build` is a conversation. `@` mentions are included in that reply and in `/build`.

On a conversation turn, Clogem uses the command list above. It can add one `Idea:` of its own. If you correct it or say how you want it to work, Clogem asks before storing that as a preference for this project (`/memory` lists and removes entries).


| Command    | Meaning                                                                                     |
| ---------- | ------------------------------------------------------------------------------------------- |
| `/build …` | Run the full implementation pipeline and write project files. Plain messages do not.       |
| `/plan …`  | Planning / design. Writes a plan; it does not edit the project.                            |
| `/debug …` | Debugging conversation (root cause, repro, targeted fixes). It does not edit the project.  |
| `/agent …` | Autonomous, multi-step coding advice within the scoped task. It does not edit the project. |
| `/ask …`   | Pure Q&A. Same conversational path as a message with no slash command.                     |
| `/research …` | Each available model researches at the same time (Codex, Gemini, Grok when installed, Claude when `ANTHROPIC_API_KEY` is set), including the orchestrator's model. The orchestrator then checks conflicts and writes one answer. Without `@` files, Gemini may use Google Search grounding; other models are not told they have that search. With `@` paths, every model stays inside those sources. |


### @ file and folder mentions

In your task text you can reference paths so their contents are included in the reply or the `/build` prompts:

- `@relative/path/to/file.py` — file contents (UTF-8 text; very large files are truncated)
- `@docs/spec.pdf` — PDF text extraction (best effort; page-limited)
- `@src` or `@docs/` — directory tree listing (depth and entry limits apply)
- `@"path with spaces/file.txt"` — use double quotes inside the `@…` form for spaces

Symbol mentions (ctags/universal-ctags; best-effort):

- `@MyClassName` or `@my_function` — if `universal-ctags` (with JSON output) is available on PATH, Clogem will inline a short snippet around the symbol definition (instead of requiring an explicit `@path/to/file`).
You can disable this with `CLOGEM_SYMBOL_INDEX=0`.

Paths must resolve under the **repo root**, your **current working directory**, or `**CLOGEM_CODEX_WORKDIR`**. Anything else is skipped with a note in the attachment block.

Optional limits: `CLOGEM_AT_MAX_FILE_BYTES` (default `400000`), `CLOGEM_AT_MAX_TOTAL_CHARS` (default `120000`) for the whole attachment block.

### Frontend rules (UI-heavy frontend tasks)

For **frontend-heavy** `/build` tasks (for example a prompt that names Tailwind, React, Vue, Svelte, or asks for an HTML/CSS/JS UI), clogem adds the strict rules in `clogem/ai/FRONTEND.md` to the draft, fix and review prompts: semantic HTML, keyboard and screen-reader accessibility, mobile-first responsive CSS, a small consistent visual system, and surgical edits when you provide existing markup.

Generic requests such as "build a landing page" are handled by the normal pipeline; the strict rules apply only when you name a frontend toolchain. Rules apply only on `/build`. A plain question stays a conversation.

### Multimodal UI Validation (Vision Pass)

For frontend-heavy turns, clogem can run a visual validation stage after files are written:

1. Capture a headless screenshot (Playwright; static `index.html` style outputs).
2. Send screenshot + task intent to Gemini Vision for layout review.
3. Feed visual findings into a final Codex fix pass.

Env controls:

- `CLOGEM_VISUAL_REVIEW=1` (default on)
- `CLOGEM_VISUAL_REVIEW_MODEL` (default `gemini-2.5-pro`)

Requirements for screenshot capture: install it into Clogem's private environment with

```bash
clogem install visual     # Playwright and the Chromium browser, about 300 MB; asks first
clogem install visual --remove
```

It never touches your system Python. After a `clogem update` the new version has a fresh environment, so run the command again (`clogem doctor` tells you when that is needed).

---

## Deep MCP Plugin Integration

Clogem can connect to external MCP tool servers (Jira, Sentry, Datadog, DB schema, custom tools).

### Plugin configuration

Built-in aliases (set command + optional args):

- `CLOGEM_MCP_JIRA_CMD`, `CLOGEM_MCP_JIRA_ARGS`
- `CLOGEM_MCP_SENTRY_CMD`, `CLOGEM_MCP_SENTRY_ARGS`
- `CLOGEM_MCP_DATADOG_CMD`, `CLOGEM_MCP_DATADOG_ARGS`
- `CLOGEM_MCP_DBSCHEMA_CMD`, `CLOGEM_MCP_DBSCHEMA_ARGS`

Custom registry JSON:

- `CLOGEM_MCP_PLUGINS_JSON`

Example:

```json
{
  "jira": { "cmd": "npx", "args": "-y your-jira-mcp", "timeout_sec": 60 },
  "sentry": { "cmd": "npx", "args": "-y your-sentry-mcp" }
}
```

### Plugin command flow

1. `/mcp/plugins`
2. `/mcp/tools jira`
3. `/mcp/call jira get_ticket {"id":"402"}`

This enables workflows like: inspect a Jira ticket, fetch Sentry traces, read DB schema context, then implement + validate fixes in one Clogem session.

---

## Deep Semantic Context (Full-Repo RAG)

Clogem supports local vector retrieval to find related logic beyond exact symbols/imports.

- Backend: LanceDB + sentence-transformers (local embeddings)
- Scope: full repo source traversal (configurable extensions)
- Retrieval: semantic nearest-neighbor chunks injected into build context
- Fallback: if vector deps are unavailable, Clogem falls back to structural repo context

### What this helps with

- "Where else do we handle authentication?"
- "Show similar styling/component patterns."
- "Find related logic that does not share the same symbol names."

### RAG commands

- `/rag/search <query>`: inspect semantic matches directly

### Index lifecycle

- The index is stored in the Clogem state folder for each repo (`~/.local/share/clogem/state/repos/<id>/vector_db`), not in your project
- Clogem keeps a manifest of file hashes plus the model, chunk size, file types and Clogem version. When only some files change, only those files are re-embedded and rows for deleted files are removed; if the model or settings change, the index is rebuilt
- `.clogem/`, version-control and dependency folders, and files that look like secrets (`.env*`, `*.pem`, `*.key`, `id_rsa*`, `credentials.json`, ...) are never indexed
- Two Clogem sessions in the same repo take turns building the index (a lock file), so the index cannot be corrupted
- Clogem never downloads the embedding model on its own. If it is not already on your machine, vector search is skipped, you get a keyword-based context instead, and `/rag/status` explains why. Set `CLOGEM_VECTOR_ALLOW_DOWNLOAD=1` to allow a one-time download (about 90 MB, pinned to a fixed model revision). `HF_HUB_OFFLINE=1` keeps it fully offline

### Controls

- `CLOGEM_VECTOR_RAG=1` enable vector retrieval for build context
- `CLOGEM_VECTOR_REBUILD=1` force rebuild
- `CLOGEM_VECTOR_TOP_K` number of semantic matches
- `CLOGEM_VECTOR_CHUNK_CHARS` chunk size

Install the optional dependencies into Clogem's private environment:

```bash
clogem install vector     # LanceDB and sentence-transformers (includes PyTorch), about 1 GB; asks first
clogem install vector --remove
```

Vector search turns itself on once the packages import (unless `CLOGEM_VECTOR_RAG=0`). It never touches your system Python. From a source checkout you can still run `pip install ".[vector]"` yourself. `clogem doctor` shows whether each feature is active.
