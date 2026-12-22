<h1 align="center">Clogem</h1>

<p align="center">
  A command-line coding assistant that makes AI models check each other's work.<br>
  <b>Codex drafts. Gemini reviews. Grok plans. Your tests decide.</b>
</p>

<p align="center">
  <a href="https://github.com/surya-shreevathsa11/CloGem/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/surya-shreevathsa11/CloGem/actions/workflows/ci.yml/badge.svg?branch=prod"></a>
  <a href="https://www.npmjs.com/package/@shywolf/clogem"><img alt="npm" src="https://img.shields.io/npm/v/@shywolf/clogem"></a>
  <img alt="Node 20+" src="https://img.shields.io/badge/node-20%2B-brightgreen">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

---

Most AI coding tools let one model write code and hope it is right. Clogem splits the job the way a good team does: one model drafts the change, a **different** model reviews it without having seen the draft being written, your own tests and linters run on the result, and only then do you see a diff and decide.

```text
$ cd my-project
$ clogem
> /build add a --verbose flag to cli.py and cover it with a test

  Planner   writes a short plan
  Coder     drafts the change (Codex)
  Reviewer  reviews it independently (Gemini)
  Validate  runs your tests and linters, fixes what fails
  You       see the diff and approve the files that matter
```

## Install

You need **Node.js 20+** and **Python 3.10+** on Linux, macOS, or Windows through [WSL](https://learn.microsoft.com/windows/wsl/install).

```bash
npm install -g @shywolf/clogem
clogem
```

The first start installs Clogem's private Python environment (about a minute, once) and walks you through setup: provider tools, API keys stored privately, and a check that each provider really works. If anything is wrong later, `clogem doctor` says what and how to fix it.

**Full install guide, commands and troubleshooting:** [`npm-cli/README.md`](npm-cli/README.md)

## What you get

| | |
|---|---|
| **Independent review** | By default the model that writes the code (Codex) is not the one that reviews it (Gemini). Roles (orchestrator, planner, coder, reviewer, summariser) can each be mapped to Codex, Gemini, Grok or Claude. |
| **Validation loop** | Tests, lint and type checks run on the draft, in a copy of your project (optionally in Docker with no network), and failures go back to the coder. |
| **Safe by default** | One workspace per session, approval for risky files (`.github/`, lockfiles, build scripts), secrets never read or sent, and nothing runs without your yes. |
| **Knows your repo** | `@file` mentions, repository context, optional vector search, MCP plugins, and per-project memory you can inspect and clear. |
| **Easy to live with** | Atomic updates that never break a running session, `clogem uninstall`, and a doctor command that prints the exact fix for each problem. |

## How the roles fit together

| Role | Default | Does |
|---|---|---|
| Orchestrator, coder | Codex | Routes your request and writes the code |
| Reviewer, summariser | Gemini | Reviews independently and explains what changed |
| Planner | Grok (falls back to Codex) | Writes the plan for larger tasks |
| Claude | optional | Can take any role with an Anthropic API key |

## This repository

```text
CloGem/
├── npm-cli/        the product: the Python app, the npm launcher, tests and documentation
│   ├── clogem/     the Python application (CLI, providers, safety checks, setup, doctor)
│   ├── npm/        the launcher that installs and updates the app (bin/, lib/, scripts/)
│   ├── docs/       user and developer documentation (start at docs/README.md)
│   ├── tests/      Python and Node tests, plus the install smoke test
│   └── scripts/    release and maintenance scripts
├── .github/        CI, the tag-driven release workflow, issue and pull request templates
├── web/            the website, a git submodule of a separate private repository
├── CONTRIBUTING.md how to build, test and propose a change
└── LICENSE         MIT
```

The CLI in `npm-cli/` and the website in `web/` are one product, so behavior that both share is listed in [`npm-cli/docs/same-product.md`](npm-cli/docs/same-product.md). You do not need `web/` to build or test the CLI.

## Documentation

- [Install, update and uninstall](npm-cli/docs/install-and-update.md)
- [Everyday usage](npm-cli/docs/usage.md) and the [command reference](npm-cli/docs/commands.md)
- [Configuration and environment variables](npm-cli/docs/configuration.md)
- [Safety, privacy and where your data lives](npm-cli/docs/safety-and-data.md)
- [Everything, indexed](npm-cli/docs/README.md)

## Contributing

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run the tests and what a good pull request looks like. Maintainers publish releases by following [`npm-cli/docs/releasing.md`](npm-cli/docs/releasing.md).

## License

[MIT](LICENSE)
