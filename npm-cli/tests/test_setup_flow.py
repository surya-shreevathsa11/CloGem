"""Setup and key commands against the Clogem key file (#52-#61, #73)."""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from clogem.core import keystore
from clogem.services.doctor import DoctorContext, RunResult
from clogem.services.setup_wizard import (
    CmdResult,
    apply_saved_env,
    clogem_data_dir,
    run_key,
    run_setup,
)

GEM = "AIza" + "g" * 35
OAI = "sk-abcdefghijklmnopqrstuvwxyz123456"


class Machine:
    """A fake computer: tools that are installed, what installing does, and what each check answers."""

    def __init__(self, tmp_path, installed=(), npm_prefix_writable=True, install_ok=True, signed_in=True):
        self.home = tmp_path / "home"
        self.home.mkdir(exist_ok=True)
        self.cfg = tmp_path / "cfg"
        self.installed = set(installed) | {"git", "curl", "node", "npm"}
        self.calls = []
        self.said = []
        self.prefix = tmp_path / "prefix"
        self.prefix.mkdir(exist_ok=True)
        if not npm_prefix_writable:
            os.chmod(self.prefix, 0o555)
        self.install_ok = install_ok
        self.signed_in = signed_in
        self.env = {"SHELL": "/bin/zsh", "CLOGEM_CONFIG_DIR": str(self.cfg), "CLOGEM_HOME": str(tmp_path / "data")}

    def which(self, name):
        return f"/bin/{name}" if name in self.installed else None

    def runner(self, cmd):
        cmd = tuple(cmd)
        self.calls.append(cmd)
        if cmd[:2] == ("npm", "install"):
            if not self.install_ok:
                return CmdResult(243, "npm ERR! code EACCES\nnpm ERR! permission denied, mkdir '/usr/lib/node_modules/@openai'")
            self.installed.add({"@openai/codex": "codex", "@google/gemini-cli": "gemini", "@anthropic-ai/claude-code": "claude"}[cmd[-1]])
        elif cmd and "x.ai/cli/install.sh" in cmd[-1]:
            self.installed.add("grok")
        return CmdResult(0)

    def probe_run(self, argv, timeout=10.0):
        a = " ".join(argv)
        if a.endswith("--version"):
            return RunResult(0, "1.2.3", "")
        if "exec --help" in a:
            return RunResult(0, "--sandbox --approve-for-me --skip-git-repo-check", "")
        if a.endswith("--help"):
            return RunResult(0, "--skip-trust --yolo", "")
        if "login status" in a:
            return RunResult(0 if self.signed_in else 1, "", "")
        return RunResult(0, "", "")

    def doctor_ctx(self, env):
        return DoctorContext(
            environ=dict(env), which=self.which, run=self.probe_run,
            http_get=lambda url, headers, timeout=6.0: (200, "{}"), home=self.home, offline=False,
        )

    def setup(self, *, answers=None, secrets=None, **kw):
        answers = answers or {}
        secrets = dict(secrets or {})

        def ask(prompt):
            for needle, reply in answers.items():
                if needle in prompt:
                    return reply
            return ""

        def secret(prompt):
            for needle, reply in secrets.items():
                if needle in prompt:
                    return reply
            return ""

        params = dict(
            home=self.home, environ=self.env, which=self.which, runner=self.runner, input_fn=ask,
            secret_fn=secret, say=self.said.append, is_tty=True, platform="linux",
            npm_prefix_probe=lambda: self.prefix, doctor_ctx=self.doctor_ctx,
        )
        params.update(kw)
        return run_setup(**params)

    @property
    def text(self):
        return "\n".join(self.said)

    @property
    def keys(self):
        return keystore.read_values(self.cfg / "env")


