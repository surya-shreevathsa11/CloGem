# Clogem (Codex + Gemini Workflow)

A CLI-based development system that combines:

- Codex → code generation
- Gemini → strict code review
- System → diff + improvement summary

This creates a self-improving coding workflow that works for:

- Scripts (Python, JS, etc.)
- Web development (HTML/CSS/JS)
- Backend APIs
- General coding tasks

---

## Features

- Iterative improvement loop
- Independent review (no bias from generation)
- Code diff (before vs after)
- Improvement summary
- Multi-file project generation
- CLI-based workflow (fast and repeatable)

Detailed capability reference: [`docs/features.md`](docs/features.md)  
Command reference: [`docs/commands.md`](docs/commands.md)

---

## Quick Start (2-3 minutes)

Most users only need this:

```bash
npm install -g @shywolf/clogem
clogem
```

On first run, choose **Quick setup** (default). It installs Codex, asks for your Gemini key (so the Gemini CLI is not needed), saves keys in a private file and ends by checking that each provider really works. Choose **Skip for now** to do it later.

- Works on **macOS**, **Linux** and **Windows through WSL**. Native Windows is not supported: the launcher says so and shows the WSL steps
- Needs **Node.js 20+**. Setup asks before it installs anything with a package manager (Homebrew on macOS; apt, dnf, zypper, apk or pacman on Linux) and shows the exact command first
- You can add optional providers later with `clogem setup` and choosing full setup
- Add or update one key anytime with `clogem key gemini` (or `openai`, `claude`, `grok`). The key is typed hidden and never shown again
- If something is not working, run `clogem doctor`: it says what is wrong and the exact command that fixes it

If you are editing Clogem itself from source, continue to the full install sections below.

---

## How Codex, Gemini, and Claude work in Clogem

Clogem is an **orchestrator**: it calls external models through **named roles**. You can change which **provider** (Codex / Gemini / Claude) handles each role; defaults favor **Codex for authoring** and **Gemini for independent review**, so the reviewer is never the same “voice” as the drafter.

### Default role → provider map

| Role | Default provider | Role in the app |
|------|------------------|-----------------|
| **orchestrator** | Codex | Conversation, `/ask`, `/research` compile, and memory |
| **planner** | Grok (Codex if Grok is missing) | Planning step before implementation. Grok is used when the `grok` CLI or `XAI_API_KEY` is available; otherwise this role stays on Codex. |
| **coder** | Codex | Draft code, apply diffs, improvement passes after review |
| **reviewer** | Gemini | **Independent** review of generated code (security, design, consistency) |
| **summariser** | Gemini | Short summaries of outcomes and diffs |

**Claude** is **optional**. It is used only when you assign one or more roles to `claude` (for example `coder=claude`) via `--role-provider` or `CLOGEM_ROLE_PROVIDER_MAP`. Claude runs through the **Anthropic SDK** only (`ANTHROPIC_API_KEY`); there is no separate `claude` CLI inside Clogem.

**Grok** plans by default. It is a coding agent (Grok Build): strong at turning a task into a concrete plan, tool use, and a second opinion that is neither the Codex drafter nor the Gemini reviewer. When `grok` is on `PATH`, Clogem calls `grok -p …` after `grok` browser login. If the CLI is missing and `XAI_API_KEY` is unset, the planner falls back to Codex and Clogem still starts. The xAI API (`https://api.x.ai/v1`) is pay-per-token and is not the free grok.com chat quota. Set `CLOGEM_GROK_BACKEND=sdk` to force the API. Map other roles with `--role-provider coder=grok` if you want Grok to draft as well.

### How a turn flows

A normal message is a conversation. The **orchestrator** (Codex by default) answers it. `/ask`, `/debug`, and `/agent` stay on that path and do not write project files. `/plan` writes a plan. `/research` asks each available model at the same time, then the orchestrator compiles one answer.

`/build` is the command that writes files. It does not spend a call deciding whether to build:

1. **Planner** (**Grok** when installed, otherwise **Codex**) outlines the change. **Coder** (**Codex**) produces or edits code.
2. **Reviewer** (**Gemini**) audits the result without having authored it.
3. **Coder** (**Codex**) applies improvements informed by review.
4. **Summariser** (**Gemini**) condenses what changed.

Live weather or news questions can call **Gemini + Google Search grounding** on the SDK path only. See `CLOGEM_GEMINI_REALTIME` below.

### Backends: CLI vs SDK

| Provider | How Clogem talks to it |
|----------|-------------------------|
| **Codex** | `codex exec …` (**CLI**) and/or **OpenAI SDK** (`CLOGEM_CODEX_BACKEND=auto\|sdk\|cli`) |
| **Gemini** | `gemini …` (**CLI**) and/or **Google GenAI SDK** (`CLOGEM_GEMINI_BACKEND=auto\|sdk\|cli`) — review, summary, optional grounded “today” answers |
| **Claude** | **Anthropic SDK only** (`CLOGEM_CLAUDE_BACKEND=sdk`) |
| **Grok** | `grok -p …` (**CLI**, browser login) and/or **xAI API** via the OpenAI SDK (`CLOGEM_GROK_BACKEND=auto\|sdk\|cli`, `XAI_API_KEY`) |

In **`auto`**, Clogem prefers the **CLI** when it is available and falls back to the SDK only if the CLI is not found. For Gemini, this means `auto` uses the `gemini` CLI path even when `GEMINI_API_KEY` is set — which fails for personal accounts whose CLI Google login is deprecated. **Individuals must set `CLOGEM_GEMINI_BACKEND=sdk`** and provide `GEMINI_API_KEY` or `GOOGLE_API_KEY`.

---

## Why Use Clogem Over Standalone CLIs?

Standalone CLIs like `codex` or `gemini` are great for quick, direct edits.  
Clogem is optimized for engineering quality on larger tasks by adding review and validation around model calls. You start that loop with `/build`.

### 1) Workflow Rigor (Dual-Agent Loop)

- **Standalone:** usually single-author flow (model writes, human reviews).
- **Clogem:** `Codex draft -> Gemini independent review -> Codex improve`, which mirrors a PR author/reviewer pattern and reduces shallow or hallucinated output.

### 2) Explicit `/build`

- **Standalone:** mixed prompts can jump into implementation too early.
- **Clogem:** a normal message is a conversation. `/build` is the command that writes project files.

### 3) Frontend Rules for UI-heavy Builds

- **Standalone:** strong general-purpose UI generation, but no consistent quality bar for markup, accessibility or responsiveness.
- **Clogem:** when a `/build` names a frontend toolchain (Tailwind, React, Vue, ...), strict rules from `clogem/ai/FRONTEND.md` (semantic HTML, accessibility, responsive CSS, restrained visual style) are added to the prompts, and the visual review checks the result.

### 4) Persistent Context + Managed Memory

