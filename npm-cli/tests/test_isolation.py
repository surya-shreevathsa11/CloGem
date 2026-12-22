"""Guard: no test may touch the developer's real Clogem state directory."""
import os
import tempfile
from pathlib import Path

from clogem.paths import state_dir


def test_state_dir_is_isolated_from_real_home():
    real = Path(os.path.expanduser("~")) / ".local" / "share" / "clogem"
    state = state_dir().resolve()
    assert real.resolve() not in (state, *state.parents)
    assert Path(tempfile.gettempdir()).resolve() in state.parents


def test_legacy_state_dir_does_not_point_at_repo_root():
    assert os.environ.get("CLOGEM_LEGACY_STATE_DIR", None) == ""
