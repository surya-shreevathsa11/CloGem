# Contributing to Clogem

Thank you for helping. This page covers building, testing and sending a change.

## Set up

```bash
git clone https://github.com/surya-shreevathsa11/CloGem.git
cd CloGem/npm-cli
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

You need Python 3.10+ and Node.js 20+. The `web/` folder is a submodule of a private repository and stays empty for you; nothing in the CLI needs it.

## Run the checks

```bash
python -m pytest -q                   # Python tests (about 1.5 minutes)
npm test                              # launcher tests
python scripts/smoke_install.py       # packs the tarball and installs it into a throwaway home (about a minute)
```

CI runs the same checks on Linux and macOS for every pull request. The test suite is isolated: it uses temporary folders for Clogem's data and settings and fails if it leaves files in the repository, so run it freely.

## Sending a change

1. Open or pick an issue first, so the reason for the change is written down.
2. Branch from `prod` (the default branch): `feat/<summary>`, `fix/<summary>` or `chore/<summary>`.
3. Write the test first, then the change. Every bug fix needs a regression test.
4. Keep commits small and name the issue in the body: `Closes #123` or `Refs #123`.
5. Open a pull request into `prod` and describe what changed, why, and how you checked it.

Behavior that the CLI shares with the website must change in both places; see [`npm-cli/docs/same-product.md`](npm-cli/docs/same-product.md).

## Reporting a security problem

Please do not describe a vulnerability in a public issue. Open an issue titled "Security contact request" with no details, and the maintainer will arrange a private way to receive the report.

## Releases

Maintainers follow [`npm-cli/docs/releasing.md`](npm-cli/docs/releasing.md).
