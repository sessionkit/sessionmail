"""The seat's linger verbs: `pager linger` says the state, `pager linger
close` steps back, `pager linger out` steps right out; `pager why` says the
class; a turn classed out that rides is filed with no line and no mark.

Reuses the rig of test_linger_pager.py (hermetic under tmp_path). Every time
is set apart from one fixed instant by seconds; a verb's clock is
`time.time`, monkeypatched. Each case runs as room turns and as a call's lines.
"""

from __future__ import annotations

import json
import os
from datetime import timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from sessionmail import _linger, _seat, pager
from sessionmail.pager import cli

import test_linger_pager as base
from test_linger_call_line import call_turn
from test_linger_pager import (  # noqa: F401  (rig is the autouse fixture)
    BASE, HOST, SEAT_ADDRESS, SID, iso, judge, log_lines, log_path, rig, room_turn, seat,
    session_setting,
)

NAMED = f"{SEAT_ADDRESS}@{HOST}=call"


@pytest.fixture(params=["room", "call"])
def turn(request):
    return room_turn if request.param == "room" else call_turn


def at(monkeypatch, seconds: float) -> None:
    """The verbs' clock, SECONDS after BASE."""
    monkeypatch.setattr(pager.time, "time", lambda: BASE + seconds)


def run(*argv: str):
    return CliRunner().invoke(cli, list(argv), prog_name="pager")


def close(monkeypatch, seconds: float, *, out: bool = False):
    at(monkeypatch, seconds)
    r = run(_linger.VERB, _linger.VERB_OUT if out else _linger.VERB_CLOSE)
    assert r.exit_code == 0, r.output
    return r


def with_said(turn, start: float, *, said: str, asked: str | None = None, **kw) -> bytes:
    head = turn(start, said=said, **kw)
    if asked is not None:
        head = head.replace(b"\n\n", f"\nEars-Said-Asked: {SID}@{HOST}={asked}\n\n".encode(), 1)
    return head


def open_linger(turn, mid: str | None = None):
    """The setting at 120 and a turn naming the seat from 0 to 3."""
    session_setting(120)
    v = judge(turn(0, rule=NAMED, mid=mid))
    assert v.linger == "call"
    return v


# -- steps back ----------------------------------------------------------------


def test_linger_seat_steps_back_close_rides_the_next_unnamed_turn(turn, monkeypatch):
    open_linger(turn)
    before = run("rule", "list")
    r = close(monkeypatch, 10)
    assert "stepped back" in r.output
    after = run("rule", "list")
    assert before.exit_code == after.exit_code == 0
    assert before.output == after.output
    v = judge(turn(50))
    assert (v.linger, v.action) == ("shut", "ride")
    assert log_lines()[-1]["kind"] == "turn"
    assert any(line["kind"] == "close" for line in log_lines())


def test_linger_seat_steps_back_naming_turn_opens_it_again(turn, monkeypatch):
    open_linger(turn)
    close(monkeypatch, 10)
    assert judge(turn(20, rule=NAMED)).linger == "call"       # ends at 23
    v = judge(turn(33))
    assert (v.linger, v.carry) == ("open", True)


def test_linger_seat_steps_back_own_line_asked_after_opens_it(turn, monkeypatch):
    open_linger(turn)
    close(monkeypatch, 10)
    judge(with_said(turn, 16, said=f"{SID}@{HOST}={iso(15)}", asked=iso(12)))
    v = judge(turn(115))
    assert (v.linger, v.carry) == ("open", True)


# -- the answer still lands ----------------------------------------------------


def test_linger_answer_still_lands_after_a_close_that_follows_the_line(turn, monkeypatch):
    session_setting(120)
    judge(with_said(turn, 0.5, said=f"{SID}@{HOST}={iso(0)}", asked=iso(-5)))
    close(monkeypatch, 2)
    v = judge(turn(7))
    assert (v.linger, v.carry) == ("answer", True)
    assert judge(turn(40)).linger == "shut"
    assert judge(turn(40.5)).action == "ride"


