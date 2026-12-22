# Install, first start and update

The full detail behind the short install guide in the README.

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

## Updating the tool

After `git pull`, reinstall the pipx app from the repo root (same as [Part E — step 4](developer-setup.md#part-e--this-project-clogem)):

```bash
pipx install -e . --force
```

## The npm install-scripts notice

**About an npm notice.** Recent npm versions (11.x) print `install-scripts ... not yet covered by allowScripts` for `@shywolf/clogem`. It is harmless today: the install script only **copies** your old memory and history files when you upgrade from 0.1.9 and never deletes or downloads anything. To silence it, run `npm config set allow-scripts=@shywolf/clogem --location=user`, or install with `npm install -g --allow-scripts=@shywolf/clogem @shywolf/clogem`. A future npm may skip install scripts unless you allow them; if you are upgrading from 0.1.9, allow it first (or copy the two files by hand, see below).
