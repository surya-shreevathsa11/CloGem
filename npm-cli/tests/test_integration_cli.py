from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def _write_fake_clis(bin_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)

    codex_py = bin_dir / "codex_fake.py"
    gemini_py = bin_dir / "gemini_fake.py"

    codex_py.write_text(
        "\n".join(
            [
                "import sys, os, json",
                "args = sys.argv[1:]",
                "_log = os.environ.get('CLOGEM_FAKE_ARGV_LOG')",
                "if _log:",
                "    open(_log, 'a').write(json.dumps(['codex'] + args) + '\\n')",
                "_elog = os.environ.get('CLOGEM_FAKE_ENV_LOG')",
                "if _elog:",
                "    open(_elog, 'a').write(json.dumps(['codex', sorted(k for k in os.environ if k.upper().endswith(('_KEY', '_TOKEN', '_SECRET', '_PASSWORD')) or k.upper().startswith('AWS_') or k == 'GEMINI_CLI_TRUST_WORKSPACE')]) + '\\n')",
                # codex exec ... prompt is read from stdin when the last arg is '-', else the last arg
                "prompt = sys.stdin.read() if (args and args[-1] == '-') else (args[-1] if args else '')",
                "_plog = os.environ.get('CLOGEM_FAKE_PROMPT_LOG')",
                "if _plog:",
                "    open(_plog, 'a').write(json.dumps(['codex', prompt]) + '\\n')",
                "if os.environ.get('CLOGEM_FAKE_FAIL_STDERR'):",
                "    sys.stderr.write(os.environ['CLOGEM_FAKE_FAIL_STDERR'])",
                "    sys.exit(1)",
                "if 'You update long-lived session memory' in prompt:",
                "    print('NONE')",
                "elif 'reviewing a draft PDF document body' in prompt:",
                "    print('Hello PDF reviewed\\n\\nSecond paragraph reviewed.')",
                "elif 'Improve the code.' in prompt and 'Feedback:' in prompt:",
                "    print('```python\\ndef answer(x: int) -> int:\\n    return x\\n```')",
                "elif 'TASK:' in prompt:",
                "    import os, json",
                "    t = os.environ.get('CLOGEM_FAKE_CODEX_TEXT')",
                "    print(json.loads(t) if t else '```python\\ndef answer(x):\\n    return x\\n```')",
                "elif 'ROUTING FORMAT' in prompt:",
                "    print('BUILD')",
                "else:",
                "    import os",
                "    print(os.environ.get('CLOGEM_FAKE_REPLY') or (prompt if os.environ.get('CLOGEM_FAKE_ECHO_PROMPT') else 'Codex mock reply'))",
            ]
        ),
        encoding="utf-8",
    )

    gemini_py.write_text(
        "\n".join(
            [
                "import sys, os, json",
                "args = sys.argv[1:]",
                "_log = os.environ.get('CLOGEM_FAKE_ARGV_LOG')",
                "if _log:",
                "    open(_log, 'a').write(json.dumps(['gemini'] + args) + '\\n')",
                "_elog = os.environ.get('CLOGEM_FAKE_ENV_LOG')",
                "if _elog:",
                "    open(_elog, 'a').write(json.dumps(['gemini', sorted(k for k in os.environ if k.upper().endswith(('_KEY', '_TOKEN', '_SECRET', '_PASSWORD')) or k.upper().startswith('AWS_') or k == 'GEMINI_CLI_TRUST_WORKSPACE')]) + '\\n')",
                # gemini appends the -p text to whatever arrives on stdin
                "prompt = ''",
                "if '-p' in args:",
                "    i = args.index('-p')",
                "    if i + 1 < len(args):",
                "        prompt = args[i + 1]",
                "if not sys.stdin.isatty():",
                "    prompt = sys.stdin.read() + '\\n' + prompt",
                "_plog = os.environ.get('CLOGEM_FAKE_PROMPT_LOG')",
                "if _plog:",
                "    open(_plog, 'a').write(json.dumps(['gemini', prompt]) + '\\n')",
                "if 'plain text suitable for ReportLab' in prompt or 'PDF document' in prompt or 'drafting the body of a plain-text PDF' in prompt:",
                "    print('Hello PDF\\n\\nSecond paragraph of the PDF.')",
                "elif 'reviewing a draft PDF document body' in prompt:",
                "    print('Hello PDF reviewed\\n\\nSecond paragraph reviewed.')",
                "elif 'Compare and summarize improvements.' in prompt:",
                "    print('Summary: improved typing and consistency.')",
                "else:",
                "    print('Review: add explicit type hints and tighten style.')",
            ]
        ),
        encoding="utf-8",
    )

    if os.name == "nt":
        codex_cmd = bin_dir / "codex.cmd"
        gemini_cmd = bin_dir / "gemini.cmd"
        codex_cmd.write_text(
            "@echo off\r\n\"{}\" \"{}\" %*\r\n".format(sys.executable, str(codex_py)),
            encoding="utf-8",
        )
        gemini_cmd.write_text(
            "@echo off\r\n\"{}\" \"{}\" %*\r\n".format(sys.executable, str(gemini_py)),
            encoding="utf-8",
        )
    else:
        codex_sh = bin_dir / "codex"
        gemini_sh = bin_dir / "gemini"
        codex_sh.write_text(
            "#!/bin/bash\n\"{}\" \"{}\" \"$@\"\n".format(
                sys.executable.replace("\\", "/"),
                str(codex_py).replace("\\", "/"),
            ),
            encoding="utf-8",
        )
        gemini_sh.write_text(
            "#!/bin/bash\n\"{}\" \"{}\" \"$@\"\n".format(
                sys.executable.replace("\\", "/"),
                str(gemini_py).replace("\\", "/"),
            ),
            encoding="utf-8",
        )
        try:
            os.chmod(codex_sh, 0o755)
            os.chmod(gemini_sh, 0o755)
        except OSError:
            pass