def test_pressing_enter_through_quick_setup_installs_the_documented_bundle(tmp_path):
    m = Machine(tmp_path)
    code = m.setup(secrets={"Gemini": GEM})
    assert code == 0
    assert m.calls == [("npm", "install", "-g", "@openai/codex")]  # Gemini has a key, so no Gemini CLI
    assert m.keys["GEMINI_API_KEY"] == GEM and m.keys["CLOGEM_GEMINI_BACKEND"] == "sdk"
    assert "run grok once" not in m.text.lower()  # no guidance for a provider that was never offered
    assert (clogem_data_dir(m.home, m.env) / "setup-done").is_file()


def test_quick_setup_without_a_gemini_key_also_installs_the_gemini_cli(tmp_path):
    m = Machine(tmp_path)
    m.setup()
    assert ("npm", "install", "-g", "@google/gemini-cli") in m.calls
    assert "CLOGEM_GEMINI_BACKEND" not in m.keys  # nothing forces the sdk backend without a key


def test_setup_ends_with_a_per_provider_status(tmp_path):
    m = Machine(tmp_path)
    m.setup(secrets={"Gemini": GEM})
    assert any(line.strip().startswith("codex:") and "ready" in line for line in m.said)
    assert any(line.strip().startswith("gemini:") and "ready" in line for line in m.said)


def test_failed_install_exits_nonzero_and_writes_no_marker(tmp_path):
    m = Machine(tmp_path, install_ok=False)
    code = m.setup(answers={"No, set up the user folder": "n"})
    assert code == 1
    assert not (clogem_data_dir(m.home, m.env) / "setup-done").exists()
    assert "clogem setup" in m.text or "clogem doctor" in m.text
    assert "npm ERR!" not in m.text  # raw npm output stays out of the screen


def test_install_output_goes_to_a_log_and_one_readable_line_is_shown(tmp_path):
    m = Machine(tmp_path, install_ok=False)
    m.setup()
    logs = list((clogem_data_dir(m.home, m.env) / "state" / "logs").glob("setup*.log"))
    assert logs and "EACCES" in logs[0].read_text()
    assert any("permission" in line.lower() for line in m.said)
    assert any(str(logs[0]) in line for line in m.said)


def test_unwritable_npm_prefix_installs_into_a_user_folder(tmp_path):
    m = Machine(tmp_path, npm_prefix_writable=False)
    try:
        m.setup(secrets={"Gemini": GEM})
        assert m.calls[0] == ("npm", "install", "-g", "--prefix", str(m.home / ".local"), "@openai/codex")
        assert "sudo" not in " ".join(" ".join(c) for c in m.calls)
        assert ".local/bin" in m.text  # PATH guidance
    finally:
        os.chmod(m.prefix, 0o755)


def test_unwritable_npm_prefix_declined_prints_sudo_and_nvm(tmp_path):
    m = Machine(tmp_path, npm_prefix_writable=False)
    try:
        code = m.setup(answers={"user folder": "n"}, secrets={"Gemini": GEM})
        assert not any(c[:2] == ("npm", "install") for c in m.calls)
        assert "sudo npm install -g @openai/codex" in m.text and "nvm" in m.text
        assert code == 1
    finally:
        os.chmod(m.prefix, 0o755)


def test_yes_mode_uses_keys_from_the_environment_and_never_prompts(tmp_path):
    m = Machine(tmp_path)
    m.env.update({"GEMINI_API_KEY": GEM, "OPENAI_API_KEY": OAI})
    code = m.setup(assume_yes=True, is_tty=False, input_fn=lambda p: pytest.fail("prompted: " + p),
                   secret_fn=lambda p: pytest.fail("prompted: " + p))
    assert code == 0
    assert m.keys == {"GEMINI_API_KEY": GEM, "OPENAI_API_KEY": OAI, "CLOGEM_GEMINI_BACKEND": "sdk"}


def test_yes_mode_without_keys_writes_no_backend_override(tmp_path):
    m = Machine(tmp_path, installed={"codex", "gemini"})
    m.setup(assume_yes=True, is_tty=False)
    assert "CLOGEM_GEMINI_BACKEND" not in m.keys
    assert "CLOGEM_AUTO_PERMISSIONS" not in (m.cfg / "env").read_text() if (m.cfg / "env").exists() else True