def test_linger_answer_still_lands_when_the_line_ends_after_the_close(turn, monkeypatch):
    session_setting(120)
    close(monkeypatch, 0)
    judge(with_said(turn, 4.5, said=f"{SID}@{HOST}={iso(4)}", asked=iso(-2)))
    v = judge(turn(11))
    assert (v.linger, v.carry) == ("answer", True)
    far = judge(turn(44))
    assert (far.linger, far.action) == ("shut", "ride")


# -- steps right out: the ride-along -------------------------------------------


@pytest.fixture
def boxes(tmp_path, monkeypatch):
    """A maildir root under tmp_path, the hooks on, no process table."""
    root = tmp_path / "mail" / "stores"
    root.mkdir(parents=True)
    monkeypatch.setenv("SESSIONMAIL_ROOT", str(root.parent))
    monkeypatch.delenv(pager.GROUP_AFTER_VAR, raising=False)
    monkeypatch.setattr(_seat, "_ps_table", lambda: ({}, {}))
    monkeypatch.setattr(_seat, "idle_seconds", lambda session, now=None: None)
    from sessionmail import _settings
    hooks_on = Path(os.environ["HOME"]) / _settings.RELATIVE
    hooks_on.parent.mkdir(parents=True, exist_ok=True)
    hooks_on.write_text('{"version": 1, "hooks": true}\n')
    box = root / SID
    for d in ("tmp", "new", "cur"):
        (box / d).mkdir(parents=True, exist_ok=True)
    return box


def land(box: Path, head: bytes, subject: str) -> Path:
    """HEAD delivered to BOX with SUBJECT as its subject and its body (a voice
    line is shown by its words), linked into the queue."""
    base._n += 1
    head = head.replace(b"Subject: heard", f"Subject: {subject}".encode())
    head = head.replace(b"Subject: call", f"Subject: {subject}".encode())
    mail = f"X-Original-To: {SID}\n".encode() + head + f"{subject}\n".encode()
    name = f"{BASE}.M{base._n:06d}P{os.getpid()}.verbs"
    (box / "tmp" / name).write_bytes(mail)
    os.rename(box / "tmp" / name, box / "new" / name)
    os.link(box / "new" / name, _seat.queue_new(seat(), SID) / name)
    return box / "new" / name


def batch() -> list[str]:
    r = CliRunner().invoke(cli, ["hook", "batch"], input="{}")
    assert r.exit_code == 0, r.output
    if not r.stdout.strip():
        return []
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"].splitlines()


def _three_then_named(turn, box):
    paths = [land(box, turn(s), f"unnamed-{s}") for s in (50, 60, 70)]
    land(box, turn(80, rule=NAMED), "named-80")
    return paths


def test_linger_steps_right_out_keeps_unnamed_lines_unshown(turn, boxes, monkeypatch):
    open_linger(turn)
    r = close(monkeypatch, 10, out=True)
    assert "stepped right out" in r.output
    paths = _three_then_named(turn, boxes)
    lines = batch()
    text = "\n".join(lines)
    assert "named-80" in text, lines
    assert not any(f"unnamed-{s}" in text for s in (50, 60, 70)), lines
    marks = _seat.marks_path(seat(), SID)
    marked = marks.read_text() if marks.exists() else ""
    for p in paths:
        assert p.exists(), p
        mid = next(ln for ln in p.read_text().splitlines() if ln.startswith("Message-ID:"))
        assert mid.split(":", 1)[1].strip().strip("<>") not in marked


def test_linger_steps_right_out_close_instead_shows_them(turn, boxes, monkeypatch):
    open_linger(turn)
    close(monkeypatch, 10)
    _three_then_named(turn, boxes)
    lines = batch()
    text = "\n".join(lines)
    assert "named-80" in text, lines
    assert all(f"unnamed-{s}" in text for s in (50, 60, 70)), text


# -- the seat sees -------------------------------------------------------------


def test_linger_seat_sees_shut(turn, monkeypatch):
    at(monkeypatch, 10)
    r = run(_linger.VERB)
    assert r.exit_code == 0, r.output
    assert r.output.startswith("pager linger: shut"), r.output
    assert not log_path().exists()


def test_linger_seat_sees_open_until_with_the_opener_and_source(turn, monkeypatch):
    open_linger(turn, mid="<opener@hq>")
    at(monkeypatch, 10)
    r = run(_linger.VERB)
    assert r.exit_code == 0, r.output
    assert "open until" in r.output and "<opener@hq>" in r.output, r.output
    assert _seat.linger(seat(), SID).source in r.output
    assert "mail.json" in r.output


