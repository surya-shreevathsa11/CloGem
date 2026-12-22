#!/usr/bin/env python3
"""Set the release version in package.json and pyproject.toml together.

Usage: python scripts/set-version.py 0.2.0

The launcher decides when to reinstall from package.json and the Python package reports the
version from pyproject.toml, so the two must always match (a test fails when they differ).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERSION = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="for example 0.2.0")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="folder holding both files")
    args = ap.parse_args()
    if not VERSION.match(args.version):
        print(f"not a valid version: {args.version!r} (expected x.y.z)", file=sys.stderr)
        return 2
    root = Path(args.root)
    npm_path, py_path = root / "package.json", root / "pyproject.toml"
    npm_text = npm_path.read_text(encoding="utf-8")
    py_text = py_path.read_text(encoding="utf-8")
    if not re.search(r'(?m)^version = "[^"]+"$', py_text):
        print("pyproject.toml has no version line", file=sys.stderr)
        return 2
    data = json.loads(npm_text)
    new_npm = re.sub(r'("version"\s*:\s*")[^"]+(")', rf"\g<1>{args.version}\g<2>", npm_text, count=1)
    new_py = re.sub(r'(?m)^version = "[^"]+"$', f'version = "{args.version}"', py_text, count=1)
    json.loads(new_npm)  # never write a broken package.json
    npm_path.write_text(new_npm, encoding="utf-8")
    py_path.write_text(new_py, encoding="utf-8")
    print(f"{data.get('version')} -> {args.version} in package.json and pyproject.toml")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
