"""What ends a linger, and that a ride is never lost (linger slice 5).

Every case runs twice: as room turns and as a call's lines (From
`eve-chat@hq`, To `eve@hq`). The rig is imported from the two linger test
files, never copied. Times are seconds from one fixed instant. "Wakes" is a
verdict action of wake (a carry); "rides" is ride.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

import pytest
from click.testing import CliRunner

from sessionmail import _linger, _seat, pager, rules
from sessionmail.pager import cli

import test_linger_pager as base
from test_linger_pager import BASE, HOST, OTHER_SID, SEAT_ADDRESS, SID, ZONE, rig, room_turn  # noqa: F401
from test_linger_call_line import call_turn
from test_pager_listen_judges import SESSION, batch
from test_pager_listen_judges import rig as ride_rig  # noqa: F401  (a fixture)

EVE = f"{SEAT_ADDRESS}@{HOST}"
IVAN = f"ivan@{HOST}"


@pytest.fixture(params=["room", "call"])
def turn(request):
    """A builder: turn(start, rule=..., cc=...) for the room or the call."""
    if request.param == "room":
        return lambda start, rule=None, cc=None: room_turn(start, rule=rule)
    return lambda start, rule=None, cc=None: call_turn(start, rule=rule, cc=cc)


def as_seat(monkeypatch, name: str) -> None:
    sid = SID if name == SEAT_ADDRESS else OTHER_SID
    monkeypatch.setenv("TM_AGENT_ADDRESS", name)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)


def judge_with(head: bytes, layers=None):
    me = pager.listener_me(_seat.resolve(), os.environ["CLAUDE_CODE_SESSION_ID"])
    sid = os.environ["CLAUDE_CODE_SESSION_ID"]
    seam = pager.linger_seam(_seat.resolve(), sid, me, env=dict(os.environ))
    arrived = datetime.fromtimestamp(BASE + 100, ZONE)
    return pager.judge_head(head, layers or [rules.built_in()], me, arrived, mail=head,
                            session=sid, linger=seam)


def wakes(v, cls):
    assert (v.action, v.carry, v.linger) == ("wake", True, cls), v


def rides(v, cls):
    assert (v.action, v.linger) == ("ride", cls), v


def named(turn, start, who=EVE, **kw):
    return turn(start, rule=f"{who}=call", **kw)


# -- a word from the user ends it ---------------------------------------------


def test_linger_user_ends_by_word_standby_rides_and_shuts(turn):
    base.session_setting(120)
    wakes(judge_with(named(turn, 0)), "call")             # ends t=3: linger open
    rides(judge_with(turn(5, rule=f"{EVE}=standby")), "standby")
    rides(judge_with(turn(45)), "shut")                   # 40 s after the standby turn


def test_linger_user_ends_by_word_standby_for_another_seat_leaves_it_open(turn):
    base.session_setting(120)
    wakes(judge_with(named(turn, 0)), "call")
    # the words for ivan are heard by eve's pager: not a step back for eve
    # (the ask gives no verdict for this turn: MEASURED open, a wake)
    wakes(judge_with(turn(5, rule=f"{IVAN}=standby")), "open")
    wakes(judge_with(turn(45)), "open")                   # 40 s later, still open


# -- another name ends it ------------------------------------------------------


@pytest.fixture
def two(monkeypatch, turn):
    """eve's linger open (a turn naming eve at t=0, setting 30); a way to
    judge one head as each seat, each with its own session and log."""
    for who in ("ivan", SEAT_ADDRESS):
        as_seat(monkeypatch, who)
        base.session_setting(30)
    as_seat(monkeypatch, SEAT_ADDRESS)
    wakes(judge_with(named(turn, 0)), "call")

    def as_each(head):
        got = {}
        for who in ("eve", "ivan"):
            as_seat(monkeypatch, who)
            got[who] = judge_with(head)
        return got
    return as_each


def test_linger_other_name_ends_by_a_turn_naming_only_the_other(two, turn):
    first = two(named(turn, 5, IVAN, cc=IVAN))
    wakes(first["ivan"], "call")
    rides(first["eve"], "other")
    second = two(turn(15, cc=IVAN))
    wakes(second["ivan"], "open")
    rides(second["eve"], "shut")


def test_linger_other_name_ends_by_a_turn_naming_both(two, turn):
    first = two(turn(5, rule=f"{EVE}=call,{IVAN}=call", cc=IVAN))
    wakes(first["ivan"], "call")
    wakes(first["eve"], "call")
    second = two(turn(15, cc=IVAN))
    wakes(second["ivan"], "open")
    wakes(second["eve"], "open")


def test_linger_other_name_ends_by_everyone_names_both(two, turn):
    first = two(turn(5, rule="everyone=everyone", cc=IVAN))
    wakes(first["ivan"], "call")
    wakes(first["eve"], "call")
    second = two(turn(15, cc=IVAN))
    wakes(second["ivan"], "open")
    wakes(second["eve"], "open")


# -- sleep beats the linger ----------------------------------------------------


def focus(monkeypatch, mode: str) -> None:
    monkeypatch.setattr(pager, "confirm_focus", lambda *a, **k: "<focus@test.invalid>")
    r = CliRunner().invoke(cli, ["focus", mode], prog_name="pager")
    assert r.exit_code == 0, (r.stdout, r.stderr)


def layers():
    return rules.load_layers(_seat.resolve(), SID)


def test_linger_sleep_stays_asleep_rides_while_asleep(turn, monkeypatch):
    base.session_setting(30)
    wakes(judge_with(named(turn, 0), layers()), "call")
    focus(monkeypatch, "sleep")                           # t=2
    rides(judge_with(turn(10), layers()), "open")         # open, but asleep


def test_linger_sleep_stays_asleep_until_woken_by_off(turn, monkeypatch):
    base.session_setting(30)
    wakes(judge_with(named(turn, 0), layers()), "call")
    focus(monkeypatch, "sleep")                           # t=2
    focus(monkeypatch, "off")                             # t=5
    wakes(judge_with(turn(10), layers()), "open")


# -- a ride is never lost ------------------------------------------------------


def _land(rig, head: bytes, n: int) -> str:
    """The turn as a file in the session's box, linked into its ride queue."""
    box = rig.box()
    name = f"{1000 + n}.M{n:06d}.ends"
    (box / "tmp" / name).write_bytes(head)
    os.rename(box / "tmp" / name, box / "new" / name)
    seat = _seat.resolve()
    _seat.queue_new(seat, SESSION).mkdir(parents=True, exist_ok=True)
    os.link(box / "new" / name, _seat.queue_new(seat, SESSION) / name)
    return name


