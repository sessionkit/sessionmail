"""short_tmp: candidate order, skipping, cleanup, failure.

Everything is faked (no real dir is made), so the result does not depend on
how long this machine's real temp path is.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from _shorttmp import short_tmp

GT = "/fake/gt"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv("SESSIONMAIL_TEST_SHORT_DIR", raising=False)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: GT)
    st = {"tried": [], "made": [], "removed": [], "refuse": {"/tmp"}}

    def fake_mkdtemp(prefix="", dir=None, **kw):
        st["tried"].append(dir)
        if dir in st["refuse"]:
            raise PermissionError("refused")
        d = f"{dir}/{prefix}abcd1234"
        st["made"].append(d)
        return d

    monkeypatch.setattr(tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: None)
    monkeypatch.setattr(os, "rmdir", st["removed"].append)
    return st


def test_tmp_refused_falls_to_gettempdir(env):
    d = short_tmp("t-")
    assert env["tried"] == ["/tmp", GT]
    assert d == f"{GT}/t-abcd1234"


def test_tmp_used_when_it_works(env):
    env["refuse"].clear()
    assert short_tmp("t-") == "/tmp/t-abcd1234"
    assert env["tried"] == ["/tmp"]


def test_override_tried_first(env, monkeypatch):
    monkeypatch.setenv("SESSIONMAIL_TEST_SHORT_DIR", "/ov")
    d = short_tmp("t-")
    assert env["tried"][0] == "/ov"
    assert d == "/ov/t-abcd1234"


def test_too_long_candidate_skipped_and_removed(env, monkeypatch):
    long = "/" + "x" * 120
    monkeypatch.setenv("SESSIONMAIL_TEST_SHORT_DIR", long)
    d = short_tmp("t-")
    assert d == f"{GT}/t-abcd1234"
    assert env["removed"] == [f"{long}/t-abcd1234"]


def test_tail_counts_toward_the_limit(env):
    env["refuse"].clear()
    with pytest.raises(pytest.fail.Exception):
        short_tmp("t-", tail="s" * 100)
    assert env["removed"]


def test_none_fits_is_a_pytest_failure(env, monkeypatch):
    long = "/" + "y" * 120
    monkeypatch.setenv("SESSIONMAIL_TEST_SHORT_DIR", long)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: long + "z")
    with pytest.raises(pytest.fail.Exception, match="set SESSIONMAIL_TEST_SHORT_DIR to"):
        short_tmp("t-")
    assert len(env["removed"]) == len(env["made"]) == 2


def test_the_runners_override_survives_the_hermetic_scrub():
    """conftest's autouse `hermetic` drops every SESSIONMAIL_* before a test
    runs, and every short_tmp call is in a test or a fixture. The fail text
    above names SESSIONMAIL_TEST_SHORT_DIR, so the runner's value must still
    be set there: the probe file checks it, in a pytest of its own."""
    env = dict(os.environ, SESSIONMAIL_TEST_SHORT_DIR="/sm-probe")
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
         str(ROOT / "tests" / "_shorttmp_probe.py")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 passed" in r.stdout, r.stdout
