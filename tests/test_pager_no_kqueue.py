"""The pager on a platform with no `select.kqueue`, such as Linux.

There the watch under `pager listen` is new/'s mtime, asked every
`_detect.LOOK` seconds, and everything else is what it is anywhere: it
pages, it exits as it does on a Mac, and the hooks ask for the same re-arm.
tests/test_detect.py runs the detector's whole contract over both watches;
here is what only the mtime watch can get wrong, then the pager over it.

Hermetic, as tests/test_pager_listen.py is: a maildir root under tmp_path, a
seat under SESSIONMAIL_HOME, `ps` and claude's age injected. The platform is
simulated by hiding `select.kqueue`, so this runs on any host.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import threading
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from sessionmail import _detect, _seat, _settings, pager, rules
from sessionmail.pager import cli

SESSION = "11111111-2222-3333-4444-555555555555"
CLAUDE = 7_000_001           # a claude that exists only in the injected `ps` table
HOOKS_ON = '{"version": 1, "hooks": true}\n'


@pytest.fixture(autouse=True)
def no_kqueue(monkeypatch):
    """This host, as one without `select.kqueue`."""
    monkeypatch.delattr(select, "kqueue", raising=False)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """One seat, one session, one claude past its grace, nothing listening,
    the hooks ON."""
    root = tmp_path / "mail" / "stores"
    root.mkdir(parents=True)
    monkeypatch.setenv("SESSIONMAIL_ROOT", str(root.parent))
    monkeypatch.setenv("SESSIONMAIL_HOME", str(tmp_path / "sessionmail"))
    monkeypatch.setenv("TM_AGENT_ADDRESS", "alpha")
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    monkeypatch.delenv("EMAIL", raising=False)
    monkeypatch.delenv(_seat.PAGER_VAR, raising=False)
    monkeypatch.delenv(_seat.REQUIRED_VAR, raising=False)
    monkeypatch.setenv(pager.POLL_VAR, "0.05")
    monkeypatch.setenv(pager.MONITOR_SPACING_VAR, "0.05")
    monkeypatch.setattr(_seat, "_ps_table", lambda: ({CLAUDE: 1}, {CLAUDE: "claude"}))
    monkeypatch.setattr(_seat, "_ps_one", lambda pid: ({}, {}))
    monkeypatch.setattr(_seat, "claude_for",
                        lambda session, ps=None, me=None, live=None: CLAUDE)
    monkeypatch.setattr(_seat, "claude_age", lambda pid: 600.0)
    monkeypatch.setattr(_seat, "idle_seconds", lambda session, now=None: None)
    write(Path(os.environ["HOME"]) / _settings.RELATIVE, HOOKS_ON)

    class Rig:
        def __init__(self) -> None:
            self.root = root
            self.seat = _seat.resolve()

        def box(self, name: str = SESSION) -> Path:
            b = root / name
            for d in ("tmp", "new", "cur"):
                (b / d).mkdir(parents=True, exist_ok=True)
            return b

    return Rig()


def maildir(root: Path) -> Path:
    box = root / "box"
    for d in ("tmp", "new", "cur"):
        (box / d).mkdir(parents=True)
    return box


def deliver(box: Path, name: str) -> None:
    """The MDA's move: write under tmp/, rename into new/."""
    (box / "tmp" / name).write_text(
        f"From: beta@example.com\nTo: {SESSION}@example.com\nSubject: probe\n"
        f"Message-ID: <{name}@example>\n\nbody\n")
    os.rename(box / "tmp" / name, box / "new" / name)


def later(seconds: float, fn, *args) -> threading.Thread:
    t = threading.Thread(target=lambda: (time.sleep(seconds), fn(*args)))
    t.start()
    return t


# -- the one capability check -------------------------------------------------

def test_the_banners_words_name_the_watch(monkeypatch):
    assert _detect.has_kqueue() is False
    assert _detect.how() == "new/'s mtime every 0.1s"
    monkeypatch.setattr(select, "kqueue", object, raising=False)
    assert _detect.how() == "kqueue on new/"


def test_nothing_else_spells_the_check_out():
    """`_detect.has_kqueue` is the one home of the test; nobody else asks
    `select` for kqueue by name."""
    src = Path(pager.__file__).resolve().parent
    for path in src.rglob("*.py"):
        if path.name == "_detect.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert 'hasattr(select, "kqueue")' not in text, path
        assert "select.kqueue(" not in text, path


# -- the mtime watch ------------------------------------------------------------
#
# A wait of LONG that ends inside SOON was ended by the change. Both are far
# past what a loaded host costs: how late a real page is, is measured, not
# gated here.

LONG, SOON = 60.0, 20.0


