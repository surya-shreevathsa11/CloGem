#!/usr/bin/env python3
"""Pack the npm package, install it into a clean throwaway HOME and prefix, and run the real commands.

Used by CI (Linux and macOS) and by tests/test_smoke_install.py. It never touches your real HOME,
config folder or npm prefix, and it never reaches the network except to build the first-run venv.

    python scripts/smoke_install.py            # from npm-cli/

Exit code 0 when every step passes.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]

REQUIRED = [
    "package.json", "README.md", "LICENSE", "CHANGELOG.md", "constraints.txt", "pyproject.toml",
    "npm/bin/clogem.js", "npm/lib/install.js", "npm/lib/update.js", "npm/lib/uninstall.js",
    "npm/lib/platform.js", "npm/lib/hosttools.js", "npm/lib/legacy.js", "npm/scripts/postinstall.js",
    "clogem/cli.py", "clogem/ai/CODEX.md", "clogem/ai/GEMINI.md", "clogem/ai/FRONTEND.md",
    "clogem/data/host_tools.json", "clogem/data/launcher_commands.json", "docs/help.md", "docs/commands.md",
]
FORBIDDEN_PREFIXES = ("tests/", ".github/", "scripts/", ".claude/", ".clogem/", "web/")
FORBIDDEN_NAMES = ("personal-npm-release.md", "memory.json", ".env", "AGENTS.md", "CLAUDE.md")


class Smoke:
    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="clogem-smoke-"))
        self.home = self.root / "home"
        self.prefix = self.root / "prefix"
        self.stubs = self.root / "stubs"
        for d in (self.home, self.prefix, self.stubs):
            d.mkdir()
        self.failures: list[str] = []
        self._stub_providers()
        self.env = os.environ.copy()
        for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY",
                  "CLOGEM_AUTO_PERMISSIONS", "CLOGEM_GOD_MODE", "XDG_CONFIG_HOME", "CLOGEM_HOME"):
            self.env.pop(k, None)
        self.env.update(
            HOME=str(self.home), npm_config_prefix=str(self.prefix), CLOGEM_CONFIG_DIR=str(self.home / "cfg"),
            CLOGEM_HOME=str(self.home / "data"), CLOGEM_DOCTOR_OFFLINE="1", CLOGEM_NO_UPDATE_CHECK="1",
            PATH=os.pathsep.join([str(self.stubs), str(self.prefix / "bin"), self.env.get("PATH", "")]),
            GEMINI_API_KEY="AIza" + "s" * 35, OPENAI_API_KEY="sk-" + "s" * 40,
        )

    def _stub_providers(self) -> None:
        """Stand-ins for the provider CLIs so setup finds them installed and the check passes."""
        script = (
            "#!/bin/sh\n"
            'case "$*" in\n'
            '  *"--version"*) echo "1.0.0";;\n'
            '  *"exec --help"*) echo "--sandbox --approve-for-me --skip-git-repo-check";;\n'
            '  *"--help"*) echo "--skip-trust --yolo";;\n'
            '  *"login status"*) echo "Logged in";;\n'
            "esac\nexit 0\n"
        )
        for name in ("codex", "gemini", "claude", "grok"):
            f = self.stubs / name
            f.write_text(script)
            f.chmod(f.stat().st_mode | stat.S_IEXEC)

    def check(self, label: str, ok: bool, detail: str = "") -> None:
        print(f"  [{'ok  ' if ok else 'FAIL'}] {label}" + (f": {detail}" if detail and not ok else ""), flush=True)
        if not ok:
            self.failures.append(label)

    def run(self, args: list[str], timeout: int = 900, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(args, capture_output=True, text=True, env=self.env, cwd=str(cwd or self.home),
                              timeout=timeout, stdin=subprocess.DEVNULL)

    # ------------------------------------------------------------------ steps
    def pack(self) -> Path:
        out = subprocess.run(["npm", "pack", "--json", "--pack-destination", str(self.root)], capture_output=True,
                             text=True, cwd=str(PKG), env=self.env)
        self.check("npm pack succeeds", out.returncode == 0, out.stderr[-300:])
        info = json.loads(out.stdout)[0]
        names = {f["path"] for f in info["files"]}
        missing = [r for r in REQUIRED if r not in names]
        self.check("the tarball contains every required file", not missing, ", ".join(missing))
        bad = sorted(n for n in names if n.startswith(FORBIDDEN_PREFIXES) or Path(n).name in FORBIDDEN_NAMES or n.endswith(".pdf"))
        self.check("the tarball contains nothing it should not", not bad, ", ".join(bad[:5]))
        return self.root / info["filename"]

    def install(self, tarball: Path) -> None:
        out = self.run(["npm", "install", "-g", str(tarball)], timeout=300)
        self.check("npm install -g of the tarball", out.returncode == 0, out.stderr[-300:])

    def exercise(self) -> None:
        want = json.loads((PKG / "package.json").read_text())["version"]
        out = self.run(["clogem", "--version"])
        self.check("clogem --version before the app exists", out.returncode == 0 and f"clogem {want}" in out.stdout, out.stdout + out.stderr)
        self.check("nothing was installed by --version", not (self.home / "data").exists())

        out = self.run(["clogem", "--help"])
        self.check("clogem --help lists the commands", out.returncode == 0 and "clogem setup" in out.stdout and "clogem uninstall" in out.stdout, out.stdout[-200:])

        out = self.run(["clogem", "doctor", "--offline"])
        self.check("clogem doctor works before the app exists", out.returncode == 0 and "not installed yet" in out.stdout, out.stdout + out.stderr)

        out = self.run(["clogem", "update", "--check"], timeout=120)
        self.check("clogem update --check reports", out.returncode in (0, 1, 2) and "Installed:" in out.stdout and "Traceback" not in out.stderr, out.stdout + out.stderr)

        out = self.run(["clogem", "setup", "--yes"])  # the first run installs the app, then setup runs
        self.check("clogem setup --yes (first run installs the app)", out.returncode == 0 and "Setup finished" in out.stdout, (out.stdout + out.stderr)[-600:])
        key_file = self.home / "cfg" / "env"
        self.check("keys are in a private key file", key_file.is_file() and stat.S_IMODE(key_file.stat().st_mode) == 0o600)
        self.check("no shell file was touched", not any((self.home / n).exists() for n in (".zshrc", ".bashrc", ".bash_profile")))

        out = self.run(["clogem", "doctor", "--json", "--offline"])
        try:
            data = json.loads(out.stdout)
        except ValueError:
            data = {}
        self.check("clogem doctor --json is ready", out.returncode == 0 and data.get("ok") is True, out.stdout[-300:] + out.stderr[-300:])
        self.check("doctor never prints a key", "s" * 20 not in out.stdout)

        out = self.run(["clogem", "--version"])
        self.check("clogem --version after install reports Python and state", "python " in out.stdout and "state:" in out.stdout, out.stdout)

        out = self.run(["clogem", "uninstall", "--yes"])
        left = sorted(p.name for p in (self.home / "data").iterdir()) if (self.home / "data").exists() else []
        app_files = {"versions", "current", "installed-version", "sessions", "app", "venv"}
        self.check("clogem uninstall removes the app and leaves nothing but state", out.returncode == 0 and not (app_files & set(left)) and set(left) <= {"state"}, f"{out.stdout[-200:]} left={left}")
        self.check("uninstall keeps the keys", key_file.is_file())

    def finish(self) -> int:
        shutil.rmtree(self.root, ignore_errors=True)
        if self.failures:
            print(f"\n{len(self.failures)} step(s) failed: {', '.join(self.failures)}")
            return 1
        print("\nsmoke install passed")
        return 0


def main() -> int:
    smoke = Smoke()
    print(f"smoke install in {smoke.root}")
    try:
        tarball = smoke.pack()
        smoke.install(tarball)
        if not smoke.failures:
            smoke.exercise()
    except Exception as exc:  # noqa: BLE001 - report, then clean up
        smoke.failures.append(f"unexpected error: {exc}")
    return smoke.finish()


if __name__ == "__main__":
    sys.exit(main())