def test_yes_mode_reads_a_key_file(tmp_path):
    m = Machine(tmp_path)
    kf = tmp_path / "keys.env"
    kf.write_text(f"GEMINI_API_KEY={GEM}\nLD_PRELOAD=/x.so\n")
    m.setup(assume_yes=True, is_tty=False, key_file=str(kf))
    assert m.keys["GEMINI_API_KEY"] == GEM and "LD_PRELOAD" not in m.keys


def test_keys_are_read_hidden_never_through_input(tmp_path):
    m = Machine(tmp_path)
    seen = []
    m.setup(input_fn=lambda p: seen.append(p) or "", secret_fn=lambda p: (seen.append(("secret", p)), GEM)[1])
    assert any(isinstance(x, tuple) and "Gemini" in x[1] for x in seen)
    assert not any(isinstance(x, str) and "API key" in x for x in seen)
    assert GEM not in m.text


def test_the_key_file_is_private_and_the_shell_file_is_not_touched(tmp_path):
    m = Machine(tmp_path)
    (m.home / ".zshrc").write_text("export PATH=old\n")
    m.setup(secrets={"Gemini": GEM, "OpenAI": OAI})
    kf = m.cfg / "env"
    assert stat.S_IMODE(kf.stat().st_mode) == 0o600 and stat.S_IMODE(m.cfg.stat().st_mode) == 0o700
    assert (m.home / ".zshrc").read_text() == "export PATH=old\n"


def test_shell_rc_flag_is_the_opt_in_that_writes_exports(tmp_path):
    m = Machine(tmp_path)
    m.setup(secrets={"Gemini": GEM}, shell_rc=True)
    assert f"GEMINI_API_KEY={GEM}" in (m.home / ".zshrc").read_text()


def test_setup_never_writes_a_permissions_default(tmp_path):
    m = Machine(tmp_path)
    m.setup(secrets={"Gemini": GEM}, shell_rc=True)
    assert "CLOGEM_AUTO_PERMISSIONS" not in (m.home / ".zshrc").read_text()
    assert "CLOGEM_AUTO_PERMISSIONS" not in (m.cfg / "env").read_text()


def test_old_shell_block_is_migrated_and_removed_with_a_backup(tmp_path):
    m = Machine(tmp_path, installed={"codex", "gemini"})
    rc = m.home / ".bashrc"
    rc.write_text(
        "export A=1\n# >>> clogem setup >>>\nexport CLOGEM_GEMINI_BACKEND=sdk\nexport CLOGEM_AUTO_PERMISSIONS=no\n"
        f"export GEMINI_API_KEY={GEM}\nexport OPENAI_API_KEY={OAI}\n# <<< clogem setup <<<\nexport B=2\n"
    )
    m.setup()
    assert m.keys["GEMINI_API_KEY"] == GEM and m.keys["OPENAI_API_KEY"] == OAI
    assert "CLOGEM_AUTO_PERMISSIONS" not in (m.cfg / "env").read_text()
    after = rc.read_text()
    assert "clogem setup" not in after and "export A=1" in after and "export B=2" in after
    backups = list(m.home.glob(".bashrc.clogem-backup-*"))
    assert len(backups) == 1 and GEM in backups[0].read_text()


def test_old_block_is_kept_when_the_user_declines_removal(tmp_path):
    m = Machine(tmp_path, installed={"codex", "gemini"})
    rc = m.home / ".zshrc"
    rc.write_text(f"# >>> clogem setup >>>\nexport GEMINI_API_KEY={GEM}\n# <<< clogem setup <<<\n")
    m.setup(answers={"Remove the old": "n"})
    assert "clogem setup" in rc.read_text() and m.keys["GEMINI_API_KEY"] == GEM