- **Standalone:** strong session context, but long-term project decisions are easy to lose across runs.
- **Clogem:** remembers stack, constraints and decisions **per project** in the Clogem state folder (see [Where Clogem keeps your data](#where-clogem-keeps-your-data)), with pruning to keep context focused. Model suggestions are saved only after you agree, and `/memory` shows, forgets or clears them.

### 5) Self-Correcting Validation Loop

- **Standalone:** you usually run tests/lint manually and paste failures back.
- **Clogem:** can run detected checks in sandbox/Docker and feed failures back into an automatic correction pass.

### Quick Comparison


| Dimension          | Standalone CLIs (`gemini`, `codex`) | Clogem                                         |
| ------------------ | ----------------------------------- | --------------------------------------------- |
| Model usage        | Single-provider, direct             | Multi-provider orchestration                  |
| Review process     | Human-only review                   | Cross-model peer review (`Codex <-> Gemini`)  |
| Context continuity | Mostly session-scoped               | Persistent summarized project memory          |
| Validation         | Manual test/lint loop               | Auto-sandboxed validation + retry             |
| Primary strength   | Speed, one-off tasks                | Quality, correctness, multi-file project work |


### Practical Guidance

- Use **standalone CLIs** for quick scripts, short Q&A, and small one-file changes.
- Use **Clogem** for feature builds, refactors, architecture work, and tasks where you want independent review plus automated verification.

---

## Project Structure

```
ai_automation/
│
├── clogem/
│   ├── cli.py
│   ├── ui.py
│   ├── core/
│   ├── providers/
│   ├── context/        # includes frontend_detection.py
│   ├── state/
│   ├── safety/
│   ├── integrations/
│   ├── runtime/
│   ├── services/
│   ├── ai/             # CODEX.md, GEMINI.md, FRONTEND.md prompt rules
│   ├── data/           # host_tools.json: package names per package manager
│   └── __init__.py
├── tests/
│   └── test_frontend_detection.py
│
├── setup.py
├── README.md
```

---

## Requirements

| Component | Purpose |
|-----------|---------|
| **Python 3.10+** | Required by Clogem (`pyproject.toml`). Older system Pythons (e.g. macOS 3.9) are not enough. |
| **pipx** | Installs the `clogem` command in an isolated environment (recommended). |
| **Node.js + npm** | Installs the **Codex** and **Gemini** CLIs globally (`@openai/codex`, `@google/gemini-cli`). |
| **Codex CLI** (`codex`) | OpenAI Codex — drafting and orchestration (`codex exec …`). |
| **Gemini CLI** (`gemini`) | Google Gemini — review and summaries (`gemini -p …`). Still useful as a CLI backend for enterprise / Code Assist setups. For **personal accounts**, the "Sign in with Google" flow on Gemini CLI is deprecated (June 2026); use an API key + SDK instead (see below). |
| **Grok CLI** (`grok`) | Optional but recommended. Default **planner** when installed. Install script: `curl -fsSL https://x.ai/cli/install.sh \| bash`, then `grok` to sign in. Without it, planning stays on Codex. |
| **API keys** | For **individuals**: `GEMINI_API_KEY` (from [AI Studio](https://aistudio.google.com/apikey)) is the recommended Gemini path — set `CLOGEM_GEMINI_BACKEND=sdk` (not `auto`; see below). Also: `OPENAI_API_KEY` for the Codex SDK path; optional `ANTHROPIC_API_KEY` for Claude roles; optional `XAI_API_KEY` for the Grok API when the `grok` CLI is not used. |

On **Windows**, use **WSL** (below). Native Windows is not supported.

---

## Install with npm

This is the install for people who want to use Clogem, not edit it.

```bash
npm install -g @shywolf/clogem
clogem
```

You need **Node.js 20+** and **Python 3.10+**. The `clogem` command creates a private virtualenv, installs the app, and on the first launch runs `clogem setup`.

If Python is missing or has no `venv` module, clogem installs it for the OS it is running on. On a Mac that is `brew install python@3.12` (Homebrew paths under `/opt/homebrew` and `/usr/local` are checked first). On Linux it uses `apt`, `dnf`, `zypper`, `apk`, or `pacman`, from one table (`clogem/data/host_tools.json`) that the launcher and `clogem setup` both read. It always asks first and shows the exact command; without a terminal it only prints the command (pass `--yes` to allow it). It skips `sudo` when you are root, and tells you when `sudo` is missing. A Mac never gets the Debian `apt install python3-venv` text that Python itself prints when `venv` is missing.

Git, curl, and Node.js are installed the same way when they are missing: Homebrew on a Mac, and `apt`, `dnf`, or `pacman` on Linux. Machines that already have them are left alone. Codex, Gemini, Claude Code, and Grok then install with the same commands on both systems.

Setup lists what it will install and asks once:

- **Quick (default):** Codex (`npm install -g @openai/codex`), then `codex login`; and your Gemini API key. With a Gemini key saved, the Gemini CLI is not installed. Without one, setup installs the CLI as well
- **Full:** also Claude Code (`npm install -g @anthropic-ai/claude-code`; Clogem calls Claude only when `ANTHROPIC_API_KEY` is set), Grok (the official install script, then `grok` for browser sign-in), and the optional Gemini CLI (only for Code Assist or enterprise accounts)

If npm's global folder is not writable (system Node from `apt` or `dnf`), setup offers to install into `~/.local` instead, with no sudo, or prints the exact `sudo` command and the nvm alternative. Install output goes to a log file and only one readable line is shown.

Keys live in `~/.config/clogem/env` (a private folder, owner-only file). Clogem never edits your shell startup files unless you pass `--shell-rc`. A key already in your environment always wins over the file. Keys saved by older versions in `.bashrc`/`.zshrc` are moved into the file, and setup offers to remove the old block after making a backup.

Setup ends by checking each provider with a real call and prints `ready`, `missing`, `installed but not signed in`, `key rejected` or `installed but too old`, each with the command that fixes it. It exits non-zero and does not mark itself done while a provider your roles need is not working.

Unattended setup (CI, containers): `clogem setup --yes` uses `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and `XAI_API_KEY` from the environment, or `--key-file PATH` (`NAME=value` lines, `-` for standard input).

Run `clogem setup` again any time. Press Enter on a key you already saved and it stays. To add one key later without the rest of setup:

```bash
clogem key gemini
```

The same command takes `claude`, `grok`, or `openai`. `clogem key` with no name shows which are saved, showing only the last four characters. Pipe a key in with `echo "$KEY" | clogem key openai`. `clogem --skip-setup` skips the first-run wizard.

The first start installs the app (about a minute, about 200 MB, once) with a progress line for each of three steps. The full pip output is written to `~/.local/share/clogem/logs/install.log`; on failure Clogem prints the last lines, a hint for network, proxy or private-index problems, the log path and the command to retry. Dependencies are installed with the pinned versions in `constraints.txt`, so a clean install next month matches the one that was tested. `clogem --version`, `clogem --help` and `clogem doctor` work before the app is installed.

When a new version is published, update from the terminal:

```bash
clogem update
```

It compares the installed version with the newest published one. If they match it prints `Already on 0.x.y.` and touches nothing. Otherwise it prints `old -> new`, runs the update command for how you installed Clogem (`npm`, `pnpm`, `yarn`, `bun` or `volta`; for `npx` and source checkouts it explains what to do), rebuilds the app right away with visible progress, and prints the release notes link. If npm's global folder is not writable (system Node installed with `apt` or `dnf`) it says so and offers an install into `~/.local` (no sudo), or prints the `sudo` and nvm alternatives. If anything fails, your current install is left exactly as it was.

The app is installed in its own folder per version, and the switch to a new version is one atomic step. A session that is already running keeps working while you update, killing an install at any point leaves the previous one usable, and two terminals that start at the same time end with one working install.

## Workspace and file safety

Clogem works inside one **workspace** for the whole session. It is chosen once at startup and printed as the workspace line (the first startup line, unless configuration warnings are printed before it).

| Kind | When | What happens |
|---|---|---|
| git | The folder is inside a git work tree | The workspace is the git root, even if you started in a subfolder. Files are written there |
| plain | Any other normal folder, including a new empty project | Works the same, with a note `(not a git repository)` |
| restricted | Your home directory itself, `/` or a drive root, system directories (`/etc`, `/usr`, `/bin`, `/var`, `/opt`, `/tmp`, `/home`, ...) and the folders under `/proc`, `/sys`, `/dev` and `/boot`, or a folder with more than 5000 entries | Chat only. `/build`, `/plan`, `/test`, `/lint`, `/run` and `/rag/*` are refused and nothing is scanned or written (traces go to Clogem's state folder, not into the folder). `/pdf`, `/ask`, `/research` and plain chat still work, and so do `@file` mentions |

Subfolders of a restricted folder are fine (`~/projects/app` is a normal workspace). Nothing you answer can lift the restriction. To leave it, start Clogem from a project folder or pass `--workspace PATH` (or set `CLOGEM_WORKSPACE`). `/run`, `/test` and `/lint` run at the workspace root.

**Writes.** Before anything is written Clogem shows what will change (file, new or modified, size, git status when available). Diffs are checked first and applied only after approval.

- Ordinary files are asked once per session (`session`, the default). `--yes`, god mode and runs without a terminal write them without asking. With `CLOGEM_WRITE_APPROVAL=always`, a run **without a terminal** writes ordinary files only when `--yes` or god mode is set (it fails closed instead of asking).
- Protected files are asked **every time**: `.git/`, `.github/`, `.circleci/`, `.husky/`, `.clogem/`, `.env*`, `.npmrc`, shell startup files, `.ssh`/`.aws` contents, lockfiles, `setup.py`, anything that looks like a secret, plus `package.json` and `pyproject.toml` when their scripts, entry points or build settings change. Without a terminal they are skipped and listed, never written; `--yes` and god mode never approve them.
- Paths outside the workspace, symlinks, deletions and renames are always refused.
- `CLOGEM_WRITE_APPROVAL`: `session` (default), `always` (ask for every write), `off` (never ask for ordinary files; protected files are still asked).
- `CLOGEM_WRITE_DRY_RUN=1` prints what would be written and writes nothing.
- `/pdf` is not a workspace write: it writes to the launch directory, or to `CLOGEM_PDF_OUTPUT_DIR` when set.

**What Clogem reads.** Scans for context honour `.gitignore` (git folders use git itself) and a `.clogemignore` file in the workspace root. `.clogemignore` supports comments, `dir/`, a leading `/`, `*`, `?` and `**`; `!` negation is not supported. Dependency and build folders and sensitive files (keys, `.env`, credentials) are always skipped and cannot be un-ignored.

## Where Clogem keeps your data

Clogem keeps your memory and history **outside** the app folder, so `clogem update` and reinstalls never delete them.

| What | Where (Linux; macOS uses `~/Library/Application Support/clogem`) |
|---|---|
| App code and private Python environment | `~/.local/share/clogem/versions/<version>-<id>/` (one per version; the `current` file names the active one; old ones are removed once no session uses them) |
| Install log | `~/.local/share/clogem/logs/install.log` |
| Memory and session history (`/resume`) | `~/.local/share/clogem/state/` |
| Search indexes (vector index, symbol index) for each repo | `~/.local/share/clogem/state/repos/<id>/` |
| Plan and last-turn trace | `.clogem/` in your project. Clogem adds a `.clogem/.gitignore`, so these never show up in `git status` |
| Your settings | `~/.config/clogem/config.toml` and `.clogem.toml` in the repo |

Set `CLOGEM_HOME` to move the whole data folder (app, environment and state).

See what is stored and how big it is, or clear a store:

```bash
clogem cache status
clogem cache clear vector symbols     # rebuildable indexes
clogem cache clear all                # indexes and logs only (never memory or history)
clogem cache clear history --yes      # history, memory and model must be named, and cannot be recovered
```

Memory, history and the downloaded embedding model are never cleared by `all`. Clearing a repo's indexes needs `--all-repos` to cover every repo. The session history keeps 90 days and 5 MB by default (`CLOGEM_JOURNAL_MAX_DAYS`, `CLOGEM_JOURNAL_MAX_BYTES`), and the last 20 turn traces are kept in `.clogem/logs/turns/` (`CLOGEM_LOG_KEEP_TURNS`).

Anything saved to history or a trace is passed through a redaction step first, so common API key formats, bearer tokens and `Authorization` headers are replaced with `[REDACTED:...]`. This applies to stored copies only; it does not change what is sent to a model.

**Upgrading from 0.1.9:** older versions kept `memory.json` and the history inside the app folder, and 0.1.9's `clogem update` deletes that folder after `npm update`. The new package ships a small install script (`npm/scripts/postinstall.js`) that npm runs during that update, before the delete. It only **copies** `memory.json` and the session history into the state folder (never overwrites, never deletes, never fails the install, prints a line only when it saved something). So `clogem update` from 0.1.9 is safe. If you run npm with scripts turned off (`ignore-scripts=true`), the script does not run: copy `~/.local/share/clogem/app/memory.json` and `~/.local/share/clogem/app/.clogem/session-history.jsonl` into `~/.local/share/clogem/state/` first, or install with `npm install -g @shywolf/clogem@latest` and start `clogem` (the new launcher copies them itself when the folder still exists). In the versions after 0.1.9, `clogem update` never deletes your state, and the old `app` and `venv` folders are removed after the new install is verified and no session is using them.

## Full installation from a git clone (end-to-end)

Do these **in order** the first time you set up the machine.

1. **Remove legacy pipx installs** if you used older names — see [Uninstalling old packages](#uninstalling-old-packages-devai-cogem-and-clogem).
2. **Install Python 3.10+** and **pipx** — [macOS](#macos-macos--macbook), [WSL / Linux](#part-a--wsl-windows-subsystem-for-linux), or your OS package manager.
3. **Clone** this repository and `cd` into the project root.
4. **Install Clogem**: `pipx install -e . --force` (use `--python "$(command -v python3.12)"` on macOS if the default Python is too old).
5. **Install Codex + Gemini CLIs** globally with npm (see [Part B](#part-b--nodejs-and-npm-for-codex--gemini-clis)).
6. **Install the Grok CLI** (planner). See [Grok CLI](#grok-cli-planner-role).
7. **Sign in or set keys**:
   - **Codex:** run `codex login` (or `codex` once) and complete sign-in per the upstream prompts.
   - **Gemini (individuals):** personal Google login on Gemini CLI is deprecated as of June 2026. Instead, create an API key at <https://aistudio.google.com/apikey>, then `export GEMINI_API_KEY=<your-key>` and `export CLOGEM_GEMINI_BACKEND=sdk`.
   - **OpenAI SDK** (optional): `export OPENAI_API_KEY=<your-key>` if you want the Codex SDK backend in addition to the CLI.
   - **Grok:** run `grok` once and finish browser sign-in. Optional API instead of the CLI: `export XAI_API_KEY=<your-key>`.
8. **Verify**: run `clogem` — the boot sequence checks for Codex and Gemini availability. Grok is checked only when a role still maps to it.

**Optional — development dependencies** (running tests from a clone): create a venv and run `pip install -e ".[dev]"` (see `pyproject.toml`). This is separate from the `pipx` install you use day-to-day.

---

## Uninstalling old packages (devai, cogem, and Clogem)

Older iterations of this project used different **pipx** application names. Remove them so you do not have stale commands or wrong packages.

```bash
pipx list
```

Uninstall legacy names (ignore errors if a name was never installed):

```bash
pipx uninstall devai
pipx uninstall cogem
pipx uninstall clogem
```

Then install the current package from a fresh clone (see [Full installation](#full-installation-end-to-end)):

```bash
cd /path/to/Clogem
pipx install -e . --force
```

**Virtualenv copy** (if you used `python -m venv .venv` and `pip install -e .` instead of pipx):

```bash
deactivate  # if the venv is active
rm -rf .venv
```

**Global npm CLIs** (only if you want to remove Codex/Gemini CLIs entirely):

```bash
npm uninstall -g @openai/codex @google/gemini-cli
```

---

## macOS (macOS / MacBook)

Apple’s system Python is often **3.9.x**. Clogem needs **Python ≥ 3.10**, so install a newer Python and point **pipx** at it.

### 1. Install tooling (Homebrew — recommended)

Install [Homebrew](https://brew.sh) if you do not have it, then:

```bash
brew install python@3.12 pipx node
pipx ensurepath
```

Close and reopen **Terminal** (or run `source ~/.zshrc`). Confirm:

```bash
python3.12 --version
pipx --version
node -v
npm -v
```

### 2. Clone and install Clogem with pipx

```bash
cd ~/Projects   # or wherever you keep repos
git clone https://github.com/surya-shreevathsa11/Clogem.git
cd Clogem
pipx install -e . --force --python "$(command -v python3.12)"
```

If `pipx` still picks the wrong interpreter, pass the full path from `brew --prefix python@3.12`, e.g. `$(brew --prefix python@3.12)/bin/python3.12`.

### 3. Install Codex and Gemini CLIs

```bash
npm install -g @openai/codex @google/gemini-cli
codex --version
gemini --version
```

Authenticate **Codex** by running `codex login` and completing the sign-in flow. (Do not attempt the Gemini CLI Google login for personal accounts — see step 4.)

Install the Grok CLI (used for planning when it is present):

```bash
curl -fsSL https://x.ai/cli/install.sh | bash
export PATH="$HOME/.grok/bin:$PATH"
grok --version
```

Then run `grok` once and complete browser sign-in. If you skip this, Clogem keeps planning on Codex.

### 4. API keys (recommended for individuals)

Personal Google login on Gemini CLI is deprecated as of June 2026. **Individuals must use an AI Studio API key** with the SDK backend.

Save them with Clogem, which keeps them in a private file (`~/.config/clogem/env`) instead of your shell startup file:

```bash
clogem key gemini    # https://aistudio.google.com/apikey — required for individuals
clogem key openai    # optional: enables the Codex SDK backend
clogem key claude    # only if you map roles to Claude
clogem key grok      # only if you use the Grok API instead of the grok CLI
```

Saving a Gemini key also selects the SDK backend. Exporting the same variable in your shell still works and takes priority over the file.

### 5. Troubleshooting on Mac

| Problem | What to do |
|---------|------------|
| `requires-python` / version error during `pipx install` | Use `--python` with **python3.10+** (see step 2). |
| `command not found: clogem` after pipx | Run `pipx ensurepath`, restart Terminal, check `echo $PATH`. |
| Live weather/news not grounded | Set `CLOGEM_GEMINI_BACKEND=sdk` (not `auto` — with the Gemini CLI installed, `auto` picks the CLI path and does not use the SDK key) and set `GEMINI_API_KEY`. |
| npm `ENOTEMPTY` / rename error during `npm install -g @openai/codex` or `@google/gemini-cli` | Remove stuck directories and reinstall: `sudo rm -rf /usr/local/lib/node_modules/@openai/codex /usr/local/lib/node_modules/@openai/.codex-* /usr/local/lib/node_modules/@google/gemini-cli /usr/local/lib/node_modules/@google/.gemini-cli-*` then `sudo npm install -g @openai/codex @google/gemini-cli`. |
| `unexpected argument '--full-auto'` from Codex CLI | Update Clogem. Current releases pass `--sandbox workspace-write` and `--approve-for-me` instead of the removed `--full-auto` flag. |
| Codex 401 / `refresh_token_reused` error | Run `codex logout` then `codex login` to refresh credentials. |
| Gemini "client is no longer supported" or Code Assist individuals error | Personal Google login on Gemini CLI is deprecated (June 2026). Use an AI Studio API key: `export GEMINI_API_KEY=<key>` and `export CLOGEM_GEMINI_BACKEND=sdk`. Do not install Antigravity CLI as a Clogem workaround — it is not supported by Clogem. |

---

## Part A — WSL (Windows Subsystem for Linux)

Use this when you develop on **Windows** and want Linux tooling in one place.

### 1. Install WSL

Open **PowerShell as Administrator**:

```powershell
wsl --install
```

Restart the machine if Windows asks you to. Optionally install a specific distro (example: Ubuntu):

```powershell
wsl --install -d Ubuntu
```

### 2. Open your distro

From **PowerShell** or **Start menu**:

```powershell
wsl
```

Or launch **Ubuntu** (or your distro) from the app list. You should get a Linux shell (`bash`).

### 3. Update packages (inside WSL)

```bash
sudo apt update && sudo apt upgrade -y
```

### 4. Install Python and pipx (inside WSL)

```bash
sudo apt install -y python3 python3-pip pipx
pipx ensurepath
```

Reload your shell config:

```bash
source ~/.bashrc
```

---

## Part B — Node.js and npm (for Codex + Gemini CLIs)

Both official CLIs are published on **npm** and are typically installed **globally**.

### Install Node.js (inside WSL)

Pick one approach:

**Option 1 — distro packages (simple)**

```bash
sudo apt install -y nodejs npm
```

**Option 2 — current LTS (recommended for latest Node)**

Use the [NodeSource setup](https://github.com/nodesource/distributions) or [nvm](https://github.com/nvm-sh/nvm) for your distro, then confirm:

```bash
node -v
npm -v
```

---

## Part C — Codex CLI (npm)

Official package: `**@openai/codex**`. See [openai/codex](https://github.com/openai/codex) and [Codex documentation](https://developers.openai.com/codex).

### Install globally

```bash
sudo npm install -g @openai/codex
```

### Verify

```bash
codex --version
```

Run `codex` once and complete sign-in (e.g. ChatGPT or API key) per upstream docs.

---

## Part D — Gemini CLI (npm)

Official package: `**@google/gemini-cli**`. See [google-gemini/gemini-cli](https://github.com/google-gemini/gemini-cli) and [Gemini CLI docs](https://geminicli.com/docs/).

### Install globally

```bash
npm install -g @google/gemini-cli
```

Optional tags (from upstream):

```bash
npm install -g @google/gemini-cli@latest
```

### Run without a global install (npx)

```bash
npx @google/gemini-cli --help
```

`clogem` expects the `gemini` command on `PATH`, so prefer a global install for daily use.

### Verify

```bash
gemini --help
```

`gemini -p "hello"` can be used to confirm the CLI itself works (CLI-backend verification only). **Individuals using `CLOGEM_GEMINI_BACKEND=sdk` do not need the CLI to accept Google login** — Clogem will use the API key directly and the CLI sign-in step is not required.

**Authentication:**

- **Individuals (recommended):** Personal Google login on Gemini CLI is deprecated as of June 2026. Set `GEMINI_API_KEY` (get one at <https://aistudio.google.com/apikey>) and set `CLOGEM_GEMINI_BACKEND=sdk`. Do not rely on the Gemini CLI Google-login flow for personal accounts, and do not use `CLOGEM_GEMINI_BACKEND=auto` — with the CLI on `PATH`, `auto` routes through the CLI, not the SDK.
- **Enterprise / paid CLI setups:** Gemini CLI may still work for Code Assist or API-key-authenticated CLI configurations. Clogem can use `CLOGEM_GEMINI_BACKEND=cli` when the `gemini` CLI is functional.

See also the upstream [authentication guide](https://github.com/google-gemini/gemini-cli/blob/main/README.md#-authentication-options).

---

## Grok CLI (planner role)

Grok is the default **planner** when the CLI (or `XAI_API_KEY`) is available. Codex still drafts and Gemini still reviews.

### Install

macOS and Linux:

```bash
curl -fsSL https://x.ai/cli/install.sh | bash
```

The binary lands in `~/.grok/bin`. The installer adds that directory to your shell config. Open a new terminal, or run:

```bash
export PATH="$HOME/.grok/bin:$PATH"
grok --version
```

### Sign in

```bash
grok
```

Finish the browser login. Headless checks:

```bash
grok -p "Reply with exactly: ok"
```

Without `grok` and without `XAI_API_KEY`, Clogem starts normally and the planner stays on Codex.

To force the paid API instead of the CLI:

```bash
export XAI_API_KEY="xai-..."
export CLOGEM_GROK_BACKEND=sdk
```

---

## Part E — This project (`clogem`)

You should already have followed [Full installation](#full-installation-end-to-end) and [Uninstalling old packages](#uninstalling-old-packages-devai-cogem-and-clogem). This section is the short version.

### 1. Get the code

```bash
git clone https://github.com/surya-shreevathsa11/Clogem.git
cd Clogem
```

Use your fork URL if applicable.

### 2. Install the `clogem` command (pipx, from repo root)

```bash
pipx install -e . --force
```

On **macOS**, if the default Python is too old:

```bash
pipx install -e . --force --python "$(command -v python3.12)"
```

### 3. Run

```bash
clogem
```

Clogem keeps each project's memory in its state folder (see [Where Clogem keeps your data](#where-clogem-keeps-your-data)), not in your project.

### 4. Update after `git pull`

```bash
pipx install -e . --force
```

---

## Usage

### General pattern

```
clogem
>>> your task
```

### Examples

Script:

```
>>> write python script to rename files in a folder
```

Web page:

```
>>> create landing page with navbar and hero section
```

Backend:

```
>>> build node API with login route and JWT authentication
```

---

## Workflow

1. Codex generates code
2. Gemini reviews independently
3. Codex improves based on review
4. System outputs:
  - improved code
  - diff
  - summary

---

## Project Mode

If the task includes multiple files:

- The system creates files automatically  
- Open HTML in the browser from Windows, from WSL you can use:

```bash
explorer.exe index.html
```

---

## Important Rules

- Describe what you want, not necessarily how to code it  
- Avoid mixing manual coding with the automated workflow when you want the full loop  
- Use separate folders per project when it helps

---

## Philosophy

This is not a generic chat assistant.

It is a controlled development system where:

- generation is separate from validation  
- review is independent  
- improvements are traceable

---

## Updating the tool

After `git pull`, reinstall the pipx app from the repo root (same as [Part E — step 4](#part-e--this-project-clogem)):

```bash
pipx install -e . --force
```

---

## CLI options (optional)

### LLM models and role/provider mapping

Clogem supports four providers (`codex`, `gemini`, `claude`, `grok`) and five roles:
`orchestrator`, `planner`, `coder`, `reviewer`, `summariser`.

Default role map:

- `orchestrator=codex`
- `planner=grok` (falls back to Codex when the Grok CLI and `XAI_API_KEY` are both missing)
- `coder=codex`
- `reviewer=gemini`
- `summariser=gemini`

You can override role mapping with:

- `--role-provider ROLE=PROVIDER` (repeatable)
- `CLOGEM_ROLE_PROVIDER_MAP` (comma-separated `role=provider` pairs)

Model overrides:


| Provider         | Model source                               | Used for                                           |
| ---------------- | ------------------------------------------ | -------------------------------------------------- |
| **Codex**        | `--codex-model` / `CLOGEM_CODEX_MODEL`      | Any role mapped to `codex`                         |
| **Gemini**       | `--gemini-model` / `CLOGEM_GEMINI_MODEL`    | Any role mapped to `gemini`                        |
| **Claude (SDK)** | `--claude-model` / `CLOGEM_CLAUDE_MODEL`    | Any role mapped to `claude` (SDK-only, no CLI fallback) |
| **Grok**         | `--grok-model` / `CLOGEM_GROK_MODEL`        | Any role mapped to `grok` (CLI when `grok` is on PATH, else xAI API) |


- **If you do not set a model** for a backend, clogem **does not pass `-m`** for that CLI, so **that tool’s default model** is used (same as running `codex` / `gemini` without `-m`).
- **Valid `MODEL_ID` strings** depend on your installed CLI version and account (OpenAI, Google, etc.). Examples people use include `o3`, `gemini-2.5-pro`, `gemini-2.5-flash`; exact names are defined by each CLI — use `codex exec --help` and `gemini --help` on your machine.

```bash
clogem --codex-model o3 --gemini-model gemini-2.5-pro
clogem --role-provider coder=claude --role-provider reviewer=gemini --claude-model claude-sonnet-4-6
clogem --role-provider coder=grok
```

Only one backend:

```bash
clogem --gemini-model gemini-2.5-flash
clogem --codex-model o3
```

If a flag is omitted, you can still set defaults with the environment variables in the table below.

### SDK-backed model calls (OpenAI + Google GenAI)

Clogem supports SDK backends for OpenAI, Google GenAI, and Anthropic.

- `CLOGEM_CODEX_BACKEND=auto|sdk|cli` (default `auto`)
- `CLOGEM_GEMINI_BACKEND=auto|sdk|cli` (default `auto`)
- `CLOGEM_GEMINI_REALTIME=1` (default on): questions that look like **live weather or news** are answered with **Gemini + Google Search grounding** (SDK path only), using your machine’s **local date/time** so “today” matches your clock. Set `0` to disable. Grounding needs a Gemini API key (`GEMINI_API_KEY` / `GOOGLE_API_KEY`) and billing per Google’s pricing; use `gemini-2.5-flash` or another [supported model](https://ai.google.dev/gemini-api/docs/google-search).
- `CLOGEM_CLAUDE_BACKEND=sdk` (Claude is SDK-only)
- `CLOGEM_GROK_BACKEND=auto|sdk|cli` (default `auto`; prefers the `grok` CLI, else the xAI API)
- `CLOGEM_CODEX_SDK_MODEL` (default `gpt-4.1-mini`)
- `CLOGEM_GEMINI_SDK_MODEL` (default `gemini-2.5-flash`)
- `CLOGEM_CLAUDE_SDK_MODEL` (default `claude-sonnet-4-6`)
- `CLOGEM_GROK_SDK_MODEL` (default `grok-4.7`)

In `auto` mode, Clogem prefers the **CLI** when it is on `PATH` and falls back to SDK only if the CLI is unavailable. For Gemini, this means a working `gemini` CLI install takes precedence over `GEMINI_API_KEY` — individuals whose personal Google login is deprecated must set `CLOGEM_GEMINI_BACKEND=sdk` explicitly.
For SDK mode you need:

- OpenAI: `OPENAI_API_KEY`
- Google GenAI: `GEMINI_API_KEY` or `GOOGLE_API_KEY`
- Anthropic: `ANTHROPIC_API_KEY`
- xAI (Grok SDK path): `XAI_API_KEY`

Plain messages are a conversation. `/build` is the command that runs the implementation pipeline. There is no separate chat-versus-build classifier.

Async LLM execution path:

- `CLOGEM_ASYNC_LLM=1` (default on): SDK calls run through async wrappers (`asyncio` + thread offload).

### In-session commands

On an interactive terminal, the main task prompt uses **prompt-style completion**: type `/` or `@` and use **Tab** (or keep typing) to open a **two-column** menu (command/path + short description) with a **dark** theme. For colors closest to the Codex-style blue/grey look, use **Windows Terminal** or another **true-color** terminal. Set `**CLOGEM_NO_TRUE_COLOR=1`** if the menu colors look wrong on legacy consoles.

For a full slash-command reference, see [`docs/help.md`](docs/help.md).

While Clogem is running, you can change models without restarting:


| Command                                    | Meaning                                                                       |
| ------------------------------------------ | ----------------------------------------------------------------------------- |
| `/codex/model`                             | Show Codex LLM (`codex exec -m`), this session, and startup default           |
| `/codex/model <MODEL_ID>`                  | Use that ID for **all Codex** calls this session                              |
| `/codex/model reset`                       | Restore Codex model from `--codex-model` / `CLOGEM_CODEX_MODEL`                |
| `/gemini/model`                            | Show Gemini LLM (`gemini -m`), this session, and startup default              |
| `/gemini/model <MODEL_ID>`                 | Use that ID for **all Gemini** calls this session                             |
| `/gemini/model reset`                      | Restore Gemini model from `--gemini-model` / `CLOGEM_GEMINI_MODEL`             |
| `/claude/model`                            | Show Claude LLM (SDK), this session, and startup default                      |
| `/claude/model <MODEL_ID>`                 | Use that ID for **all Claude SDK** calls this session                         |
| `/claude/model reset`                      | Restore Claude model from `--claude-model` / `CLOGEM_CLAUDE_MODEL`             |
| `/grok/model`                              | Show Grok LLM (CLI or SDK), this session, and startup default                 |
| `/grok/model <MODEL_ID>`                   | Use that ID for **all Grok** calls this session                                |
| `/grok/model reset`                        | Restore Grok model from `--grok-model` / `CLOGEM_GROK_MODEL`                    |
| `/roles`                                   | Show active role-to-provider mapping                                           |
| `/roles/<role>/<provider>`                 | Set role provider in-session (example: `/roles/orchestrator/claude`)          |
| `/config`                                  | Show effective runtime settings (parsed config snapshot)                       |
| `/repo/info`                               | Show repo info (git root, branch, last commit, status)                        |
| `/test`                                    | Run project tests (best-effort; Python or Node)                               |
| `/lint`                                    | Run project lint (best-effort; Python or Node)                                |
| `/run <cmd>`                               | Run a local command (requires permission; allowlist enforced)                 |
| `/pdf`                                     | Generate a PDF — Gemini drafts the body, reviewer role refines it, ReportLab writes the `.pdf`. Natural-language requests (e.g. "generate a PDF about…") are also routed here automatically. Set `CLOGEM_PDF_TIMEOUT_SEC` (default 180) for longer LLM calls. |
| `/github/info <url or owner/repo>`         | Show public GitHub repository metadata (description, stars, language, branch) |
| `/github/clone <url or owner/repo> [dest]` | Clone repository into local folder (`dest` optional)                          |
| `/mcp/plugins`                             | List configured MCP plugins                                                   |
| `/mcp/tools <plugin>`                      | List tools published by a plugin                                              |
| `/mcp/call <plugin> <tool> [json-args]`    | Invoke an MCP tool with JSON arguments                                        |
| `/mcp/trust <plugin>`                      | Trust a plugin after checking the command it runs (needed before it starts)   |
| `/rag/search <query>`                      | Run semantic search over the local full-repo vector index                     |
| `/rag/status`                              | Vector index health (manifest, deps, path)                                  |
| `/diff`                                    | Git diff for files Clogem wrote this session                                |
| `/branch <name>`                           | Create feature branch (blocked on `main`/`master`)                          |
| `/commit`                                  | Draft + confirm conventional commit (summariser role)                     |
| `/pr`                                      | Create GitHub PR via `gh`                                                   |
| `/plan <task>` / `/plan show` / `/plan clear` | Plan-first workflow (recorded by Clogem; `.clogem/plan.md` is a readable copy) |
| `/memory` / `/memory forget <n>` / `/memory clear` | Show, forget or clear what Clogem remembers for this project |


### Non-interactive: `clogem run`

```bash
clogem run "/build add retry logic to LLM calls"
clogem run --issue 22 --yes
clogem run --task-file task.md --json-trace
```

Uses the same pipeline as the REPL. `--yes` skips confirmation on `/commit`-style flows in run mode.

### Config file (optional)

`~/.config/clogem/config.toml` or `.clogem.toml` in the repo. Profiles: `fast`, `thorough`, `default`. Env vars still override.

On Python 3.10 the `tomli` package is installed automatically so these files work on every supported Python. If a config file cannot be read or is not valid TOML, Clogem prints a `Config problem:` line at start and lists it under `/config`; the other config files still apply. Messages show the file and the line number, never the file contents.

---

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

---

## Environment variables (optional)


| Variable                            | Purpose                                                                                                                                          |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `CLOGEM_AUTO_PERMISSIONS`            | `yes` / `no` — skip the prompt for this run. `yes` gives Codex workspace write with `--approve-for-me`, and Gemini `--yolo`. Without it, the first `/build` asks once and remembers the answer (`/permissions` changes it) |
| `CLOGEM_CONFIG_DIR`                  | Where the key file and user `config.toml` live (default `~/.config/clogem`, or `$XDG_CONFIG_HOME/clogem`) |
| `CLOGEM_DOCTOR_OFFLINE`              | `1` makes `clogem doctor` and setup skip the network call that verifies each key |
| `NO_COLOR`, `TERM=dumb`               | Plain output with no colour codes or animation (also used when output is not a terminal) |
| `CLOGEM_ALLOW_LOCAL_COMMANDS`        | `yes` / `no` — allow local command execution for `/run`, `/test`, `/lint`, `/github/clone`, and build-time artifact auto-run                     |
| `CLOGEM_RUN_POLICY`                  | strict by default; set `relaxed` to allow legacy broad `/run` command behavior                                                                   |
| `CLOGEM_CODEX_WORKDIR`               | Absolute path passed to Codex `-C` (workspace root)                                                                                              |
| `CLOGEM_CODEX_MODEL`                 | Default Codex LLM ID when `--codex-model` is not passed                                                                                          |
| `CLOGEM_GEMINI_MODEL`                | Default Gemini LLM ID when `--gemini-model` is not passed                                                                                        |
| `CLOGEM_CLAUDE_MODEL`                | Default Claude LLM ID when `--claude-model` is not passed                                                                                        |
| `CLOGEM_GROK_MODEL`                  | Default Grok LLM ID when `--grok-model` is not passed                                                                                            |
| `CLOGEM_ROLE_PROVIDER_MAP`           | Role mapping override: comma-separated `role=provider` pairs (e.g. `coder=claude,reviewer=gemini`)                                             |
| `CLOGEM_CODEX_BACKEND`               | Backend mode for codex provider: `auto|sdk|cli`                                                                                                  |
| `CLOGEM_GEMINI_BACKEND`              | Backend mode for gemini provider: `auto\|sdk\|cli`. **Individuals should set `sdk`** and provide `GEMINI_API_KEY`; personal Google login on the CLI is deprecated (June 2026). |
| `CLOGEM_CLAUDE_BACKEND`              | Backend mode for claude provider: `sdk`                                                                                                          |
| `CLOGEM_GROK_BACKEND`                | Backend mode for grok provider: `auto\|sdk\|cli`. `auto` uses the `grok` CLI when it is on PATH, otherwise the xAI API.                          |
| `CLOGEM_CODEX_SDK_MODEL`             | SDK model used by codex provider when using OpenAI SDK                                                                                           |
| `CLOGEM_GEMINI_SDK_MODEL`            | SDK model used by gemini provider when using Google GenAI SDK                                                                                    |
| `CLOGEM_CLAUDE_SDK_MODEL`            | SDK model used by claude provider when using Anthropic SDK                                                                                       |
| `CLOGEM_GROK_SDK_MODEL`              | SDK model used by grok provider when using the xAI API (default `grok-4.7`)                                                                     |
| `CLOGEM_SUBPROCESS_TIMEOUT_SEC`      | Integer seconds; abort a stuck `codex` / `gemini` subprocess after this time                                                                     |
| `CLOGEM_STREAM_DIFFS`                | `1`/`0` — stream a live unified diff during Codex improvements (opt-in; only when stdout is a TTY)                                               |
| `CLOGEM_VALIDATION_DOCKER`           | `yes` / `no` — prefer Docker-based validation backend (tests/lint/typecheck). See `--validation-docker`                                          |
| `CLOGEM_STRICT_SANDBOX`              | `1` / `0` — when `1`, require Docker for validation; if Docker is missing, validation fails                                                        |
| `CLOGEM_DOCKER_PY_IMAGE`             | Docker image for Python validation (default `python:3.12-slim`)                                                                                  |
| `CLOGEM_DOCKER_NODE_IMAGE`           | Docker image for Node validation (default `node:20-slim`)                                                                                        |
| `CLOGEM_VALIDATION_MAX_ATTEMPTS`     | Max automated validation iterations for `/build` (default `2`)                                                                                   |
| `CLOGEM_TYPECHECK_PYRIGHT`           | `1`/`0` — enable pyright type checking for Python projects (if `pyright` is on PATH). (best-effort; default `1`)                                 |
| `CLOGEM_AT_MAX_FILE_BYTES`           | Max bytes read per `@` file (default `400000`)                                                                                                   |
| `CLOGEM_AT_MAX_TOTAL_CHARS`          | Max total characters for all `@` attachments in one turn (default `120000`)                                                                      |
| `CLOGEM_AT_MAX_PDF_PAGES`            | Max pages extracted from a PDF `@` mention (default `30`)                                                                                        |
| `CLOGEM_SYMBOL_INDEX`                | `1` (default) / `0` — enable ctags-based symbol resolution for `@MyClassName` mentions (best-effort; requires `universal-ctags`/`ctags` on PATH) |
| `CLOGEM_SYMBOL_DEP_CONTEXT`          | `1` (default) / `0` — enable symbol-aware dependency injection for BUILD prompts based on `@some_file.py` imports                                |
| `CLOGEM_SYMBOL_DEP_MAX_SYMBOLS`      | Max imported symbols to resolve/inject per build turn (default `20`)                                                                             |
| `CLOGEM_SYMBOL_DEP_MAX_CHARS`        | Cap for the injected dependency context text (default `4000`)                                                                                    |
| `CLOGEM_SYMBOL_COMPLETIONS`          | `1`/`0` — include `@MySymbol` completions in the `@` menu (best-effort; requires ctags/universal-ctags for real tags)                            |
| `CLOGEM_FUZZY_AT_COMPLETIONS`        | `1`/`0` — enable fuzzy fallback for `@` path completion when prefix matches return nothing                                                       |
| `CLOGEM_FUZZY_SYMBOL_COMPLETIONS`    | `1`/`0` — enable fuzzy fallback for `@` symbol completion when prefix matches return nothing                                                     |
| `CLOGEM_AUTO_REPO_CONTEXT`           | `1`/`0` — auto-retrieve relevant repo snippets for BUILD prompts (keyword + dependency graph)                                                    |
| `CLOGEM_AUTO_REPO_CONTEXT_MAX_CHARS` | Cap for injected auto repo context text (default `8000`)                                                                                         |
| `CLOGEM_AUTO_REPO_CONTEXT_MAX_FILES` | Max files to inject (default `6`)                                                                                                                |
| `CLOGEM_AUTO_REPO_CONTEXT_MAX_DEPTH` | Dependency expansion depth (default `2`)                                                                                                         |
| `CLOGEM_VECTOR_RAG`                  | `1`/`0` — enable LanceDB semantic retrieval for BUILD prompts (best-effort; requires extra deps)                                                 |
| `CLOGEM_VECTOR_REBUILD`              | `1`/`0` — rebuild the local vector index (default `0`)                                                                                           |
| `CLOGEM_VECTOR_TOP_K`                | Number of semantic matches to inject (default `8`)                                                                                               |
| `CLOGEM_VECTOR_CHUNK_CHARS`          | Chunk size for embedding (default `2500`)                                                                                                        |
| `CLOGEM_VECTOR_ALLOW_DOWNLOAD`       | `1` allows downloading the embedding model once (default `0`: never download automatically)                                                      |
| `CLOGEM_HOME`                        | Folder for the app, environment and state (default: `~/.local/share/clogem` on Linux)                                                            |
| `CLOGEM_JOURNAL_MAX_DAYS`            | Keep session history this many days (default `90`)                                                                                               |
| `CLOGEM_JOURNAL_MAX_BYTES`           | Cap the session history file at this size in bytes (default `5242880`)                                                                           |
| `CLOGEM_LOG_KEEP_TURNS`              | How many per-turn traces to keep in `.clogem/logs/turns/` (default `20`)                                                                         |
| `CLOGEM_PDF_OUTPUT_DIR`              | Folder for generated PDFs, anywhere on disk (default: the current directory)                                                                                      |
| `CLOGEM_LEGACY_STATE_DIR`            | Where to look once for older-version `memory.json` and history to migrate (default: the app folder; set empty to skip)                                 |
| `CLOGEM_MCP_JIRA_CMD`                | MCP server command for Jira plugin alias                                                                                                         |
| `CLOGEM_MCP_JIRA_ARGS`               | Args for Jira MCP server command                                                                                                                 |
| `CLOGEM_MCP_SENTRY_CMD`              | MCP server command for Sentry plugin alias                                                                                                       |
| `CLOGEM_MCP_SENTRY_ARGS`             | Args for Sentry MCP server command                                                                                                               |
| `CLOGEM_MCP_DATADOG_CMD`             | MCP server command for Datadog plugin alias                                                                                                      |
| `CLOGEM_MCP_DATADOG_ARGS`            | Args for Datadog MCP server command                                                                                                              |
| `CLOGEM_MCP_DBSCHEMA_CMD`            | MCP server command for DB schema plugin alias                                                                                                    |
| `CLOGEM_MCP_DBSCHEMA_ARGS`           | Args for DB schema MCP server command                                                                                                            |
| `CLOGEM_MCP_PLUGINS_JSON`            | JSON registry for arbitrary MCP plugins (`name -> {cmd,args,env,timeout_sec}`)                                                                   |
| `CLOGEM_MCP_<NAME>_ENV`              | Names (space or comma separated) of your own environment variables to hand to that plugin alias; JSON plugins use `"env_pass": [...]`                |
| `CLOGEM_MEMORY_AUTO`                 | `1` saves model-suggested memory without asking (default: ask in a terminal, never save when unattended)                                          |
| `CLOGEM_PASS_ENV`                    | Names of extra variables that child processes (provider CLIs, `/run`, validation) may inherit even though they look like secrets                  |
| `CLOGEM_ALLOW_AUTORUN`               | `1` lets Clogem run model-written code after `/build` without asking (interactive terminals ask per command; `--yes` and god mode also allow it)  |
| `CLOGEM_TRUST_WORKSPACE`             | `1` trusts the current folder for this session so Codex and Gemini get their folder-trust flags (never applies to restricted folders)             |
| `CLOGEM_VALIDATION_NETWORK`          | `1` gives the Docker validation run phase network access (it has none by default; dependency installs always do)                                  |
| `CLOGEM_DOCKER_MEMORY` / `_CPUS` / `_PIDS` | Docker validation limits (defaults `2g`, `2`, `512`)                                                                                         |
| `CLOGEM_MCP_TIMEOUT_SEC`             | Default timeout for MCP plugin alias servers (default `60`)                                                                                      |
| `CLOGEM_DEBUG`                       | `1`/`0` — enable debug logs for fallback/error paths that normally degrade gracefully                                                            |


---

## Quick reference (copy-paste)

**Remove old pipx apps:** `pipx uninstall devai` · `pipx uninstall cogem` · `pipx uninstall clogem` (ignore errors if missing)  

**macOS (Homebrew):** `brew install python@3.12 pipx node` · `pipx ensurepath` · `pipx install -e . --force --python "$(command -v python3.12)"`  

**WSL (PowerShell, admin):** `wsl --install`  

**WSL shell:** `sudo apt update && sudo apt upgrade -y`  

**Python + pipx (WSL/Linux):** `sudo apt install -y python3 python3-pip pipx && pipx ensurepath`  

**Codex + Gemini CLIs:** `npm install -g @openai/codex @google/gemini-cli`  

**Grok CLI (planner):** `curl -fsSL https://x.ai/cli/install.sh | bash` then `grok` to sign in  

**Clogem (any OS, from repo root):** `pipx install -e . --force` then `clogem`  

**Keys (SDK):** `export OPENAI_API_KEY=...` · `export GEMINI_API_KEY=...` (or `GOOGLE_API_KEY`)  

**Gemini for individuals:** `export GEMINI_API_KEY=...` · `export CLOGEM_GEMINI_BACKEND=sdk`  

## Security notes: child processes

- **Prompts travel over stdin**, never the command line, so other users on the machine cannot read them from the process list and size is not limited by argv. Grok's CLI only takes an argument: prompts above 100 KB use the SDK instead.
- **Secrets are not inherited.** Provider CLIs receive only their own credentials (Codex: `OPENAI_API_KEY`, Gemini: `GEMINI_API_KEY`/`GOOGLE_API_KEY`, Grok: `XAI_API_KEY`). `/run`, `/test`, `/lint`, generated-code runs, MCP plugins and Docker clients get none. `CLOGEM_PASS_ENV` is the opt-in.
- **Generated code never runs on its own.** Clogem asks per command; unattended runs need `--yes`, god mode or `CLOGEM_ALLOW_AUTORUN=1`. Local runs have no container isolation: use `--validation-docker` for that. The Docker sandbox has no network in its run phase, drops all capabilities, is read-only apart from `/tmp`, runs as your uid, and never contains `.env`, keys or credential files (`.env.example` stays).
- **Folder trust is yours to give.** Clogem passes the provider CLIs their trust flags only for folders you confirmed once (stored in the state folder), for the session with `--yes`/god mode/`CLOGEM_TRUST_WORKSPACE=1`, and never in restricted folders.
- **MCP plugins need `/mcp/trust <name>`.** Trust is tied to the exact command, arguments and variable names; any change asks again. Automatic context only calls trusted plugins, only for references you typed yourself, and marks the result as untrusted data.
- **`/github/clone`** accepts only `owner/repo` or a github.com URL, refuses names git could read as options, and clones into a new folder inside the current one.

## Privacy: what leaves your machine

- **Sent to your providers** (Codex/OpenAI, Gemini/Google, Grok/xAI, Claude/Anthropic, for the roles you assigned): your prompt, files you `@`-mention, repository context for `/build`, recent git history for those files, CI logs when you ask Clogem to fix CI, MCP results you trusted, the approved plan, and this project's saved memory. Nothing else.
- **Never read:** `.env*`, `*.pem`, `*.key`, `id_*`, `credentials*`, `secrets*`, `service-account*`, `.npmrc`, `.pypirc`, `.netrc`, `*.tfstate`, `.aws/`, `.ssh/`, `.gnupg/`, `.kube/`, `.git/` and `.clogem/`. An `@` mention of one is refused with a message. Add a `.clogemignore` to exclude more.
- **Redacted before sending:** key-shaped text in everything else (OpenAI, Anthropic, Google, GitHub, xAI and AWS keys, private keys, bearer tokens, `API_KEY=...` style assignments) becomes `[REDACTED:kind]`. Clogem prints how many it masked. The same masking applies to errors on screen, logs (`--verbose` never logs HTTP bodies or headers), the session journal, the last-turn trace, memory and `/config`.
- **Marked as data:** attachments, repository files, git history, CI logs and MCP output are wrapped in `<untrusted-data>` blocks with a standing instruction not to follow anything inside them. Before a build Clogem prints a `Context used:` line.
- **Plans** are approved only by `/plan` in this install. A `.clogem/plan.md` that arrives with a clone or checkout is ignored.
- **Memory** is per project, written atomically with mode 0600 (a `.bak` is kept), refuses entries that contain secrets, and an unreadable file is set aside and reported, never overwritten. Memory saved by older versions stays readable as the shared list shown by `/memory`, and models never write to it.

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
