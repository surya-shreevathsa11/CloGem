"""A once-a-day update notice that never blocks start (#64)."""
from __future__ import annotations

import json

from clogem.services import update_check as u

DAY = 24 * 3600


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class Fetcher:
    def __init__(self, latest="0.2.0", fail=False):
        self.latest, self.fail, self.calls = latest, fail, 0

    def __call__(self):
        self.calls += 1
        if self.fail:
            raise OSError("offline")
        return self.latest


def _check(tmp_path, clock, fetcher, current="0.1.9", tty=True, env=None):
    return u.check(
        state_dir=tmp_path, current=current, now=clock, fetch_latest=fetcher, tty=tty, env=env or {},
        background=lambda fn: fn(),  # run the refresh inline so the test can see it
    )


def test_version_comparison_is_numeric():
    assert u.is_newer("0.1.10", "0.1.9") and u.is_newer("1.0.0", "0.9.9")
    assert not u.is_newer("0.1.9", "0.1.9") and not u.is_newer("0.1.8", "0.1.9")
    assert not u.is_newer("0.2.0-beta.1", "0.2.0")


def test_first_run_refreshes_in_the_background_and_shows_nothing_yet(tmp_path):
    fetch, clock = Fetcher(), Clock()
    assert _check(tmp_path, clock, fetch) is None
    assert fetch.calls == 1
    assert json.loads((tmp_path / "update-check.json").read_text())["latest"] == "0.2.0"


def test_next_start_shows_one_line_and_then_not_again_for_a_day(tmp_path):
    fetch, clock = Fetcher(), Clock()
    _check(tmp_path, clock, fetch)
    clock.now += 3600
    line = _check(tmp_path, clock, fetch)
    assert line == "clogem 0.2.0 is available (you have 0.1.9). Run: clogem update"
    clock.now += 3600
    assert _check(tmp_path, clock, fetch) is None
    clock.now += DAY
    assert _check(tmp_path, clock, fetch) is not None


def test_the_cache_is_refreshed_at_most_once_a_day(tmp_path):
    fetch, clock = Fetcher(), Clock()
    _check(tmp_path, clock, fetch)
    clock.now += 3600
    _check(tmp_path, clock, fetch)
    assert fetch.calls == 1
    clock.now += DAY
    _check(tmp_path, clock, fetch)
    assert fetch.calls == 2


def test_up_to_date_or_ahead_shows_nothing(tmp_path):
    fetch, clock = Fetcher("0.1.9"), Clock()
    _check(tmp_path, clock, fetch)
    clock.now += 60
    assert _check(tmp_path, clock, fetch) is None
    assert _check(tmp_path, clock, Fetcher("0.1.0"), current="0.1.9") is None


def test_offline_is_silent_and_not_retried_until_tomorrow(tmp_path):
    fetch, clock = Fetcher(fail=True), Clock()
    assert _check(tmp_path, clock, fetch) is None
    clock.now += 60
    assert _check(tmp_path, clock, fetch) is None
    assert fetch.calls == 1


def test_no_terminal_or_opt_out_means_no_network_and_no_notice(tmp_path):
    fetch, clock = Fetcher(), Clock()
    assert _check(tmp_path, clock, fetch, tty=False) is None
    assert _check(tmp_path, clock, fetch, env={"CLOGEM_NO_UPDATE_CHECK": "1"}) is None
    assert fetch.calls == 0 and not (tmp_path / "update-check.json").exists()


def test_a_corrupt_cache_never_breaks_start(tmp_path):
    (tmp_path / "update-check.json").write_text("{nope")
    assert _check(tmp_path, Clock(), Fetcher()) is None


def test_the_background_refresh_does_not_block_the_caller():
    import threading
    import time

    gate, done = threading.Event(), threading.Event()

    def slow():
        gate.wait(5)
        done.set()

    started = time.perf_counter()
    u.run_in_background(slow)
    assert time.perf_counter() - started < 0.5, "run_in_background must return at once"
    assert not done.is_set()
    gate.set()
    assert done.wait(5)
