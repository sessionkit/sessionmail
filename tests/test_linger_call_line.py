"""A call's line is voice: the bridge's From (`SEAT-chat@HOST`) is UNVERIFIED
voice when marked, and the linger classes it as it classes a room turn.

Reuses the rig of test_linger_pager.py (hermetic under tmp_path).
"""

from __future__ import annotations

from email.parser import BytesParser
from email.policy import default as default_policy

import pytest

from sessionmail import _parsers, _voice
from sessionmail._voice import PLAIN, UNVERIFIED, recognise

import test_linger_pager as base
from test_linger_pager import (  # noqa: F401  (rig is the autouse fixture)
    HOST, OTHER_SID, SEAT_ADDRESS, SID, iso, judge, log_lines, rig, room_turn,
)

ENV = {"SESSIONMAIL_HOST": HOST, "MAGICDNS_SUFFIX": "example.ts.net"}
BRIDGE_FROM = f"{SEAT_ADDRESS}-chat@{HOST}"


def call_turn(start, end=None, *, rule=None, said=None, mid=None, cc=None,
              kind=True) -> bytes:
    base._n += 1
    mid = mid or f"<call.{base._n}@{HOST}>"
    lines = [f"From: Eve <{BRIDGE_FROM}>", f"To: {SEAT_ADDRESS}@{HOST}"]
    if cc:
        lines.append(f"Cc: {cc}")
    lines += ["Subject: call", f"Message-ID: {mid}"]
    if kind:
        lines += ["Ears-Kind: spoken", "Ears-Source: call"]
    if start is not None:
        lines += [f"Ears-Start: {iso(start)}",
                  f"Ears-End: {iso(start + 3 if end is None else end)}"]
    if rule:
        lines.append(f"Ears-Rule: {rule}")
    if said:
        lines.append(f"Ears-Said: {said}")
    return ("\n".join(lines) + "\n\n").encode()


def _msg(sender, *fields):
    raw = "\r\n".join([f"From: {sender}", "To: eve@hq", *fields]) + "\r\n\r\nhi\r\n"
    return BytesParser(policy=default_policy).parsebytes(raw.encode())


def _boom(_msg):
    raise AssertionError("the signed seam must not be asked")


# -- recognise ---------------------------------------------------------------


def test_linger_call_line_marked_bridge_is_unverified_and_never_asks_signed():
    v = recognise(_msg(BRIDGE_FROM, "Ears-Kind: spoken"), ENV, _boom)
    assert v.state == UNVERIFIED and v.voice is False and v.unverified
    assert v.reason == _voice.UNVERIFIED_BRIDGE_REASON


def test_linger_call_line_marked_bridge_at_the_fqdn_is_unverified():
    v = recognise(_msg("eve-chat@hq.example.ts.net", "Ears-Kind: spoken"), ENV, _boom)
    assert v.state == UNVERIFIED


def test_linger_call_line_unmarked_bridge_is_plain():
    assert recognise(_msg(BRIDGE_FROM), ENV, _boom).state == PLAIN


@pytest.mark.parametrize("sender", ["-chat@hq", "eve-chat+x@hq", "eve-chat@elsewhere",
                                    "eve-chat@hq.other.net", "eve@hq"])
def test_linger_call_line_marked_not_the_bridge_is_plain(sender):
    assert recognise(_msg(sender, "Ears-Kind: spoken"), ENV, _boom).state == PLAIN


def test_linger_call_line_is_bridge_shape():
    hosts = ("hq", "hq.example.ts.net")
    assert _voice._is_bridge("eve-chat@hq", hosts)
    assert _voice._is_bridge("eve-chat@HQ.example.ts.net", hosts)
    assert not _voice._is_bridge("-chat@hq", hosts)
    assert not _voice._is_bridge("eve-chat+x@hq", hosts)
    assert not _voice._is_bridge("eve-chat", hosts)
    assert not _voice._is_bridge("eve+x-chat@hq", hosts)


def test_linger_call_line_keeper_is_as_today():
    keeper = _msg("heard+room@hq", "Ears-Kind: spoken")
    assert recognise(keeper, ENV, lambda m: True).state == _voice.TRUSTED
    assert recognise(keeper, ENV).reason == _voice.UNVERIFIED_REASON


def test_linger_call_line_calls_of_a_marked_bridge_line():
    m = _msg(BRIDGE_FROM, "Ears-Kind: spoken", "Ears-Rule: eve@hq=call")
    assert _parsers.calls(m, ENV) == ("eve@hq",)
    plain = _msg(BRIDGE_FROM, "Ears-Rule: eve@hq=call")
    assert _parsers.calls(plain, ENV) == ()


# -- every linger case again, room and call ------------------------------------


@pytest.fixture(params=["room", "call"])
def turn(request):
    return room_turn if request.param == "room" else call_turn


def mycall(turn, at=0, **kw):
    return judge(turn(at, rule=f"{SEAT_ADDRESS}@{HOST}=call", **kw))


def test_linger_call_line_call_carries_and_logs_one_line(turn):
    v = mycall(turn)
    assert (v.action, v.carry, v.rule) == ("wake", True, "carry call:$me")
    assert v.linger == "call" and v.linger_why.startswith("call:")
    assert len(log_lines()) == 1


def test_linger_call_line_default_opens_ten_seconds_after_and_shuts_at_forty(turn):
    mycall(turn)
    near = judge(turn(13))
    assert (near.linger, near.carry, near.rule) == ("open", True, "carry linger:open")
    far = judge(turn(43))
    assert (far.linger, far.action, far.rule) == ("shut", "ride", "ride linger:*")