def _run_cli_run_subcommand(
    repo_root: Path,
    task: str,
    bin_dir: Path,
    extra_args: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run `clogem run <task>` (non-interactive subcommand)."""
    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    codex_exec = "codex.cmd" if os.name == "nt" else "codex"
    gemini_exec = "gemini.cmd" if os.name == "nt" else "gemini"
    env["CLOGEM_CODEX_CMD"] = str(bin_dir / codex_exec)
    env["CLOGEM_GEMINI_CMD"] = str(bin_dir / gemini_exec)
    env["CLOGEM_GROK_CMD"] = str(bin_dir / "grok-not-installed")
    env["CLOGEM_CODEX_BACKEND"] = "cli"
    env["CLOGEM_GEMINI_BACKEND"] = "cli"
    env.pop("XAI_API_KEY", None)
    env.pop("ANTHROPIC_API_KEY", None)
    env["CLOGEM_AUTO_PERMISSIONS"] = "yes"
    env["CLOGEM_AUTO_REPO_CONTEXT"] = "0"
    env["CLOGEM_SYMBOL_INDEX"] = "0"
    env["CLOGEM_GIT_CONTEXT"] = "0"
    env["CLOGEM_VECTOR_RAG"] = "0"
    env["CLOGEM_GEMINI_REALTIME"] = "0"
    env["PYTHONIOENCODING"] = "utf-8"
    env["CLOGEM_HOME"] = tempfile.mkdtemp(prefix="clogem-home-")
    env["CLOGEM_LEGACY_STATE_DIR"] = os.path.join(
        tempfile.mkdtemp(prefix="clogem-legacy-"), "missing"
    )
    if extra_env:
        env.update(extra_env)

    cmd = [sys.executable, "-m", "clogem.cli", "run", task]
    if extra_args:
        cmd.extend(extra_args)

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(repo_root),
        env=env,
        timeout=60,
        stdin=subprocess.DEVNULL,
    )


def _run_cli(
    repo_root: Path,
    stdin_text: str,
    bin_dir: Path,
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    codex_exec = "codex.cmd" if os.name == "nt" else "codex"
    gemini_exec = "gemini.cmd" if os.name == "nt" else "gemini"
    env["CLOGEM_CODEX_CMD"] = str(bin_dir / codex_exec)
    env["CLOGEM_GEMINI_CMD"] = str(bin_dir / gemini_exec)
    env["CLOGEM_GROK_CMD"] = str(bin_dir / "grok-not-installed")
    env["CLOGEM_CODEX_BACKEND"] = "cli"
    env["CLOGEM_GEMINI_BACKEND"] = "cli"
    env.pop("XAI_API_KEY", None)
    env.pop("ANTHROPIC_API_KEY", None)
    env["CLOGEM_AUTO_PERMISSIONS"] = "yes"
    env["CLOGEM_ALLOW_LOCAL_COMMANDS"] = "yes"
    env["CLOGEM_AUTO_REPO_CONTEXT"] = "0"
    env["CLOGEM_SYMBOL_INDEX"] = "0"
    env["CLOGEM_GIT_CONTEXT"] = "0"
    env["CLOGEM_VECTOR_RAG"] = "0"
    env["CLOGEM_VALIDATION_MAX_ATTEMPTS"] = "1"
    env["CLOGEM_GEMINI_REALTIME"] = "0"
    env["PYTHONIOENCODING"] = "utf-8"
    env["CLOGEM_HOME"] = tempfile.mkdtemp(prefix="clogem-home-")
    env["CLOGEM_LEGACY_STATE_DIR"] = os.path.join(
        tempfile.mkdtemp(prefix="clogem-legacy-"), "missing"
    )
    if extra_env:
        env.update(extra_env)
    if cwd is not None:
        env["PYTHONPATH"] = str(repo_root) + os.pathsep + env.get("PYTHONPATH", "")

    return subprocess.run(
        [sys.executable, "-m", "clogem.cli"],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd or repo_root),
        env=env,
        timeout=60,
    )


def test_cli_ask_and_exit(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)

    proc = _run_cli(repo_root, "/ask hello\n/exit\n", bin_dir)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0
    assert "Reply (/ask)" in out
    assert "Codex mock reply" in out
    assert "Goodbye." in out


def test_cli_build_pipeline_mocked(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)

    proc = _run_cli(repo_root, "/build implement answer\n/exit\n", bin_dir)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0
    assert "Initial output (Codex)" in out
    assert "Review (Gemini)" in out
    assert "Summary (Gemini)" in out
    assert "Goodbye." in out


def test_cli_build_keeps_state_out_of_package_dir(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)
    home = tmp_path / "home"
    pkg_memory = repo_root / "memory.json"
    before = pkg_memory.read_bytes() if pkg_memory.exists() else None

    proc = _run_cli(
        repo_root,
        "/build implement answer\n/exit\n",
        bin_dir,
        extra_env={"CLOGEM_HOME": str(home)},
    )
    assert proc.returncode == 0
    after = pkg_memory.read_bytes() if pkg_memory.exists() else None
    assert after == before
    # Memory now belongs to the project and lives in the state folder, never in the package.
    assert list((home / "state" / "repos").glob("*/memory.json"))


def test_cli_migrates_from_legacy_state_dir_override(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)
    home = tmp_path / "home"
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "memory.json").write_text('{"legacy": true}', encoding="utf-8")

    proc = _run_cli(
        repo_root,
        "/exit\n",
        bin_dir,
        extra_env={"CLOGEM_HOME": str(home), "CLOGEM_LEGACY_STATE_DIR": str(legacy)},
    )
    assert proc.returncode == 0
    assert (legacy / "memory.json.migrated").is_file()
    assert not (legacy / "memory.json").exists()
    assert "legacy" in (home / "state" / "memory.json").read_text(encoding="utf-8")


def test_cli_empty_legacy_state_dir_disables_migration(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)
    home = tmp_path / "home"
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "memory.json").write_text('{"legacy": true}', encoding="utf-8")

    proc = _run_cli(
        repo_root,
        "/exit\n",
        bin_dir,
        extra_env={"CLOGEM_HOME": str(home), "CLOGEM_LEGACY_STATE_DIR": ""},
    )
    assert proc.returncode == 0
    assert (legacy / "memory.json").is_file()
    assert not list(tmp_path.rglob("*.migrated"))
    assert not list(repo_root.glob("*.migrated"))
    assert not list((repo_root / ".clogem").glob("*.migrated"))


def test_cli_default_run_never_touches_package_dir_files(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)
    watched = [repo_root / "memory.json", repo_root / ".clogem" / "session-history.jsonl"]
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in watched if p.exists()}

    proc = _run_cli(repo_root, "/exit\n", bin_dir)
    assert proc.returncode == 0
    for p, sig in before.items():
        assert (p.stat().st_mtime_ns, p.stat().st_size) == sig
    assert not list(repo_root.glob("*.migrated"))
    assert not list((repo_root / ".clogem").glob("*.migrated"))


def test_cli_frontend_build_goes_straight_to_pipeline(tmp_path: Path):
    """A UI-heavy /build runs the normal pipeline and never stops to ask for a design export."""
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)

    proc = _run_cli(
        repo_root,
        "/build a dashboard UI using Tailwind CSS\n/exit\n",
        bin_dir,
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0
    assert "stitch" not in out.lower()
    assert "paste" not in out.lower()
    assert "Initial output (Codex)" in out
    assert "Summary (Gemini)" in out


def test_cli_pdf_intent_does_not_trigger_build_pipeline(tmp_path: Path):
    """
    Regression: natural-language PDF requests should not enter the build pipeline.
    Instead they go through the Gemini-draft + reviewer + ReportLab pipeline.
    """
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    proc = _run_cli(
        repo_root,
        "generate a pdf hello\n/exit\n",
        bin_dir,
        extra_env={"CLOGEM_GEMINI_BACKEND": "cli"},
        cwd=work_dir,
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0
    assert "Initial output" not in out
    assert "Refusing to write PDF" not in out
    assert "PDF generated" in out or "Wrote:" in out
    pdf_dir = Path(os.environ["CLOGEM_PDF_OUTPUT_DIR"])
    assert list(pdf_dir.glob("clogem-output*.pdf"))
    assert not list(work_dir.glob("*.pdf"))
    assert not list(repo_root.glob("clogem-output*.pdf"))


def test_cli_research_without_attachments_skips_build_pipeline(tmp_path: Path):
    """Regression: /research asks each model, then compiles, and still skips the build loop."""
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)

    proc = _run_cli(
        repo_root,
        "/research what is CRISPR?\n/exit\n",
        bin_dir,
        extra_env={"CLOGEM_GEMINI_BACKEND": "cli"},
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0
    assert "Reply (/research)" in out
    assert "can't verify research claims without sources" not in out.lower()
    assert "Initial output" not in out
    assert "Review (" not in out
    assert "Summary (" not in out


def test_cli_strict_sandbox_without_docker_fails_validation(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)

    proc = _run_cli(
        repo_root,
        "/build implement answer\n/exit\n",
        bin_dir,
        # Force docker lookup failure so strict-sandbox behavior is deterministic
        # across CI runners (some images have Docker preinstalled).
        extra_env={"CLOGEM_STRICT_SANDBOX": "1", "PATH": str(bin_dir)},
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0
    assert "Strict sandbox mode requires Docker, which is not available." in out


def test_cli_run_subcommand_ask(tmp_path: Path):
    """clogem run '/ask hello' executes non-interactively and exits with code 0."""
    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)

    proc = _run_cli_run_subcommand(repo_root, "/ask hello", bin_dir)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    assert proc.returncode == 0, f"Expected exit 0, got {proc.returncode}.\nOutput:\n{out}"
    # The run mode should produce some output (reply from orchestrator)
    assert "Codex mock reply" in out or "Reply" in out or "clogem run" in out