def test_linger_seat_sees_closed_by_this_seat(turn, monkeypatch):
    open_linger(turn)
    close(monkeypatch, 10)
    at(monkeypatch, 12)
    r = run(_linger.VERB)
    assert r.exit_code == 0 and "closed by this seat at" in r.output, r.output


def _why(mid: str, v) -> str:
    assert pager.record_verdict(seat(), SID, mid, v, pager.LISTEN_BY)
    r = run("why", mid)
    assert r.exit_code == 0, r.output
    return r.output.splitlines()[0]


def test_linger_seat_sees_why_open(turn):
    open_linger(turn)
    v = judge(turn(10, mid="<woke@hq>"))
    assert v.carry
    line = _why("<woke@hq>", v)
    assert "; linger: open: " in line, line
    assert line.endswith(v.linger_why), line


def test_linger_seat_sees_why_shut_after_a_step_back(turn, monkeypatch):
    open_linger(turn)
    close(monkeypatch, 10)
    v = judge(turn(50, mid="<rode@hq>"))
    assert v.action == "ride"
    line = _why("<rode@hq>", v)
    assert "; linger: shut: " in line and "step back" in line, line


# -- no session; the line itself -----------------------------------------------


@pytest.mark.parametrize("argv", [[_linger.VERB], [_linger.VERB, _linger.VERB_CLOSE],
                                  [_linger.VERB, _linger.VERB_OUT]])
def test_linger_verbs_no_session_exit_two_and_write_nothing(argv, tmp_path, monkeypatch):
    for var in _seat.SESSION_VARS:
        monkeypatch.delenv(var, raising=False)
    r = run(*argv)
    assert r.exit_code == 2, r.output
    assert not [p for p in tmp_path.rglob(_linger.LOG_FILE)]


def test_linger_state_line_each_state():
    utc = timezone.utc
    src = '"linger": 120 in mail.json'
    t0 = 3600.0                                     # 01:00:00 UTC
    w = _linger.Window("open", t0, "<a@hq>", 100.0)
    assert (_linger.state_line(w, t0 + 20, 120, src, tz=utc)
            == f"open until 01:02:00 (opened by <a@hq>; linger 120s, {src})")
    w = _linger.Window("shut", None, None, None, _linger.Close(t0, False, "lunch"))
    assert _linger.state_line(w, t0 + 5, 120, src, tz=utc) == "closed by this seat at 01:00:00 (lunch)"
    w = _linger.Window("out", None, None, None, _linger.Close(t0, True))
    assert _linger.state_line(w, t0 + 5, 120, src, tz=utc) == "out since 01:00:00"
    w = _linger.Window("shut", t0, "<a@hq>")
    assert _linger.state_line(w, t0 + 500, 120, src, tz=utc) == "shut since 01:02:00"
    w = _linger.Window("shut")
    assert (_linger.state_line(w, t0, 120, src, tz=utc)
            == "shut (no turn or line has opened it)")
    assert _linger.state_line(w, t0, 0, src, tz=utc) == f"off (linger 0, {src})"


def test_linger_state_line_now_window_folds_an_unnamed_turn_at_now():
    turns = [_linger.Turn("<c@hq>", 0, 3, "call")]
    w = _linger.now_window(turns, [], 10, 120)
    assert (w.cls, w.anchor, w.by) == ("open", 3, "<c@hq>")
    w = _linger.now_window(turns, [_linger.Close(5)], 10, 120)
    assert w.cls == "shut" and w.close == _linger.Close(5)


def test_linger_seat_sees_the_same_line_in_status(turn, boxes, monkeypatch):
    open_linger(turn, mid="<opener@hq>")
    at(monkeypatch, 10)
    alone = run(_linger.VERB).output.strip()
    monkeypatch.setattr(pager, "next_arrival_line", lambda *a: "pager: next")
    r = run("status")
    lines = r.stderr.splitlines()
    assert "pager: next" in lines, r.stderr
    want = "linger: " + alone.removeprefix("pager linger: ")
    assert lines[lines.index("pager: next") + 1] == want, r.stderr