def test_linger_call_line_setting_sixty_opens_the_forty_second_turn(turn):
    base.session_setting(60)
    mycall(turn)
    assert judge(turn(43)).linger == "open"


def test_linger_call_line_setting_zero_shuts_the_ten_second_turn(turn):
    base.session_setting(0)
    mycall(turn)
    assert judge(turn(13)).linger == "shut"


def test_linger_call_line_own_said_line_opens_with_no_call(turn):
    v = judge(turn(10, said=f"{SID}@{HOST}={iso(5)}"))
    assert (v.linger, v.carry, v.rule) == ("open", True, "carry linger:open")


def test_linger_call_line_another_sessions_said_line_opens_nothing(turn):
    v = judge(turn(10, said=f"{OTHER_SID}@{HOST}={iso(5)}"))
    assert (v.linger, v.rule) == ("shut", "ride linger:*")


def test_linger_call_line_call_to_another_seat_is_other_and_shuts(turn):
    v = judge(turn(0, rule=f"ivan@{HOST}=call"))
    assert (v.linger, v.action, v.rule) == ("other", "ride", "ride linger:*")
    assert judge(turn(8)).linger == "shut"


def test_linger_call_line_standby_rides_and_shuts(turn):
    v = judge(turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=standby"))
    assert (v.linger, v.action, v.rule) == ("standby", "ride", "ride linger:standby")
    assert judge(turn(8)).linger == "shut"


def test_linger_call_line_same_mail_twice_is_one_line_and_the_first_class(turn):
    first_head = turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call", mid="<twice@hq>")
    first = judge(first_head)
    again = judge(first_head)
    changed = judge(turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=standby", mid="<twice@hq>"))
    assert first.linger == again.linger == changed.linger == "call"
    assert len(log_lines()) == 1


def test_linger_call_line_reverse_order_classed_by_own_times(turn):
    mycall(turn)
    early, mid, late = turn(13), turn(25), turn(60)
    assert judge(late).linger == "shut"
    assert judge(mid).linger == "open"
    assert judge(early).linger == "open"
    assert len(log_lines()) == 4
    assert [judge(h).linger for h in (early, mid, late)] == ["open", "open", "shut"]


def test_linger_call_line_a_day_later_the_call_opens_nothing(turn, monkeypatch):
    from sessionmail import _linger
    base.session_setting(_linger.KEEP + 3600)
    import sessionmail._settings as host_settings
    monkeypatch.setattr(host_settings, "LINGER_MAX", 10 * _linger.KEEP)
    mycall(turn)
    assert judge(turn(_linger.KEEP + 60)).linger == "shut"
    assert any(line["me"] == "call" for line in log_lines())


def test_linger_call_line_untimed_turn_is_judged_as_today(turn):
    head = turn(None, rule=f"{SEAT_ADDRESS}@{HOST}=call")
    v = judge(head)
    assert v == judge(head, linger=False)
    assert v.linger is None and not base.log_path().exists()


def test_linger_call_line_a_fold_error_judges_as_today(turn, monkeypatch):
    from sessionmail import _linger

    def broken(*a, **k):
        raise ValueError("bad fold")
    monkeypatch.setattr(_linger, "fold", broken)
    head = turn(13)
    assert judge(head) == judge(head, linger=False)


def test_linger_call_line_no_seam_no_class_and_no_line(turn):
    v = judge(turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call"), linger=False)
    assert v.linger is None and v.linger_why == ""
    assert not base.log_path().exists()


def test_linger_call_line_a_call_by_name_still_carries_when_shut(turn):
    # the clamp: a call is carried, never started, from unverified voice
    v = mycall(turn)
    assert v.carry is True and v.rule == "carry call:$me"


# -- a guest's copy -------------------------------------------------------------


@pytest.fixture
def ivan(monkeypatch):
    monkeypatch.setenv("TM_AGENT_ADDRESS", "ivan")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OTHER_SID)


def test_linger_call_line_guest_named_is_woken(ivan):
    v = judge(call_turn(0, rule=f"ivan@{HOST}=call", cc=f"ivan@{HOST}"))
    assert (v.action, v.carry, v.rule, v.linger) == ("wake", True, "carry call:$me", "call")


def test_linger_call_line_guest_open_ten_seconds_after_own_call(ivan):
    judge(call_turn(0, rule=f"ivan@{HOST}=call", cc=f"ivan@{HOST}"))
    v = judge(call_turn(13, cc=f"ivan@{HOST}"))
    assert (v.linger, v.carry, v.rule) == ("open", True, "carry linger:open")


def test_linger_call_line_guest_turn_naming_only_the_seat_is_other(ivan):
    v = judge(call_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call", cc=f"ivan@{HOST}"))
    assert (v.linger, v.action, v.rule) == ("other", "ride", "ride linger:*")


# -- a chat message is not voice -------------------------------------------------


def test_linger_call_line_unmarked_chat_mail_wakes_by_to_me():
    v = judge(call_turn(None, kind=False))
    assert (v.action, v.rule, v.linger) == ("wake", "wake to:$me", None)
    v = judge(call_turn(0, kind=False, rule=f"{SEAT_ADDRESS}@{HOST}=call"))
    assert (v.rule, v.linger) == ("wake to:$me", None)
