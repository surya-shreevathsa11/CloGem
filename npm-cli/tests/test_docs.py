"""The README is a short install guide with working links, and the details live in docs/ (#69)."""
from __future__ import annotations

import json
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
README = PKG / "README.md"
DOCS = PKG / "docs"
REPO_URL = "https://github.com/surya-shreevathsa11/CloGem"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _slug(heading: str) -> str:
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s", "-", text)


def _anchors(path: Path) -> set:
    out = set()
    in_code = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
        m = re.match(r"^#{1,6}\s+(.*)$", line)
        if m and not in_code:
            out.add(_slug(m.group(1)))
    return out


def _links(path: Path):
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    return LINK.findall(text)


def test_readme_is_a_short_guide():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 250, f"README is {len(lines)} lines; move detail into docs/"


def test_readme_links_work_on_npm_and_on_github():
    """npm shows the README outside the repo, so a relative file link would break: only URLs and in-page anchors."""
    anchors = _anchors(README)
    for target in _links(README):
        if target.startswith("#"):
            assert target[1:] in anchors, f"README anchor {target} has no heading"
        else:
            assert target.startswith(("https://", "http://", "mailto:")), f"relative link in README: {target}"


def test_readme_doc_links_point_at_files_that_exist():
    for target in _links(README):
        if target.startswith(REPO_URL + "/blob/prod/npm-cli/"):
            rel = target.split("/blob/prod/npm-cli/", 1)[1].split("#", 1)[0]
            assert (PKG / rel).is_file(), f"README links to a file that does not exist: {rel}"


def test_links_between_docs_resolve():
    for doc in sorted(DOCS.glob("*.md")):
        for target in _links(doc):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            file_part, _, anchor = target.partition("#")
            dest = doc if not file_part else (doc.parent / file_part).resolve()
            assert dest.is_file(), f"{doc.name}: broken link {target}"
            if anchor and dest.suffix == ".md":
                assert anchor in _anchors(dest), f"{doc.name}: anchor #{anchor} not found in {dest.name}"


def test_no_stitch_text_remains():
    for path in [README, *DOCS.glob("*.md"), PKG / "CHANGELOG.md"]:
        assert not re.search(r"stitch", path.read_text(encoding="utf-8"), re.I), f"Stitch text in {path.name}"


def test_readme_says_what_the_npm_install_needs():
    text = README.read_text(encoding="utf-8")
    assert "Node.js 20" in text and "WSL" in text and "clogem doctor" in text
    assert "Node.js 18" not in text and "Node 18" not in text
    for needed in ("clogem update", "clogem uninstall", "clogem setup"):
        assert needed in text


def test_every_doc_the_readme_names_is_in_the_index_of_docs():
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    for doc in DOCS.glob("*.md"):
        if doc.name != "README.md":
            assert doc.name in index, f"docs/README.md does not list {doc.name}"


def test_license_and_metadata_are_present_and_consistent():
    pkg = json.loads((PKG / "package.json").read_text(encoding="utf-8"))
    assert pkg["license"] == "MIT"
    assert pkg["homepage"].startswith(REPO_URL) and pkg["bugs"]["url"] == f"{REPO_URL}/issues"
    pyproject = (PKG / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^license\s*=\s*\{\s*text\s*=\s*"MIT"\s*\}', pyproject)
    license_text = (PKG / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License") and "surya-shreevathsa11" in license_text


def test_shipped_files_do_not_link_to_files_that_are_not_shipped():
    """docs/help.md and docs/commands.md are in the npm package; they may only link to URLs or each other."""
    shipped = {"help.md", "commands.md"}
    for name in shipped:
        for target in _links(DOCS / name):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            assert Path(target.split("#")[0]).name in shipped, f"{name} links to a file the package does not ship: {target}"


def test_branch_name_is_prod_everywhere_rules_are_written():
    for path in [PKG / "CLAUDE.md", PKG / "AGENTS.md", PKG.parent / "CLAUDE.md", PKG.parent / ".github" / "workflows" / "ci.yml"]:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"directly to main|diff main\.\.\.|branches:\s*\[\"main\"\]", text), f"stale main reference in {path.name}"


def test_releasing_guide_covers_the_whole_release():
    text = (DOCS / "releasing.md").read_text(encoding="utf-8")
    for step in ("set-version.py", "npm pack --dry-run", "npm-cli", "git tag", "v0.", "provenance", "CHANGELOG"):
        assert step in text, step


# ---- the repository front page (root README, license, contributing, templates) ----
ROOT = PKG.parent


def test_front_page_files_exist():
    for name in ("README.md", "LICENSE", "CONTRIBUTING.md", ".github/pull_request_template.md",
                 ".github/ISSUE_TEMPLATE/bug_report.md", ".github/ISSUE_TEMPLATE/feature_request.md",
                 ".github/ISSUE_TEMPLATE/config.yml"):
        assert (ROOT / name).is_file(), name


def test_the_root_license_is_the_packaged_license():
    """GitHub only detects a LICENSE at the repository root; npm ships the one in the package. They must match."""
    assert (ROOT / "LICENSE").read_text(encoding="utf-8") == (PKG / "LICENSE").read_text(encoding="utf-8")


def test_root_markdown_links_resolve():
    for doc in (ROOT / "README.md", ROOT / "CONTRIBUTING.md"):
        text = re.sub(r"```.*?```", "", doc.read_text(encoding="utf-8"), flags=re.S)
        for target in re.findall(r'(?<!!)\[[^\]]*\]\(([^)\s]+)\)', text) + re.findall(r'href="([^"]+)"', text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            assert (ROOT / target.split("#")[0]).exists(), f"{doc.name}: broken link {target}"


def test_root_readme_matches_the_product():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for needed in ("npm install -g @shywolf/clogem", "Node.js 20", "WSL", "clogem doctor", "npm-cli/README.md", "MIT"):
        assert needed in text, needed
    assert not re.search(r"stitch", text, re.I)
    # every folder the tree mentions really exists
    for folder in ("npm-cli", ".github", "web"):
        assert (ROOT / folder).exists(), folder
    assert len(text.splitlines()) <= 120


def test_issue_templates_have_front_matter():
    for name in ("bug_report.md", "feature_request.md"):
        assert (ROOT / ".github" / "ISSUE_TEMPLATE" / name).read_text(encoding="utf-8").startswith("---\nname:")


def test_readme_explains_the_npm_install_scripts_notice():
    text = README.read_text(encoding="utf-8")
    assert "allow-scripts=@shywolf/clogem" in text and "install-scripts" in text
    assert "allow-scripts" in (DOCS / "install-and-update.md").read_text(encoding="utf-8")
