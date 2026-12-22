from __future__ import annotations

import json
import os
import stat

from clogem.core import keystore
from clogem.services.doctor import (
    DoctorContext,
    RunResult,
    check_provider,
    doctor_exit_code,
    render_report,
    report_to_json,
    run_doctor,
)

KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
CODEX_HELP = "--sandbox --approve-for-me --skip-git-repo-check"
GEMINI_HELP = "--skip-trust --yolo"


class Fake:
    """A scripted machine: which CLIs exist, what they print, what the key endpoints answer."""

    def __init__(self, tools=None, outputs=None, http=None):
        self.tools = tools or {}
        self.outputs = outputs or {}
        self.http = http or {}
        self.calls = []
        self.http_calls = []

    def which(self, name):
        return self.tools.get(name)

    def run(self, argv, timeout=10.0):
        self.calls.append(list(argv))
        key = " ".join(argv)
        for needle, res in self.outputs.items():
            if key.endswith(needle) or needle in key:
                return res
        return RunResult(1, "", "not scripted")

    def http_get(self, url, headers, timeout=6.0):
        self.http_calls.append((url, dict(headers)))
        for host, res in self.http.items():
            if host in url:
                if isinstance(res, Exception):
                    raise res
                return res
        raise OSError("no route")


def _ctx(fake, tmp_path, env=None, offline=False, **kw):
    return DoctorContext(
        environ=dict(env or {}), which=fake.which, run=fake.run, http_get=fake.http_get,
        home=tmp_path, offline=offline, repo_root=str(tmp_path), **kw,
    )


def _codex_fake(login_rc=0, help_text=CODEX_HELP, **kw):
    return Fake(
        tools={"codex": "/bin/codex"},
        outputs={
            "codex exec --help": RunResult(0, help_text, ""),
            "codex login status": RunResult(login_rc, "Logged in" if login_rc == 0 else "", "" if login_rc == 0 else "not logged in"),
            "codex --version": RunResult(0, "codex-cli 0.157.1\n", ""),
        },
        **kw,
    )


def test_codex_cli_ready(tmp_path):
    st = check_provider("codex", _ctx(_codex_fake(), tmp_path, offline=True))
    assert st.state == "ready" and st.cli_path == "/bin/codex" and st.cli_version == "0.157.1"


def test_missing_provider_has_an_exact_fix(tmp_path):
    st = check_provider("codex", _ctx(Fake(), tmp_path, offline=True))
    assert st.state == "missing"
    assert "clogem setup" in st.fix and "@openai/codex" in st.fix


def test_installed_but_not_signed_in(tmp_path):
    st = check_provider("codex", _ctx(_codex_fake(login_rc=1), tmp_path, offline=True))
    assert st.state == "not-signed-in" and "codex login" in st.fix


def test_not_signed_in_cli_is_fine_when_a_valid_key_exists(tmp_path):
    fake = _codex_fake(login_rc=1, http={"api.openai.com": (200, "{}")})
    st = check_provider("codex", _ctx(fake, tmp_path, env={"OPENAI_API_KEY": KEY}))
    assert st.state == "ready" and "key" in st.detail.lower()


def test_cli_too_old_for_the_flags_clogem_uses(tmp_path):
    st = check_provider("codex", _ctx(_codex_fake(help_text="--sandbox"), tmp_path, offline=True))
    assert st.state == "too-old"
    assert "--approve-for-me" in st.detail and "npm install -g @openai/codex@latest" in st.fix


def test_rejected_key_is_reported_as_bad(tmp_path):
    fake = Fake(http={"api.openai.com": (401, "invalid")})
    st = check_provider("codex", _ctx(fake, tmp_path, env={"OPENAI_API_KEY": KEY}))
    assert st.state == "bad-key" and "clogem key openai" in st.fix
    assert KEY not in json.dumps(st.__dict__)


def test_key_check_sends_the_key_only_to_its_own_provider(tmp_path):
    fake = Fake(http={"api.openai.com": (200, "{}")})
    check_provider("codex", _ctx(fake, tmp_path, env={"OPENAI_API_KEY": KEY, "XAI_API_KEY": "xai-" + "a" * 30}))
    assert len(fake.http_calls) == 1 and "api.openai.com" in fake.http_calls[0][0]


def test_unreachable_network_is_a_warning_not_a_failure(tmp_path):
    fake = Fake(http={"api.openai.com": OSError("timed out")})
    st = check_provider("codex", _ctx(fake, tmp_path, env={"OPENAI_API_KEY": KEY, "HTTPS_PROXY": "http://p:1"}))
    assert st.state == "unverified" and "proxy" in st.detail.lower()


