import pytest

from clogem.context.sensitive_paths import EXCLUDED_DIR_NAMES, is_sensitive_relpath


@pytest.mark.parametrize(
    "rel",
    [
        ".env",
        ".ENV",
        "app/.env.local",
        ".env.production",
        "certs/server.pem",
        "deploy/tls.KEY",
        "a/b.p12",
        "a/b.pfx",
        "home/id_rsa",
        "home/id_rsa.pub",
        "id_ed25519",
        "id_ecdsa",
        "vault.kdbx",
        "credentials",
        "config/credentials.json",
        "secrets.yaml",
        "secrets.yml",
        "secrets.toml",
        "secrets.txt",
        "service-account.json",
        "service-account-prod.json",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "infra/terraform.tfstate",
        "infra/terraform.tfstate.backup",
        ".aws/config",
        "x/.ssh/known_hosts",
        ".kube/config",
        ".clogem/trace.json",
        "sub/.gnupg/pubring.kbx",
    ],
)
def test_sensitive_positive(rel):
    assert is_sensitive_relpath(rel) is True


@pytest.mark.parametrize(
    "rel",
    [
        "secrets_helper.py",
        "src/credentials_loader.py",
        "src/secrets.py",
        "README.md",
        "src/environment.py",
        "docs/keys.md",
        "src/main.py",
        "package.json",
        "service-account-docs.md",
    ],
)
def test_sensitive_negative(rel):
    assert is_sensitive_relpath(rel) is False


def test_backslash_paths_and_excluded_dirs():
    assert is_sensitive_relpath("a\\.ssh\\config") is True
    for d in (".git", ".clogem", "node_modules", ".venv", ".aws", ".terraform"):
        assert d in EXCLUDED_DIR_NAMES


import sys

import pytest

from clogem.context.sensitive_paths import is_safe_source_file, is_within_repo

_skip_win = pytest.mark.skipif(sys.platform == "win32", reason="symlinks")


@_skip_win
def test_is_within_repo_and_safe_source_file(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    outside = tmp_path / "secret.json"
    outside.write_text("{}")
    (repo / "src" / "ok.py").write_text("x=1\n")
    (repo / "src" / "creds.json").symlink_to(outside)
    (repo / "src" / "inlink.py").symlink_to(repo / "src" / "ok.py")
    assert is_within_repo(str(repo / "src" / "ok.py"), str(repo))
    assert not is_within_repo(str(repo / "src" / "creds.json"), str(repo))
    assert not is_within_repo(str(outside), str(repo))
    assert is_safe_source_file(str(repo / "src" / "ok.py"), str(repo))
    assert not is_safe_source_file(str(repo / "src" / "creds.json"), str(repo))
    assert not is_safe_source_file(str(repo / "src" / "inlink.py"), str(repo))


@_skip_win
def test_safe_source_file_rejects_symlinked_dir_component_inside_workspace(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "config").write_text("[core]\n")
    (repo / "docs").symlink_to(repo / ".git")
    assert not is_safe_source_file(str(repo / "docs" / "config"), str(repo))


@_skip_win
def test_safe_source_file_ok_when_root_itself_is_reached_via_symlink(tmp_path):
    real = tmp_path / "real"
    (real / "src").mkdir(parents=True)
    (real / "src" / "a.py").write_text("x\n")
    (tmp_path / "alias").symlink_to(real)
    assert is_safe_source_file(str(tmp_path / "alias" / "src" / "a.py"), str(tmp_path / "alias"))


# ---- files that must not be copied into the validation sandbox ----
import pytest as _pytest

from clogem.context.sensitive_paths import is_sandbox_secret


@_pytest.mark.parametrize(
    "rel",
    [".env", ".env.local", ".env.production", "config/.env", "keys/id_rsa", "deploy.pem", "tls/server.key",
     "credentials.json", ".npmrc", ".ssh/config", ".aws/credentials", "infra/terraform.tfstate"],
)
def test_secret_files_are_excluded_from_the_sandbox(rel):
    assert is_sandbox_secret(rel)


@_pytest.mark.parametrize(
    "rel",
    [".env.example", ".env.sample", ".env.template", ".env.dist", "app/.env.example", "src/app.py",
     "package.json", "tests/test_x.py", "secrets_helper.py", "README.md"],
)
def test_templates_and_source_are_kept_in_the_sandbox(rel):
    assert not is_sandbox_secret(rel)


def test_the_clogem_key_file_is_sensitive():
    from clogem.context.sensitive_paths import is_sensitive_relpath

    assert is_sensitive_relpath(".config/clogem/env")
    assert is_sensitive_relpath("/home/u/.config/clogem/env")
    assert not is_sensitive_relpath("clogem/envelope.py")
    assert not is_sensitive_relpath("docs/env")
