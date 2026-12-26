"""The worker fence's two marks (hermetic suites design v2, Lever B2), run on this file's samples."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.needs_localhost
def test_sample_localhost():
    pass


@pytest.mark.needs_host
def test_sample_host():
    pass


def test_sample_plain():
    pass


def _run(hermetic: bool):
    env = dict(os.environ)
    env.pop("HERMETIC", None)
    if hermetic:
        env["HERMETIC"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "-p", "no:xdist",
         "--strict-markers", "-k", "sample", str(Path(__file__).resolve())],
        cwd=ROOT, env=env, capture_output=True, text=True)


def test_hermetic_skips_each_mark_and_names_it():
    r = _run(True)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "1 passed, 2 skipped" in out, out
    assert "needs_localhost: HERMETIC=1" in out, out
    assert "needs_host: HERMETIC=1" in out, out


def test_without_hermetic_all_three_run():
    r = _run(False)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "3 passed" in out, out
