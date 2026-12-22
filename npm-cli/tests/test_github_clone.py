from __future__ import annotations

import os

import pytest

from clogem.integrations.git_workflow import clone_argv, parse_github_repo_ref, validate_clone_dest


@pytest.mark.parametrize(
    "ref,expected",
    [
        ("owner/repo", ("owner", "repo")),
        ("owner/repo.git", ("owner", "repo")),
        ("https://github.com/owner/repo", ("owner", "repo")),
        ("https://github.com/owner/repo.git", ("owner", "repo")),
        ("https://www.github.com/owner/repo/", ("owner", "repo")),
        ("http://github.com/owner/repo/tree/main", ("owner", "repo")),
        ("o-w/my.repo_x-1", ("o-w", "my.repo_x-1")),
    ],
)
def test_valid_refs(ref, expected):
    owner, repo, url = parse_github_repo_ref(ref)
    assert (owner, repo) == expected
    assert url == f"https://github.com/{owner}/{repo}.git"


@pytest.mark.parametrize(
    "ref",
    [
        "https://github.com/a/--version",
        "https://github.com/--upload-pack=x/repo",
        "-o/repo",
        "owner/-repo",
        "owner/--help",
        "owner/..",
        "owner/.",
        "a/b/c",
        "https://evil.com/github.com/owner/repo",
        "https://github.com.evil.com/owner/repo",
        "https://user@github.com/owner/repo",
        "https://github.com:8080/owner/repo",
        "ssh://git@github.com/owner/repo",
        "file:///github.com/owner/repo",
        "ext::sh -c id/x",
        "owner/re po",
        "owner/repo;id",
        "owner/rep$o",
        "",
        "justname",
        "/repo",
    ],
)
def test_hostile_or_malformed_refs_are_rejected(ref):
    assert parse_github_repo_ref(ref) == (None, None, None)


def test_dest_must_be_a_new_folder_inside_the_working_directory(tmp_path):
    ok, why = validate_clone_dest("proj", str(tmp_path))
    assert ok, why
    ok, _ = validate_clone_dest("sub/proj", str(tmp_path))
    assert ok


@pytest.mark.parametrize("dest", ["-x", "--upload-pack=x", "../out", "/etc/cron.d/x", "a/../../b", "~root/x", ""])
def test_bad_destinations_are_rejected(tmp_path, dest):
    ok, why = validate_clone_dest(dest, str(tmp_path))
    assert not ok and why


def test_existing_destination_is_rejected(tmp_path):
    (tmp_path / "taken").mkdir()
    assert not validate_clone_dest("taken", str(tmp_path))[0]


def test_destination_through_a_symlink_out_of_the_folder_is_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    (work / "link").symlink_to(outside)
    assert not validate_clone_dest("link/x", str(work))[0]


def test_argv_ends_options_before_url_and_destination():
    argv = clone_argv("https://github.com/o/r.git", "dest")
    assert argv[0] == "git" and argv.index("clone") < argv.index("--")
    i = argv.index("--")
    assert argv[i + 1 :] == ["https://github.com/o/r.git", "dest"]
    assert "protocol.ext.allow=never" in argv
    assert argv.index("protocol.ext.allow=never") < i