def test_zsh_user_without_zshrc_gets_what_setup_wrote(tmp_path):
    """#73: setup and the loader must agree, whatever $SHELL and the rc files are."""
    m = Machine(tmp_path)
    m.setup(secrets={"Gemini": GEM})
    env = {"SHELL": "/bin/zsh", "CLOGEM_CONFIG_DIR": str(m.cfg)}
    apply_saved_env(m.home, env)
    assert env["GEMINI_API_KEY"] == GEM
    env_bash = {"SHELL": "/bin/bash", "CLOGEM_CONFIG_DIR": str(m.cfg)}
    apply_saved_env(m.home, env_bash)
    assert env_bash["GEMINI_API_KEY"] == GEM
    env_fish = {"SHELL": "/usr/bin/fish", "CLOGEM_CONFIG_DIR": str(m.cfg)}
    apply_saved_env(m.home, env_fish)
    assert env_fish["GEMINI_API_KEY"] == GEM


def test_functions_default_to_the_real_environment_not_an_empty_one(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_CONFIG_DIR", str(tmp_path / "realcfg"))
    monkeypatch.setenv("CLOGEM_HOME", str(tmp_path / "realdata"))
    home = tmp_path / "h"
    home.mkdir()
    said = []
    code = run_key("gemini", home=home, input_fn=lambda p: GEM, secret_fn=lambda p: GEM, say=said.append, is_tty=True)
    assert code == 0
    assert keystore.read_values(tmp_path / "realcfg" / "env")["GEMINI_API_KEY"] == GEM


def test_old_block_keys_still_work_before_migration(tmp_path):
    home = tmp_path / "h"
    home.mkdir()
    (home / ".bashrc").write_text(f"# >>> clogem setup >>>\nexport GEMINI_API_KEY={GEM}\nexport CLOGEM_AUTO_PERMISSIONS=no\n# <<< clogem setup <<<\n")
    env = {"SHELL": "/bin/zsh", "CLOGEM_CONFIG_DIR": str(tmp_path / "none")}
    apply_saved_env(home, env)
    assert env["GEMINI_API_KEY"] == GEM and "CLOGEM_AUTO_PERMISSIONS" not in env


def test_user_prefix_bin_is_put_on_path_when_codex_lives_there(tmp_path):
    home = tmp_path / "h"
    (home / ".local" / "bin").mkdir(parents=True)
    (home / ".local" / "bin" / "codex").write_text("#!/bin/sh\n")
    env = {"PATH": "/usr/bin", "CLOGEM_CONFIG_DIR": str(tmp_path / "none")}
    apply_saved_env(home, env)
    assert env["PATH"].split(os.pathsep)[0] == str(home / ".local" / "bin")
    env2 = {"PATH": "/usr/bin", "CLOGEM_CONFIG_DIR": str(tmp_path / "none")}
    apply_saved_env(tmp_path / "other", env2)
    assert env2["PATH"] == "/usr/bin"


def test_ctrl_c_and_eof_end_setup_politely(tmp_path):
    for exc in (KeyboardInterrupt, EOFError):
        m = Machine(tmp_path)

        def boom(prompt, _exc=exc):
            raise _exc()

        code = m.setup(input_fn=boom)
        assert code == 130
        assert "Setup cancelled. Run clogem setup when you are ready." in m.text
        assert not (clogem_data_dir(m.home, m.env) / "setup-done").exists()


def test_skip_for_now_is_offered_and_remembered(tmp_path):
    m = Machine(tmp_path)
    code = m.setup(answers={"Setup mode": "3"})
    assert code == 0 and m.calls == []
    marker = clogem_data_dir(m.home, m.env) / "setup-done"
    assert marker.read_text().strip() == "skipped"
    assert "clogem setup" in m.text


def test_full_setup_offers_each_provider_and_labels_the_gemini_cli(tmp_path):
    m = Machine(tmp_path)
    prompts = []
    m.setup(answers={"Setup mode": "2"}, secrets={"Gemini": GEM}, input_fn=lambda p: prompts.append(p) or ("2" if "Setup mode" in p else ""))
    joined = "\n".join(prompts)
    assert "Code Assist" in joined  # the Gemini CLI is an optional, labelled step
    assert ("npm", "install", "-g", "@anthropic-ai/claude-code") in m.calls
    assert any("x.ai/cli/install.sh" in c[-1] for c in m.calls)
    assert ("npm", "install", "-g", "@google/gemini-cli") not in m.calls  # defaults to No when a key exists


def test_a_provider_that_is_installed_but_not_signed_in_is_reported_with_its_fix(tmp_path):
    m = Machine(tmp_path, installed={"codex"}, signed_in=False)
    code = m.setup(secrets={"Gemini": GEM}, answers={"Start codex login": "n"})
    assert any("codex" in line and "not signed in" in line.lower() for line in m.said)
    assert "codex login" in m.text
    assert code == 1  # Codex drafts by default, so setup is not finished until it is signed in
    assert not (clogem_data_dir(m.home, m.env) / "setup-done").exists()


def test_key_command_lists_masked_names_only(tmp_path):
    m = Machine(tmp_path)
    keystore.set_value("GEMINI_API_KEY", GEM, path=m.cfg / "env")
    said = []
    code = run_key(None, home=m.home, environ=m.env, is_tty=False, say=said.append)
    text = "\n".join(said)
    assert GEM not in text and "gemini" in text.lower() and GEM[-4:] in text
    assert code == 2  # not a terminal and no name given


def test_key_command_saves_hidden_input_and_sets_the_gemini_backend(tmp_path):
    m = Machine(tmp_path)
    said = []
    code = run_key("gemini", home=m.home, environ=m.env, input_fn=lambda p: pytest.fail("echoed prompt"),
                   secret_fn=lambda p: GEM, say=said.append, is_tty=True)
    assert code == 0
    assert m.keys == {"GEMINI_API_KEY": GEM, "CLOGEM_GEMINI_BACKEND": "sdk"}
    assert GEM not in "\n".join(said)


def test_key_command_reads_stdin_when_not_a_terminal(tmp_path):
    m = Machine(tmp_path)
    code = run_key("openai", home=m.home, environ=m.env, input_fn=lambda p: OAI + "\n", say=lambda s: None, is_tty=False)
    assert code == 0 and m.keys["OPENAI_API_KEY"] == OAI


def test_key_command_rejects_unknown_names(tmp_path):
    said = []
    assert run_key("nope", home=tmp_path, environ={"CLOGEM_CONFIG_DIR": str(tmp_path / "c")}, say=said.append, is_tty=True) == 2
    assert any("gemini" in s and "openai" in s for s in said)


# ---- the block as an earlier Clogem actually wrote it (end marker with >>>) ----
def test_old_block_with_the_other_end_marker_is_still_recognised_and_removed(tmp_path):
    from clogem.services import legacy_env

    home = tmp_path / "h"
    home.mkdir()
    rc = home / ".zshrc"
    rc.write_text(
        "export A=1\n# >>> clogem setup >>>\nexport CLOGEM_GEMINI_BACKEND=sdk\n"
        f"export CLOGEM_AUTO_PERMISSIONS=no\nexport GEMINI_API_KEY={GEM}\n# <<< clogem setup >>>\nexport B=2\n"
    )
    found = legacy_env.legacy_blocks(home)
    assert list(found) == [rc]
    assert legacy_env.usable_values(found[rc]) == {"GEMINI_API_KEY": GEM, "CLOGEM_GEMINI_BACKEND": "sdk"}
    backup = legacy_env.remove_block(rc)
    assert backup is not None
    assert rc.read_text() == "export A=1\nexport B=2\n"


def test_doctor_flags_the_permission_default_in_that_block(tmp_path):
    from clogem.services.doctor import DoctorContext, RunResult, run_doctor

    (tmp_path / ".zshrc").write_text(
        "# >>> clogem setup >>>\nexport CLOGEM_AUTO_PERMISSIONS=no\n# <<< clogem setup >>>\n"
    )
    ctx = DoctorContext(environ={}, which=lambda n: None, run=lambda a, timeout=10.0: RunResult(127),
                        home=tmp_path, offline=True, repo_root=str(tmp_path))
    rep = run_doctor(ctx)
    assert any("older setup" in c.label.lower() for c in rep.checks)