def test_a_file_landing_between_the_look_and_the_wait_ends_the_wait(tmp_path):
    """The mtime is noted before the look, never as the wait begins: noted
    there, this file would sit until the poll."""
    box = maildir(tmp_path)
    watch = _detect._Mtime(box / "new")
    os.utime(box / "new", (1, 1))         # so the landing cannot share a tick
    watch.before_look()
    deliver(box, "between")
    t0 = time.monotonic()
    watch.wait(LONG)
    assert time.monotonic() - t0 < SOON


def test_a_file_that_leaves_ends_the_wait_too(tmp_path):
    box = maildir(tmp_path)
    deliver(box, "claimed")
    os.utime(box / "new", (1, 1))
    watch = _detect._Mtime(box / "new")
    watch.before_look()
    os.rename(box / "new" / "claimed", box / "cur" / "claimed")
    t0 = time.monotonic()
    watch.wait(LONG)
    assert time.monotonic() - t0 < SOON


def test_with_no_change_it_waits_the_whole_time_and_asks_ten_times_a_second(tmp_path, monkeypatch):
    """Bounded, and cheap: one `stat` a LOOK, never a spin."""
    box = maildir(tmp_path)
    watch = _detect._Mtime(box / "new")
    watch.before_look()
    asked: list[object] = []
    real = os.stat

    def counted(path, *a, **kw):
        asked.append(path)
        return real(path, *a, **kw)

    monkeypatch.setattr(_detect.os, "stat", counted)
    t0 = time.monotonic()
    watch.wait(0.55)
    took = time.monotonic() - t0
    monkeypatch.undo()
    assert took >= 0.54, took
    assert 1 <= len(asked) <= 7, asked


def test_two_changes_in_one_tick_of_the_clock_wait_for_the_poll(tmp_path):
    """The one landing the mtime cannot show: the caller's rescan has it."""
    box = maildir(tmp_path)

    def same_tick() -> None:
        before = os.stat(box / "new")
        deliver(box, "unseen")
        os.utime(box / "new", ns=(before.st_atime_ns, before.st_mtime_ns))

    t = later(0.15, same_tick)
    t0 = time.monotonic()
    got = _detect.detect(box, poll=0.5, timeout=LONG)
    took = time.monotonic() - t0
    t.join()
    assert [a.name for a in got] == ["unseen"]
    assert took < SOON, took


def test_a_box_that_goes_mid_wait_raises_and_never_hangs(tmp_path):
    box = maildir(tmp_path)
    t = later(0.2, shutil.rmtree, box)
    with pytest.raises(FileNotFoundError):
        _detect.detect(box, poll=LONG, timeout=LONG)
    t.join()


# -- the pager over it ------------------------------------------------------------

def test_listen_pages_a_mail_that_lands_while_it_waits(rig, monkeypatch):
    """Idle, and the next poll is LONG away: the page is the watch's."""
    monkeypatch.setenv(pager.POLL_VAR, str(LONG))
    monkeypatch.setenv(rules.PAGE_RULES_VAR, "wake *")   # the watch, not the judging
    monkeypatch.setattr(_seat, "idle_seconds", lambda session, now=None: 60.0)
    box = rig.box()
    t = later(0.5, deliver, box, "1.M1P1.test")
    t0 = time.monotonic()
    result = CliRunner().invoke(cli, ["listen", "--timeout", str(LONG)], prog_name="pager")
    took = time.monotonic() - t0
    t.join()
    assert result.exit_code == 0, (result.exit_code, result.output)
    assert result.stdout.strip(), "an exit 0 with no page"
    assert took < SOON, took


def test_the_banner_names_the_watch(rig):
    rig.box()
    result = CliRunner().invoke(cli, ["listen", "--timeout", "0.3"], prog_name="pager")
    assert result.exit_code == _detect.EX_TIMEOUT, result.output
    assert "behind the watch (new/'s mtime every 0.1s)" in result.stderr


def test_the_tellers_name_the_ways_out_as_they_do_anywhere(rig):
    """Nothing listens: the Stop hook asks for the re-arm, the ride-along
    says so, and `pager status` and `pager unmute` name the ways out. Each
    can be obeyed here."""
    r = CliRunner().invoke(cli, ["hook", "stop"], input="{}")
    assert r.exit_code == 2 and r.stderr.strip() == pager.LINE_NOT_LISTENING, r.output
    r = CliRunner().invoke(cli, ["hook", "batch"], input="{}")
    said = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"].splitlines()
    assert said == [pager.LINE_NOT_LISTENING]
    assert f"pager: {pager.LINE_NO_MONITOR}" in pager.status_readings(rig.seat, SESSION)
    r = CliRunner().invoke(cli, ["unmute"], prog_name="pager")
    assert r.output.strip().endswith(pager.LINE_NO_MONITOR), r.output