@pytest.mark.parametrize("step_back", [False, True], ids=["clock", "step_back"])
def test_linger_rides_never_lost_all_four_shown(turn, ride_rig, monkeypatch, step_back):  # noqa: F811
    rig = ride_rig
    monkeypatch.setenv("TM_AGENT_ADDRESS", SEAT_ADDRESS)
    seat = _seat.resolve()
    rig.session_rules("", rules.RULES_FILE)
    path = base._leaves.session_mail(SESSION) / "mail.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"linger": 120 if step_back else 30}))
    me = pager.listener_me(seat, SESSION)
    seam = pager.linger_seam(seat, SESSION, me, env=dict(os.environ))
    arrived = datetime.fromtimestamp(BASE + 100, ZONE)

    def judged(head):
        return pager.judge_head(head, [rules.built_in()], me, arrived, mail=head,
                                session=SESSION, linger=seam)

    def with_words(head, n):
        return head.replace(b"\n\n", f"\nSubject: word {n}\n\nride-word-{n}\n".encode(), 1)

    opener = with_words(named(turn, 0), 0)
    wakes(judged(opener), "call")
    if step_back:                 # the setting is long: only the step back shuts it
        _linger.append(_seat.linger_path(seat, SESSION), _linger.close_line(_linger.Close(BASE + 10)))
    heads = [with_words(turn(t), i + 1) for i, t in enumerate((40, 50, 60))]
    for head in heads:
        rides(judged(head), "shut")
    closer = with_words(named(turn, 70), 4)
    wakes(judged(closer), "call")
    names = [_land(rig, h, i) for i, h in enumerate([*heads, closer])]
    assert len(names) == 4
    lines = batch()
    shown = "\n".join(lines)

    def mark_of(n):
        i = next(k for k, ln in enumerate(lines) if f"ride-word-{n}" in ln)
        header = next(ln for ln in reversed(lines[:i]) if ln.startswith("[heard"))
        return header.rsplit("(", 1)[-1]

    for n in range(1, 5):
        assert f"ride-word-{n}" in shown, shown
    # the three in the order they started; the ride-along puts its carry first
    assert shown.index("ride-word-1") < shown.index("ride-word-2") < shown.index("ride-word-3")
    assert [mark_of(n) for n in (1, 2, 3)] == ["ride)"] * 3, shown
    assert mark_of(4) == "carry)", shown
