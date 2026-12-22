# Developer setup (from a git clone)

For people working on Clogem itself, or installing from source with pipx.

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

## Full installation from a git clone (end-to-end)

Do these **in order** the first time you set up the machine.

1. **Remove legacy pipx installs** if you used older names — see [Uninstalling old packages](#uninstalling-old-packages-devai-cogem-and-clogem).
2. **Install Python 3.10+** and **pipx** — [macOS](platform-guides.md#macos-macos--macbook), [WSL / Linux](platform-guides.md#part-a--wsl-windows-subsystem-for-linux), or your OS package manager.
3. **Clone** this repository and `cd` into the project root.
4. **Install Clogem**: `pipx install -e . --force` (use `--python "$(command -v python3.12)"` on macOS if the default Python is too old).
5. **Install Codex + Gemini CLIs** globally with npm (see [Part B](platform-guides.md#part-b--nodejs-and-npm-for-codex--gemini-clis)).
6. **Install the Grok CLI** (planner). See [Grok CLI](providers.md#grok-cli-planner-role).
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

Then install the current package from a fresh clone (see [Full installation](#full-installation-from-a-git-clone-end-to-end)):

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

## Part E — This project (`clogem`)

You should already have followed [Full installation](#full-installation-from-a-git-clone-end-to-end) and [Uninstalling old packages](#uninstalling-old-packages-devai-cogem-and-clogem). This section is the short version.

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

Clogem keeps each project's memory in its state folder (see [Where Clogem keeps your data](safety-and-data.md#where-clogem-keeps-your-data)), not in your project.

### 4. Update after `git pull`

```bash
pipx install -e . --force
```
