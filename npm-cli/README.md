# Clogem

Clogem is a command-line coding assistant that makes several AI models check each other's work. **Codex drafts** the code, **Gemini reviews** it independently, **Grok plans** (optional), and **Claude** can be added for any role. Before anything is written, Clogem runs your tests and linters, shows you a diff, and asks about risky files.

You describe a task in a terminal, in your own project folder, and Clogem writes the change, reviews it, tests it and shows you what happened.

```text
clogem            # start a session in your project folder
/build add a login form with email validation
```

## Requirements

- **Linux, macOS, or Windows through WSL.** Native Windows is not supported. On Windows, run `wsl --install` in PowerShell, then follow the Linux steps inside the WSL (Ubuntu) terminal.
- **Node.js 20 or newer.** `node --version` tells you. If it is older, install a current one with [nvm](https://github.com/nvm-sh/nvm).
- **Python 3.10 or newer** with the `venv` module. Clogem offers to install it for you, and shows the exact command first.
- **An account or API key for at least one provider.** Codex needs a ChatGPT login or an `OPENAI_API_KEY`; Gemini works best with a `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey).

## Install

```bash
npm install -g @shywolf/clogem
clogem
```

The first run installs Clogem's own private Python environment (about a minute and 200 MB, once, with a progress line for each step), then starts **setup**:

- choose **Quick setup** (the default): it installs Codex, asks for your Gemini key (typed hidden, stored in a private file), and ends by checking that each provider really works;
- or choose **Skip for now** and run `clogem setup` later.

Nothing is installed with `sudo` or a package manager without showing you the exact command and asking first.

**About an npm notice.** Recent npm versions (11.x) print `install-scripts ... not yet covered by allowScripts` for `@shywolf/clogem`. It is harmless today: the install script only **copies** your old memory and history files when you upgrade from 0.1.9 and never deletes or downloads anything. To silence it, run `npm config set allow-scripts=@shywolf/clogem --location=user`, or install with `npm install -g --allow-scripts=@shywolf/clogem @shywolf/clogem`. A future npm may skip install scripts unless you allow them; if you are upgrading from 0.1.9, allow it first (or copy the two files by hand, see below).

## Your first five minutes

1. **Set up and check.** Run `clogem setup`, then `clogem doctor`. Doctor lists what works and prints the exact fix for anything that does not.
2. **Open your project.** `cd` into a folder (a git repository is best) and run `clogem`.
3. **Ask for a change.** Type `/build` followed by what you want, for example `/build add a --verbose flag to cli.py`. Mention files with `@`, like `/build fix the bug in @src/app.py`.
4. **Review.** Clogem shows the diff. Files that can change how your project builds or runs (`.github/`, `.env*`, lockfiles, `package.json` scripts, and similar) are always asked about.
5. **Chat or plan first.** A message without `/build` is a conversation. `/plan <task>` writes a plan that the next `/build` follows.

The first `/build` also asks once whether Codex and Gemini may approve their own tool calls, and remembers the answer (`/permissions` shows or changes it).

## Commands you will use

| In your terminal | What it does |
|---|---|
| `clogem` | Start a session |
| `clogem setup` | Install provider tools, save keys privately, check each provider |
| `clogem key gemini` | Add or replace a key (`openai`, `claude`, `grok` work too) |
| `clogem doctor` | Say what works and the exact fix for what does not |
| `clogem update` | Update to the newest version (`--check` only reports) |
| `clogem install vector` / `visual` | Add vector search or visual review |
| `clogem uninstall` | Remove the app (`--purge` also removes your memory and keys) |
| `clogem run "task"` | Run one task without the interactive prompt |

| In a session | What it does |
|---|---|
| `/build <task>` | Draft, review, test and write the change |
| `/plan <task>` | Write a plan the next build follows |
| `/ask <question>`, `/research <question>` | Answer without writing files |
| `/test`, `/lint`, `/run <command>` | Run your tests, linters or a command (asks first) |
| `/memory`, `/permissions`, `/config` | See what Clogem remembers, what you allowed, and the settings in effect |
| `/branch`, `/commit`, `/pr`, `/diff` | Git helpers |
| `/exit` | Leave the session |

Every command and option is listed in the [command reference](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/commands.md).

## Staying safe

- **One workspace per session.** Clogem works inside your project folder. Your home folder, `/` and system folders are chat-only: nothing is scanned or written there.
- **You approve risky writes.** Build files, CI files, secrets files and lockfiles are asked about every time, and never written without a terminal.
- **Secrets stay local.** `.env*`, keys and credential files are never read; key-shaped text in other files is redacted before anything is sent to a provider; provider tools never inherit your other API keys.
- **Nothing runs on its own.** Code Clogem writes, MCP plugins and folder trust all need your yes first, and the validation sandbox can run in Docker with no network (`--validation-docker`).
- **Memory is per project** and Clogem asks before saving anything a model suggests.

The details, including exactly what is sent to which provider, are in [Safety, privacy and where your data lives](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/safety-and-data.md).

## Update and uninstall

```bash
clogem update          # prints "Already on x.y.z." when you are current; otherwise old -> new, then rebuilds
clogem update --check  # only report: exit 0 current, 1 update available, 2 could not check
clogem uninstall       # removes the app and keeps your memory, history, settings and keys
clogem uninstall --purge   # removes those as well, after listing exactly what will be deleted
npm uninstall -g @shywolf/clogem   # the last step, to remove the command itself
```

A running session keeps working while you update, and killing an update at any point leaves the previous install usable. Clogem tells you once a day, on a terminal, when a newer version exists (turn that off with `CLOGEM_NO_UPDATE_CHECK=1`).

**Upgrading from 0.1.9:** that version's `clogem update` deletes the folder where it kept your memory and history. The new package saves both files into the state folder first, so the upgrade is safe. If you run npm with scripts turned off (`ignore-scripts=true`) or a future npm that needs scripts allowed, copy `~/.local/share/clogem/app/memory.json` and `~/.local/share/clogem/app/.clogem/session-history.jsonl` into `~/.local/share/clogem/state/` before updating. See the [install and update guide](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/install-and-update.md).

## When something does not work

Run `clogem doctor`. Every problem line ends with the command that fixes it.

| You see | Run |
|---|---|
| `codex is not set up` when you start | `clogem setup`, or `clogem key openai` |
| A provider is installed but not signed in | `codex login` (or the provider's own sign-in) |
| `key rejected` | `clogem key <provider>` |
| `installed but too old` | `npm install -g @openai/codex@latest` |
| The first start fails to install | Read the log it names, then run `clogem` again; for a proxy set `HTTPS_PROXY`, for a private index set `PIP_INDEX_URL` |
| `EACCES` when updating | Let `clogem update` install into `~/.local`, or use [nvm](https://github.com/nvm-sh/nvm) so npm never needs `sudo` |
| Vector search or visual review is missing after an update | `clogem install vector` or `clogem install visual` |

More in the [troubleshooting guide](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/troubleshooting.md).

## Documentation

- [How Clogem works](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/how-it-works.md): roles, providers and why use it over the plain CLIs
- [Using Clogem](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/usage.md): the everyday workflow
- [Configuration](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/configuration.md): models, roles, backends and every environment variable
- [Features](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/features.md): validation, `@` mentions, frontend rules, MCP plugins and vector search
- [Provider CLIs](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/providers.md) and the [macOS and WSL guides](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/platform-guides.md)
- [Developer setup](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/developer-setup.md) and [releasing](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/releasing.md) for people working on Clogem itself
- [Everything, indexed](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/docs/README.md)

Found a bug or want a feature? [Open an issue](https://github.com/surya-shreevathsa11/CloGem/issues).

## License

[MIT](https://github.com/surya-shreevathsa11/CloGem/blob/prod/npm-cli/LICENSE)
