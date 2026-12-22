# Safety, privacy and where your data lives

Workspace rules, file write safety, what leaves your machine, and the security notes for child processes.

---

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
