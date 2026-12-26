"""postfix_tool: postconf/postmap found in /usr/sbin-like dirs off PATH."""
from __future__ import annotations

import stat
from pathlib import Path

import pytest

from sessionmail import _maildir, _postfix_tool, _seat
from sessionmail._postfix_tool import postfix_missing, postfix_tool


def stub(d: Path, name: str, body: str = "") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_text("#!/bin/sh\n" + body + "\n")
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    return f


@pytest.fixture
def bare(tmp_path, monkeypatch):
    """PATH holds nothing useful; POSTFIX_DIRS is an empty tmp dir."""
    empty = tmp_path / "empty"
    empty.mkdir()
    dirs = tmp_path / "sbin"
    dirs.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(_postfix_tool, "POSTFIX_DIRS", (str(dirs),))
    return dirs


def test_found_on_given_path(tmp_path, bare):
    s = stub(tmp_path / "bin", "postmap")
    assert postfix_tool("postmap", str(tmp_path / "bin")) == str(s)


def test_found_in_postfix_dirs(bare):
    s = stub(bare, "postconf")
    assert postfix_tool("postconf") == str(s)


def test_non_executable_skipped(bare):
    f = bare / "postmap"
    f.write_text("x")
    f.chmod(0o644)
    assert postfix_tool("postmap") is None


def test_missing_names(bare):
    assert postfix_missing().startswith("postconf and postmap not found on PATH or in ")
    stub(bare, "postconf")
    assert postfix_missing().startswith("postmap not found")
    (bare / "postconf").unlink()
    stub(bare, "postmap")
    assert postfix_missing().startswith("postconf not found")
    stub(bare, "postconf")
    assert postfix_missing() is None


def test_box_via_map_uses_postfix_dirs(tmp_path, bare, monkeypatch):
    from sessionmail import _host
    base = tmp_path / "base"
    for s in ("new", "cur", "tmp"):
        (base / "store" / "foobar" / s).mkdir(parents=True)
    stub(bare, "postconf", f'''case "$2" in
virtual_mailbox_maps) echo "hash:/fake/vmailbox";;
virtual_mailbox_base) echo "{base}";;
esac''')
    stub(bare, "postmap", 'echo "store/foobar/"')
    found = _seat.box_via_map("foobar")
    assert found is not None
    assert found[0] == base / "store" / "foobar"
    assert _host.live() in found[1]


def test_resolve_box_says_could_not_ask(tmp_path, bare, monkeypatch):
    monkeypatch.setenv("SESSIONMAIL_ROOT", str(tmp_path / "mail"))
    monkeypatch.setenv("TM_AGENT_ADDRESS", "alpha")
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    with pytest.raises(_maildir.NoSuchBox) as e:
        _maildir.resolve_box("foobar", {"PATH": str(tmp_path / "empty"),
                                        "HOME": str(tmp_path / "home")})
    assert "could not ask postfix" in str(e.value)
    assert "row delivers" not in str(e.value)


def test_puller_local_dir_uses_postfix_dirs(tmp_path, bare):
    from types import SimpleNamespace

    from sessionmail import _puller
    cfg = SimpleNamespace(local_domain="host", vmailbox="hash:/fake/vmailbox",
                          mail_root=tmp_path / "mail")
    assert _puller.local_dir(cfg, "alpha") is None     # no postmap anywhere: None, no raise
    stub(bare, "postmap", 'echo "agents/alpha/"')
    assert _puller.local_dir(cfg, "alpha") == tmp_path / "mail" / "agents" / "alpha"
