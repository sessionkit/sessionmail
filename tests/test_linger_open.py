"""The linger opens and runs out, proved by the requirements' names.

Reuses the rig of test_linger_pager.py and test_linger_call_line.py. A time
is seconds from one fixed instant; t=0 is when the named turn ENDS. Wakes is
a verdict action of wake; rides is ride.
"""

from __future__ import annotations

import os
from datetime import datetime

import pytest

from sessionmail import pager

import test_linger_pager as base
from test_linger_pager import (  # noqa: F401  (rig is the autouse fixture)
    BASE, HOST, OTHER_SID, SEAT_ADDRESS, SID, ZONE, iso, judge, rig, room_turn,
)
from test_linger_call_line import call_turn

CALL = f"{SEAT_ADDRESS}@{HOST}=call"


@pytest.fixture(params=["room", "call"])
def turn(request):
    return room_turn if request.param == "room" else call_turn


def at(turn, start, end=None, **kw):
    """A turn from START to END (default 2 s later)."""
    return turn(start, start + 2 if end is None else end, **kw)


def action(turn, start, end=None, *, when=0, **kw) -> str:
    return judge(at(turn, start, end, **kw), when=when).action


def name(turn):
    """The naming turn, ending at t=0."""
    return judge(turn(-3, 0, rule=CALL))


def own_line(turn, end=0):
    return judge(turn(end - 3, end, said=f"{SID}@{HOST}={iso(end)}"))


def with_header(head: bytes, line: str) -> bytes:
    return head.replace(b"\n\n", f"\n{line}\n\n".encode(), 1)


# -- opens on a name -----------------------------------------------------------


def test_linger_opens_on_name_room():
    assert action(room_turn, 0, 3, rule=CALL) == "wake"
    assert action(room_turn, 10) == "wake"


def test_linger_opens_on_name_call_past_the_sixtieth_character():
    words = ("x " * 31 + f"eve, are you there").encode()
    assert len(words) > 60
    head = call_turn(0, 3, rule=CALL)
    assert judge(head + words).action == "wake"
    assert action(call_turn, 10) == "wake"


def test_linger_opens_on_name_call_line_naming_no_seat_rides():
    assert action(call_turn, 0, 3) == "ride"
    assert action(call_turn, 10) == "ride"


# -- opens on the seat's own line ------------------------------------------------


@pytest.mark.parametrize("start,expect", [(20, "wake"), (40, "ride")], ids=["at20", "at40"])
def test_linger_opens_on_own_line_(turn, start, expect):
    own_line(turn)
    assert action(turn, start) == expect


def test_linger_opens_on_own_line_none_listed_opens_nothing():
    assert action(room_turn, -3, 0) == "ride"      # no Ears-Said entry
    assert action(room_turn, 20) == "ride"


# -- a reply needs no name ---------------------------------------------------------


def test_linger_reply_needs_no_name_judged_by_its_start(turn):
    own_line(turn)
    assert action(turn, 20, 70) == "wake"


def test_linger_reply_needs_no_name_two_turns_judged_apart(turn):
    own_line(turn)
    first = at(turn, 10)
    second = at(turn, 50)
    assert judge(first, when=0).action == "wake"
    assert judge(second, when=0).action == "ride"


def test_linger_reply_needs_no_name_unknown_speaker_wakes():
    own_line(room_turn)
    head = with_header(at(room_turn, 10), "Ears-Speaker: unknown@hq")
    assert judge(head).action == "wake"


# -- a split reply wakes -------------------------------------------------------------


def _split(turn):
    own_line(turn)
    assert action(turn, 20, 45) == "wake"


def test_linger_split_reply_wakes_inside_gap(turn):
    _split(turn)
    assert action(turn, 48) == "wake"


def test_linger_split_reply_wakes_not_past_gap(turn):
    _split(turn)
    assert action(turn, 75) == "ride"


def test_linger_split_reply_wakes_one_hop_only(turn):
    _split(turn)
    assert action(turn, 48, 52) == "wake"
    assert action(turn, 55) == "ride"


# -- others talk, no hold ----------------------------------------------------------------


def _run(turn, starts, *, own_at=None, names=None):
    """Judge 2 s turns at STARTS after a name at t=0; the verdicts by start."""
    name(turn)
    out = {}
    for s in starts:
        if own_at is not None and s > own_at and own_at not in out:
            own_line(turn, own_at)
            out[own_at] = None
        kw = {"rule": CALL} if s == names else {}
        out[s] = action(turn, s, **kw)
    return out


def test_linger_others_talk_no_hold_every_eight_seconds(turn):
    got = _run(turn, range(8, 121, 8))
    assert [got[s] for s in (8, 16, 24, 32)] == ["wake"] * 4
    assert {got[s] for s in range(40, 121, 8)} == {"ride"}


def test_linger_others_talk_no_hold_back_to_back(turn):
    starts = list(range(3, 121, 5))
    got = _run(turn, starts)
    first_after = next(s for s in starts if s > 30)
    assert first_after == 33
    assert [s for s in starts if got[s] == "wake"] == [s for s in starts if s <= 33]
    assert got[starts[-1]] == "ride"


def test_linger_others_talk_no_hold_own_line_restarts_the_clock(turn):
    got = _run(turn, range(8, 121, 8), own_at=20)
    assert got[40] == "wake"


def test_linger_others_talk_no_hold_a_name_restarts_the_clock(turn):
    got = _run(turn, range(8, 121, 8), names=24)
    assert got[24] == "wake"
    assert got[48] == "wake"


# -- the linger closes on time ---------------------------------------------------------------


def test_linger_closes_on_time_thirty(turn):
    base.session_setting(30)
    assert name(turn).action == "wake"
    assert action(turn, 40) == "ride"


def test_linger_closes_on_time_one_twenty(turn):
    base.session_setting(120)
    assert name(turn).action == "wake"
    assert action(turn, 40) == "wake"


def test_linger_closes_on_time_zero(turn):
    base.session_setting(0)
    assert name(turn).action == "wake"
    assert action(turn, 40) == "ride"


# -- own session only ------------------------------------------------------------------------------


def judge_as(head: bytes, sid: str, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
    me = pager.listener_me(base.seat(), sid)
    seam = pager.linger_seam(base.seat(), sid, me, env=dict(os.environ))
    arrived = datetime.fromtimestamp(BASE + 100, ZONE)
    from sessionmail import rules
    return pager.judge_head(head, [rules.built_in()], me, arrived, mail=head,
                            session=sid, linger=seam)


def test_linger_own_session_only_each_has_its_own_line(monkeypatch):
    own = room_turn(-3, 0, said=f"{SID}@{HOST}={iso(0)}")
    for sid in (SID, OTHER_SID):
        judge_as(own, sid, monkeypatch)
    nxt = room_turn(10, 12)
    assert judge_as(nxt, SID, monkeypatch).action == "wake"
    assert judge_as(nxt, OTHER_SID, monkeypatch).action == "ride"


def test_linger_own_session_only_a_late_session_is_shut(monkeypatch):
    judge_as(room_turn(-3, 0, rule=CALL), SID, monkeypatch)
    assert judge_as(room_turn(10, 12), OTHER_SID, monkeypatch).action == "ride"
