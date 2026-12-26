"""A map we may not read is skipped before postmap runs: postmap's fatal on
one exits only after postfix's one-second sleep. A missing map is kept."""
from __future__ import annotations

import os
import subprocess

import pytest

from sessionmail import _postfix_tool, _seat

root = pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode 000 file")


def test_a_missing_map_is_kept(tmp_path):
    assert not _seat._map_unreadable(f"hash:{tmp_path}/none")


def test_a_hash_map_with_its_db_or_its_source_is_kept(tmp_path):
    (tmp_path / "m.db").write_text("")
    assert not _seat._map_unreadable(f"hash:{tmp_path}/m")
    (tmp_path / "r").write_text("")                           # no r.db: a fake's map
    assert not _seat._map_unreadable(f"hash:{tmp_path}/r")


def test_a_regexp_map_reads_its_own_path(tmp_path):
    (tmp_path / "r").write_text("")
    assert not _seat._map_unreadable(f"regexp:{tmp_path}/r")


@root
def test_a_map_in_a_dir_we_cannot_search_is_unreadable(tmp_path):
    d = tmp_path / "agents"
    d.mkdir()
    (d / "valias").write_text("")
    (d / "valias.db").write_text("")
    d.chmod(0)
    try:
        assert _seat._map_unreadable(f"hash:{d}/valias")
    finally:
        d.chmod(0o700)


@root
def test_a_mode_000_db_with_no_source_is_unreadable(tmp_path):
    db = tmp_path / "m.db"
    db.write_text("")
    db.chmod(0)
    try:
        assert _seat._map_unreadable(f"hash:{tmp_path}/m")
    finally:
        db.chmod(0o600)


@pytest.mark.parametrize("m", ["$virtual_maps", "inline:{a=b}", "hash:relative/m"])
def test_a_map_that_is_not_type_and_absolute_path_is_kept(m):
    assert not _seat._map_unreadable(m)


@root
def test_the_lookup_skips_a_denied_map_without_running_postmap(tmp_path, monkeypatch):
    shut = tmp_path / "shut"
    shut.mkdir()
    (shut / "valias.db").write_text("")
    (tmp_path / "ok.db").write_text("")
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "box/\n", "")

    monkeypatch.setattr(_postfix_tool, "postfix_tool", lambda name: "/fake/postmap")
    monkeypatch.setattr(subprocess, "run", fake_run)
    shut.chmod(0)
    try:
        hit = _seat._postmap_lookup("a@h.example",
                                    [f"hash:{shut}/valias", f"hash:{tmp_path}/ok"])
    finally:
        shut.chmod(0o700)
    assert hit == (f"{tmp_path}/ok", "box/")
    assert calls == [["/fake/postmap", "-q", "a@h.example", f"hash:{tmp_path}/ok"]]
