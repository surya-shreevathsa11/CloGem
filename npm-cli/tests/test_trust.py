from __future__ import annotations

import json
import os
import stat

import pytest

from clogem.state.trust import TrustStore, workspace_trust_decision


def _store(tmp_path):
    return TrustStore(str(tmp_path / "state" / "trust.json"))


def test_unknown_workspace_is_untrusted(tmp_path):
    assert not _store(tmp_path).is_workspace_trusted(str(tmp_path / "proj"))


def test_trust_is_remembered_across_instances(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _store(tmp_path).trust_workspace(str(proj))
    assert _store(tmp_path).is_workspace_trusted(str(proj))
    assert not _store(tmp_path).is_workspace_trusted(str(tmp_path / "other"))


def test_trust_is_keyed_by_real_path(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    _store(tmp_path).trust_workspace(str(link))
    assert _store(tmp_path).is_workspace_trusted(str(real))


def test_trust_file_is_private_and_versioned(tmp_path):
    s = _store(tmp_path)
    s.trust_workspace(str(tmp_path))
    path = tmp_path / "state" / "trust.json"
    data = json.loads(path.read_text())
    assert data["version"] == 1 and str(os.path.realpath(tmp_path)) in data["workspaces"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_corrupt_file_means_untrusted_and_is_kept_as_backup(tmp_path):
    path = tmp_path / "state" / "trust.json"
    path.parent.mkdir()
    path.write_text("{not json")
    s = TrustStore(str(path))
    assert not s.is_workspace_trusted(str(tmp_path))
    s.trust_workspace(str(tmp_path))
    assert s.is_workspace_trusted(str(tmp_path))
    assert (tmp_path / "state" / "trust.json.bak").read_text() == "{not json"


def test_revoke(tmp_path):
    s = _store(tmp_path)
    s.trust_workspace(str(tmp_path))
    s.revoke_workspace(str(tmp_path))
    assert not s.is_workspace_trusted(str(tmp_path))


def test_mcp_trust_follows_the_command_hash(tmp_path):
    s = _store(tmp_path)
    assert not s.is_mcp_trusted("jira", "hash-a")
    s.trust_mcp("jira", "hash-a")
    assert s.is_mcp_trusted("jira", "hash-a")
    assert not s.is_mcp_trusted("jira", "hash-b")
    assert not s.is_mcp_trusted("sentry", "hash-a")


# ---- the decision function ----
def _decide(tmp_path, **kw):
    base = dict(
        store=_store(tmp_path), root=str(tmp_path), kind="plain", env={}, god_mode=False,
        assume_yes=False, interactive=False, ask=None,
    )
    base.update(kw)
    return workspace_trust_decision(**base)


def test_restricted_is_never_trusted_whatever_else_is_set(tmp_path):
    s = _store(tmp_path)
    s.trust_workspace(str(tmp_path))
    for extra in ({}, {"god_mode": True}, {"assume_yes": True}, {"env": {"CLOGEM_TRUST_WORKSPACE": "1"}}):
        assert _decide(tmp_path, store=s, kind="restricted", interactive=True, ask=lambda *_: True, **extra) is False


def test_stored_trust_wins(tmp_path):
    s = _store(tmp_path)
    s.trust_workspace(str(tmp_path))
    assert _decide(tmp_path, store=s) is True


@pytest.mark.parametrize("kw", [{"god_mode": True}, {"assume_yes": True}, {"env": {"CLOGEM_TRUST_WORKSPACE": "1"}}])
def test_session_only_trust_is_not_saved(tmp_path, kw):
    s = _store(tmp_path)
    assert _decide(tmp_path, store=s, **kw) is True
    assert not s.is_workspace_trusted(str(tmp_path))


def test_untrusted_without_a_terminal_is_false(tmp_path):
    assert _decide(tmp_path, interactive=False) is False


def test_interactive_yes_is_saved_and_no_is_not(tmp_path):
    s = _store(tmp_path)
    assert _decide(tmp_path, store=s, interactive=True, ask=lambda *_: False) is False
    assert not s.is_workspace_trusted(str(tmp_path))
    assert _decide(tmp_path, store=s, interactive=True, ask=lambda *_: True) is True
    assert s.is_workspace_trusted(str(tmp_path))
