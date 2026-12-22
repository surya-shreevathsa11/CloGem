"""Guard: no test may touch the developer's real Clogem state directory."""
import os
import tempfile
from pathlib import Path

from clogem.core.paths import state_dir


def test_state_dir_is_isolated_from_real_home():
    real = Path(os.path.expanduser("~")) / ".local" / "share" / "clogem"
    state = state_dir().resolve()
    assert real.resolve() not in (state, *state.parents)
    assert Path(tempfile.gettempdir()).resolve() in state.parents


def test_legacy_state_dir_does_not_point_at_repo_root():
    assert os.environ.get("CLOGEM_LEGACY_STATE_DIR", None) == ""


def test_pdf_output_dir_is_isolated_per_test():
    out = os.environ.get("CLOGEM_PDF_OUTPUT_DIR")
    assert out
    resolved = Path(out).resolve()
    assert Path(tempfile.gettempdir()).resolve() in resolved.parents
    assert Path(__file__).resolve().parents[1] not in (resolved, *resolved.parents)
