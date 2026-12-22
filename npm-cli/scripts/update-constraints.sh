#!/usr/bin/env sh
# Regenerate constraints.txt from a clean install on the OLDEST supported Python, so the pins install on 3.10 and newer (tested on 3.10 and 3.12).
# Run from npm-cli/ before a release:  PYTHON=python3.10 scripts/update-constraints.sh  (then run the tests).
set -eu
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
"${PYTHON:-python3.10}" -m venv "$tmp/venv"
"$tmp/venv/bin/pip" install -q --disable-pip-version-check .
{
  echo "# Pinned versions that Clogem was tested with. The launcher installs with: pip install -c constraints.txt ."
  echo "# Constraints only limit versions; they do not add packages. Generated on the oldest supported Python (3.10) so they install on 3.10 and newer (tested on 3.10 and 3.12)."
  echo "# Regenerate with scripts/update-constraints.sh before a release."
  "$tmp/venv/bin/pip" freeze --exclude clogem
} > constraints.txt
echo "wrote constraints.txt ($(wc -l < constraints.txt) lines)"