def test_offline_makes_no_network_calls(tmp_path):
    fake = Fake()
    st = check_provider("codex", _ctx(fake, tmp_path, env={"OPENAI_API_KEY": KEY}, offline=True))
    assert fake.http_calls == [] and st.state == "unverified" and "offline" in st.detail.lower()


def test_gemini_with_only_a_key_is_fully_ready(tmp_path):
    fake = Fake(http={"generativelanguage.googleapis.com": (200, "{}")})
    st = check_provider("gemini", _ctx(fake, tmp_path, env={"GEMINI_API_KEY": "AIza" + "a" * 35}))
    assert st.state == "ready" and st.cli_path is None


def test_claude_and_grok_states(tmp_path):
    assert check_provider("claude", _ctx(Fake(), tmp_path, offline=True)).state == "missing"
    st = check_provider("grok", _ctx(Fake(tools={"grok": "/bin/grok"}), tmp_path, offline=True))
    assert st.state == "ready"


def _full_report(tmp_path, fake=None, env=None, **kw):
    fake = fake or _codex_fake()
    return run_doctor(_ctx(fake, tmp_path, env=env or {}, offline=True, **kw))


def test_required_provider_failure_makes_the_exit_code_nonzero(tmp_path):
    rep = _full_report(tmp_path, Fake())
    assert doctor_exit_code(rep) == 1
    assert any(c.status == "fail" and c.fix for c in rep.checks)


def test_optional_gaps_do_not_fail_the_run(tmp_path):
    fake = _codex_fake()
    fake.tools["gemini"] = "/bin/gemini"
    fake.outputs["gemini --help"] = RunResult(0, GEMINI_HELP, "")
    fake.outputs["gemini --version"] = RunResult(0, "0.55.1", "")
    rep = _full_report(tmp_path, fake, env={"GEMINI_API_KEY": "AIza" + "a" * 35})
    assert doctor_exit_code(rep) == 0
    assert any("ctags" in c.label.lower() for c in rep.checks)


def test_report_covers_the_security_and_data_topics(tmp_path):
    rep = _full_report(tmp_path, _codex_fake())
    labels = " | ".join(c.label.lower() for c in rep.checks)
    for word in ("python", "node", "state folder", "key file", "ctags", "trusted folders", "cache", "sandbox", "sent to", "permissions"):
        assert word in labels, word


def test_rendered_and_json_output_never_contain_a_key(tmp_path):
    rep = _full_report(tmp_path, _codex_fake(), env={"OPENAI_API_KEY": KEY, "GEMINI_API_KEY": "AIza" + "b" * 35})
    text = "\n".join(render_report(rep, color=False))
    blob = json.dumps(report_to_json(rep))
    assert KEY not in text and KEY not in blob and "AIza" + "b" * 35 not in blob
    assert "\x1b[" not in text
    assert json.loads(blob)["ok"] in (True, False)


def test_loose_key_file_permissions_are_flagged_and_fix_repairs_them(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    kf = cfg / "env"
    kf.write_text("OPENAI_API_KEY=" + KEY + "\n")
    os.chmod(kf, 0o664)
    rep = _full_report(tmp_path, _codex_fake(), key_file=kf)
    row = next(c for c in rep.checks if "key file" in c.label.lower())
    assert row.status == "warn" and "chmod 600" in row.fix
    rep2 = run_doctor(_ctx(_codex_fake(), tmp_path, offline=True, key_file=kf, fix=True))
    assert stat.S_IMODE(kf.stat().st_mode) == 0o600
    assert any("tightened" in a.lower() for a in rep2.fixes_applied)


def test_old_setup_permission_default_is_called_out(tmp_path):
    (tmp_path / ".zshrc").write_text(
        "# >>> clogem setup >>>\nexport CLOGEM_AUTO_PERMISSIONS=no\n# <<< clogem setup <<<\n"
    )
    rep = _full_report(tmp_path, _codex_fake(), env={"CLOGEM_AUTO_PERMISSIONS": "no"})
    row = next(c for c in rep.checks if "older setup" in c.label.lower())
    assert row.status == "warn" and "CLOGEM_AUTO_PERMISSIONS" in row.detail
    assert "clogem setup" in row.fix


def test_provider_detail_reads_as_sentences(tmp_path):
    rep = _full_report(tmp_path, _codex_fake())
    row = next(c for c in rep.checks if c.label.startswith("Codex"))
    assert ", signed in. Backend:" in row.detail
