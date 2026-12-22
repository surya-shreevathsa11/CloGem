from __future__ import annotations

from pathlib import Path

from clogem.context.symbols import TagMatch, SymbolIndex


def test_resolve_symbol_snippet(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()

    target = repo / "adapters.py"
    target.write_text(
        "\n".join(
            [
                "class SampleCliAdapter:",
                "    def run(self):",
                "        return 'ok'",
                "",
                "def other():",
                "    return 1",
            ]
        ),
        encoding="utf-8",
    )

    idx = SymbolIndex(
        str(repo),
        tag_records=[
            TagMatch(
                name="SampleCliAdapter",
                path=str(target),
                line=1,
                kind="class",
            )
        ],
    )

    res = idx.resolve_symbol_to_snippet("SampleCliAdapter", context_lines=2, max_chars=5000)
    assert res is not None
    assert "class SampleCliAdapter" in res.snippet
    assert res.start_line <= 1 <= res.end_line


def test_resolve_symbol_prefers_class_over_variable(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()

    header = repo / "x.h"
    header.write_text(
        "\n".join(
            [
                "// header",
                "int Whatever();",
                "",
            ]
        ),
        encoding="utf-8",
    )
    impl = repo / "x.py"
    impl.write_text(
        "\n".join(
            [
                "class MySymbol:",
                "    def f(self):",
                "        return 123",
                "",
                "def helper():",
                "    return 0",
            ]
        ),
        encoding="utf-8",
    )

    idx = SymbolIndex(
        str(repo),
        tag_records=[
            TagMatch(name="MySymbol", path=str(header), line=1, kind="variable"),
            TagMatch(name="MySymbol", path=str(impl), line=1, kind="class"),
        ],
    )

    res = idx.resolve_symbol_to_snippet("MySymbol", context_lines=3, max_chars=5000)
    assert res is not None
    assert "class MySymbol" in res.snippet
    assert res.tag.path.endswith("x.py")


def test_resolve_symbol_prefers_source_over_header(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()

    header = repo / "thing.h"
    header.write_text(
        "\n".join(
            [
                "// header declaration",
                "class Thing {",
                "};",
                "",
            ]
        ),
        encoding="utf-8",
    )
    source = repo / "thing.cpp"
    source.write_text(
        "\n".join(
            [
                "// source implementation",
                "class Thing {",
                "public:",
                "    int run() { return 7; }",
                "};",
                "",
                "int extra() {",
                "    return 1;",
                "}",
            ]
        ),
        encoding="utf-8",
    )

    idx = SymbolIndex(
        str(repo),
        tag_records=[
            TagMatch(name="Thing", path=str(header), line=2, kind="class"),
            TagMatch(name="Thing", path=str(source), line=2, kind="class"),
        ],
    )
    res = idx.resolve_symbol_to_snippet("Thing", context_lines=3, max_chars=5000)
    assert res is not None
    assert "source implementation" in res.snippet or "run() { return 7; }" in res.snippet
    assert res.tag.path.endswith("thing.cpp")


def test_symbols_fuzzy_search_finds_out_of_order_letters():
    repo = "unused"
    idx = SymbolIndex(
        repo,
        tag_records=[
            TagMatch(name="SampleCliAdapter", path="x.py", line=1, kind="class"),
            TagMatch(name="Unrelated", path="y.py", line=1, kind="class"),
        ],
    )

    matches = idx.symbols_fuzzy_search("SCA", limit=5)
    assert matches
    assert matches[0].name == "SampleCliAdapter"



def test_symbol_lookup_note_variants():
    from types import SimpleNamespace

    from clogem.context.symbols import symbol_lookup_note

    ok = SimpleNamespace(unavailable_reason=None, ensure_built=lambda: [])
    assert symbol_lookup_note(ok) == ""
    missing = SimpleNamespace(
        unavailable_reason="ctags not found. Install universal-ctags: x",
        ensure_built=lambda: [],
    )
    note = symbol_lookup_note(missing)
    assert "ctags not found" in note and "Install universal-ctags" in note
    other = SimpleNamespace(
        unavailable_reason="Found a ctags that is not Universal Ctags. hint",
        ensure_built=lambda: [],
    )
    assert "not Universal Ctags" in symbol_lookup_note(other)
    assert symbol_lookup_note(None) == ""
