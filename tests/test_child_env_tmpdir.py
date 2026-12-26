"""A child built from nothing still gets the test's TMPDIR."""
from __future__ import annotations

import os
import subprocess
import tempfile

from test_postfix_nm_deliver import Db
from test_seat_init import git_env, tools  # noqa: F401
from test_seat_install import scratch  # noqa: F401


def test_git_env_carries_the_temp_dir(git_env):  # noqa: F811
    assert git_env["TMPDIR"] == tempfile.gettempdir()


def test_nm_deliver_env_carries_the_temp_dir(tmp_path):
    assert Db(tmp_path).env["TMPDIR"] == tempfile.gettempdir()


def test_a_child_given_git_env_makes_its_temp_file_there(tmp_path, monkeypatch, request):
    d = tmp_path / "mytmp"
    d.mkdir()
    monkeypatch.setenv("TMPDIR", str(d))
    monkeypatch.setattr(tempfile, "tempdir", None)
    git_env = request.getfixturevalue("git_env")
    r = subprocess.run(["/bin/sh", "-c", 'f=$(mktemp "${TMPDIR:-/tmp}/probe.XXXXXX") && dirname "$f"'],
                       env=git_env, capture_output=True, text=True)
    assert os.path.realpath(r.stdout.strip()) == os.path.realpath(d), r.stderr


def test_scratch_env_carries_the_temp_dir(scratch):  # noqa: F811
    assert scratch["env"]["TMPDIR"] == tempfile.gettempdir()
