"""The linger wired into the pager: each timed voice turn is logged, then
classed by the fold over the log, and the class is a fact the rules read.

Hermetic: the session's folder, the sessionmail home and every setting sit
under tmp_path (conftest's sandbox HOME). Every time is set apart from one
fixed instant by seconds, never read from the clock.
"""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timedelta, timezone

import pytest

from sessionmail import _layer, _linger, _seat, pager, rules
import _leaves

SID = "11111111-2222-3333-4444-555555555555"
OTHER_SID = "99999999-8888-7777-6666-555555555555"
SEAT_ADDRESS = "eve"
HOST = "hq"
ROOM = f"heard+room@{HOST}"
#: One fixed instant; every turn is so many seconds after it.
BASE = 1_000_000_000
ZONE = timezone(timedelta(hours=2))
_n = 0


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(BASE + seconds, ZONE).isoformat()


@pytest.fixture(autouse=True)
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("SESSIONMAIL_HOME", str(tmp_path / "sessionmail"))
    monkeypatch.setenv("SESSIONMAIL_HOST", HOST)
    monkeypatch.setenv("MAGICDNS_SUFFIX", "tailnet.example")
    monkeypatch.setenv("TM_AGENT_ADDRESS", SEAT_ADDRESS)
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    monkeypatch.delenv(rules.PAGE_RULES_VAR, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    _leaves.pin()


def seat():
    return _seat.resolve()


def me():
    return pager.listener_me(seat(), SID)


def log_path():
    return _seat.linger_path(seat(), SID)


def log_lines() -> list[dict]:
    path = log_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def room_turn(start: float | None, end: float | None = None, *, rule: str | None = None,
              said: str | None = None, mid: str | None = None) -> bytes:
    global _n
    _n += 1
    mid = mid or f"<turn.{_n}@{HOST}>"
    lines = [f"From: Ears <{ROOM}>", f"To: {ROOM}", "Subject: heard",
             f"Message-ID: {mid}", "Ears-Kind: spoken"]
    if start is not None:
        lines.append(f"Ears-Start: {iso(start)}")
        lines.append(f"Ears-End: {iso(start + 3 if end is None else end)}")
    if rule:
        lines.append(f"Ears-Rule: {rule}")
    if said:
        lines.append(f"Ears-Said: {said}")
    return ("\n".join(lines) + "\n\n").encode()


def judge(head: bytes, *, linger=True, when: float = 0):
    seam = pager.linger_seam(seat(), SID, me(), env=dict(os.environ)) if linger else None
    arrived = datetime.fromtimestamp(BASE + when + 100, ZONE)
    return pager.judge_head(head, [rules.built_in()], me(), arrived, mail=head,
                            session=SID, linger=seam)


def session_setting(value) -> None:
    path = _layer.session_settings_dir(SID) / "mail.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"linger": value}))


def call(at: float = 0) -> "rules.Verdict":
    """A turn calling the seat, from AT to AT+3."""
    return judge(room_turn(at, rule=f"{SEAT_ADDRESS}@{HOST}=call"))


def test_linger_pager_call_carries_and_logs_one_line():
    v = call()
    assert (v.action, v.carry, v.rule) == ("wake", True, "carry call:$me")
    assert v.linger == "call"
    assert v.linger_why.startswith("call:")
    assert len(log_lines()) == 1


def test_linger_pager_default_opens_ten_seconds_after_and_shuts_at_forty():
    call(0)                                  # ends at 3
    near = judge(room_turn(13))
    assert (near.linger, near.carry, near.rule) == ("open", True, "carry linger:open")
    far = judge(room_turn(43))
    assert (far.linger, far.action, far.rule) == ("shut", "ride", "ride linger:*")


def test_linger_pager_setting_sixty_opens_the_forty_second_turn():
    session_setting(60)
    call(0)
    assert judge(room_turn(43)).linger == "open"


def test_linger_pager_setting_zero_shuts_the_ten_second_turn():
    session_setting(0)
    call(0)
    assert judge(room_turn(13)).linger == "shut"


def test_linger_pager_own_said_line_opens_with_no_call():
    v = judge(room_turn(10, said=f"{SID}@{HOST}={iso(5)}"))
    assert (v.linger, v.carry, v.rule) == ("open", True, "carry linger:open")


def test_linger_pager_another_sessions_said_line_opens_nothing():
    v = judge(room_turn(10, said=f"{OTHER_SID}@{HOST}={iso(5)}"))
    assert v.linger == "shut"


def test_linger_pager_call_to_another_seat_is_other_and_shuts():
    v = judge(room_turn(0, rule=f"ivan@{HOST}=call"))
    assert (v.linger, v.action) == ("other", "ride")
    assert judge(room_turn(8)).linger == "shut"


def test_linger_pager_standby_rides_and_shuts():
    v = judge(room_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=standby"))
    assert (v.linger, v.action, v.rule) == ("standby", "ride", "ride linger:standby")
    assert judge(room_turn(8)).linger == "shut"


def test_linger_pager_same_mail_twice_is_one_line_and_the_first_class():
    head = room_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call", mid="<twice@hq>")
    first = judge(head)
    again = judge(head)
    changed = judge(room_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=standby", mid="<twice@hq>"))
    assert first.linger == again.linger == changed.linger == "call"
    assert len(log_lines()) == 1


def test_linger_pager_reverse_order_classed_by_own_times():
    call(0)                                  # ends at 3; default linger 30 s
    early, mid, late = room_turn(13), room_turn(25), room_turn(60)
    # Judged latest first: each is placed by its own start, so a turn
    # logged before it but later in time changes nothing.
    assert judge(late).linger == "shut"      # 57 s after the call's end
    assert judge(mid).linger == "open"       # 22 s after it
    assert judge(early).linger == "open"     # 10 s after it
    assert len(log_lines()) == 4
    # Judged again, from the full log, each keeps its class.
    assert [judge(h).linger for h in (early, mid, late)] == ["open", "open", "shut"]


def test_linger_pager_a_day_later_the_call_opens_nothing(monkeypatch):
    session_setting(_linger.KEEP + 3600)
    import sessionmail._settings as host_settings
    monkeypatch.setattr(host_settings, "LINGER_MAX", 10 * _linger.KEEP)
    call(0)
    assert judge(room_turn(_linger.KEEP + 60)).linger == "shut"
    assert any(line["me"] == "call" for line in log_lines())


def test_linger_pager_recent_keeps_a_day():
    turns = [_linger.Turn("a", 0, 1), _linger.Turn("b", 100, 101)]
    closes = [_linger.Close(0), _linger.Close(100)]
    got = _linger.recent(turns, closes, _linger.KEEP + 50)
    assert [t.id for t in got[0]] == ["b"] and [c.at for c in got[1]] == [100]
    got = _linger.recent(turns, closes, _linger.KEEP)
    assert len(got[0]) == 2 and len(got[1]) == 2


def test_linger_pager_plain_mail_wakes_with_no_class_and_no_log():
    head = (f"From: ivan@{HOST}\nTo: {SEAT_ADDRESS}@{HOST}\n"
            f"Message-ID: <plain@{HOST}>\nSubject: hi\n\n").encode()
    v = judge(head)
    assert (v.action, v.rule) == ("wake", "wake to:$me")
    assert v.linger is None
    assert not log_path().exists()


def test_linger_pager_untimed_voice_turn_is_judged_as_today():
    head = room_turn(None, rule=f"{SEAT_ADDRESS}@{HOST}=call")
    v = judge(head)
    assert v == judge(head, linger=False)
    assert v.linger is None
    assert not log_path().exists()


def test_linger_pager_unwritable_folder_judges_as_today(monkeypatch):
    def broken(*a, **k):
        raise OSError("no room")
    monkeypatch.setattr(_seat, "linger_path", broken)
    head = room_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call")
    v = judge(head)
    assert v == judge(head, linger=False)
    assert v.linger is None


def test_linger_pager_a_fold_error_judges_as_today(monkeypatch):
    def broken(*a, **k):
        raise ValueError("bad fold")
    monkeypatch.setattr(_linger, "fold", broken)
    head = room_turn(13)
    assert judge(head) == judge(head, linger=False)


def test_linger_pager_no_seam_no_class_and_no_line():
    v = judge(room_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call"), linger=False)
    assert v.linger is None and v.linger_why == ""
    assert not log_path().exists()


def test_linger_pager_log_beside_verdicts_mode_0600():
    call(0)
    path = log_path()
    assert path.parent == _seat.verdicts_path(seat(), SID).parent
    assert path.name == _linger.LOG_FILE
    assert path.parent == _leaves.session_mail(SID)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_linger_pager_record_and_read_back_the_class():
    v = call(0)
    assert pager.record_verdict(seat(), SID, "<a@hq>", v, pager.LISTEN_BY)
    plain = rules.Verdict("ride", "ride *", rules.BUILT_IN, 12)
    assert pager.record_verdict(seat(), SID, "<b@hq>", plain, pager.LISTEN_BY)
    a, b = _seat.read_verdicts(seat(), SID)
    assert (a["linger"], a["linger_why"]) == ("call", v.linger_why)
    assert "linger" not in b and "linger_why" not in b
    back = pager.verdict_of(a)
    assert (back.linger, back.linger_why) == ("call", v.linger_why)
    assert pager.verdict_of(b).linger is None


def test_linger_pager_own_send_calls_no_seam():
    called = []
    head = (f"From: {SEAT_ADDRESS}@{HOST}\nTo: {ROOM}\nX-Original-To: {ROOM}\n"
            f"X-Session-From: {SID[:pager.SESSION_FROM_CHARS]}\n"
            f"Message-ID: <own@{HOST}>\nEars-Kind: spoken\nEars-Start: {iso(0)}\n\n").encode()
    v = pager.judge_head(head, [rules.built_in()], me(), datetime.fromtimestamp(BASE, ZONE),
                         mail=head, session=SID,
                         linger=lambda facts: called.append(facts) or (facts, None))
    assert v.layer == pager.OWN_LAYER
    assert called == [] and v.linger is None


def test_linger_pager_genuine_note_calls_no_seam(monkeypatch):
    # A note proven genuine (`genuine_note` returns its note) is returned
    # before the seam; the proof itself is pinned in test_pager_note_binding.
    monkeypatch.setattr(pager, "genuine_note", lambda mail, session, arrived: "focus")
    called = []
    head = room_turn(0, rule=f"{SEAT_ADDRESS}@{HOST}=call")
    v = pager.judge_head(head, [rules.built_in()], me(), datetime.fromtimestamp(BASE, ZONE),
                         mail=head, session=SID,
                         linger=lambda facts: called.append(facts) or (facts, None))
    assert v.layer == pager.NOTE_LAYER
    assert called == [] and not log_path().exists()
