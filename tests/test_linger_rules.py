"""linger in the rules: the `linger` fact, the `linger:` condition, and the
built-in linger lines."""
import pytest

from sessionmail import _linger, _voice, rules

SID = "0be1a70e-1111-2222-3333-444455556666"
ME = rules.Me.of(session=SID, seat="eve", host="hq")
ROOM = "heard+room@hq"


def turn(linger, *, to=ROOM, calls=(), draft=False, sender=ROOM, **more):
    headers = {"from": sender, "to": to}
    return rules.Facts(headers, calls=calls, draft=draft, voice=_voice.UNVERIFIED,
                       linger=linger, **more)


def judge(facts, *layers):
    return rules.judge(facts, [*layers, rules.built_in()], ME)


def seat(text):
    got, errors = rules.parse(text, rules.SEAT)
    assert errors == ()
    return rules.Layer(rules.SEAT, got)


@pytest.mark.parametrize("cls", ["open", "answer", "continue"])
def test_linger_rules_open_classes_carry(cls):
    v = judge(turn(cls))
    assert (v.rule, v.carry) == (f"carry linger:{cls}", True)
    assert v.action == "wake"


@pytest.mark.parametrize("cls", ["shut", "out", "other", "call"])
def test_linger_rules_other_classes_ride(cls):
    v = judge(turn(cls))
    assert (v.action, v.rule) == ("ride", "ride linger:*")


def test_linger_rules_standby_rides_and_none_rides_star():
    assert judge(turn("standby")).rule == "ride linger:standby"
    v = judge(turn(None))
    assert (v.action, v.rule) == ("ride", "ride *")


def test_linger_rules_call_lines_wake():
    assert judge(turn("call", calls=("eve@hq",))).rule == "carry call:$me"
    assert judge(turn("call", calls=("everyone",))).rule == "carry call:everyone"
    assert judge(turn("call", calls=("eve@hq",))).action != "ride"


def test_linger_rules_standby_above_call_lines():
    v = judge(turn("standby", calls=("eve@hq",)))
    assert (v.action, v.rule) == ("ride", "ride linger:standby")


@pytest.mark.parametrize("cls", ["shut", "out", "other"])
def test_linger_rules_call_line_not_for_seat_rides(cls):
    v = judge(turn(cls, to="eve@hq", sender="eve@hq"))
    assert (v.action, v.rule) == ("ride", "ride linger:*")


def test_linger_rules_call_line_open_carries():
    v = judge(turn("open", to="eve@hq"))
    assert v.rule == "carry linger:open" and v.carry


def test_linger_rules_plain_direct_mail_wakes():
    f = rules.Facts({"from": "ivan@hq", "to": "eve@hq"})
    v = judge(f)
    assert (v.action, v.rule) == ("wake", "wake to:$me")


def test_linger_rules_operator_beats_linger(tmp_path):
    locked = tmp_path / "etc" / rules.LOCKED_FILE
    locked.parent.mkdir()
    locked.write_text("set operator boss@*\n")
    layers = rules.load_layers("eve", None, {}, home=tmp_path / "home", locked=locked)
    v = rules.judge(turn("shut", sender="boss@hq"), layers, ME)
    assert (v.action, v.rule) == ("wake", "carry! from:$operator")
    v = rules.judge(turn("shut", sender="other@hq"), layers, ME)
    assert v.action == "ride"


def test_linger_rules_focus_sleep_beats_linger():
    sleep = rules.Layer("focus: sleep", rules.parse("ride *", "s")[0], focus="session")
    v = judge(turn("open"), sleep)
    assert (v.action, v.rule) == ("ride", "ride *")


def test_linger_rules_seat_beats_built_in():
    assert judge(turn("open"), seat("ride linger:open")).action == "ride"
    v = judge(turn("shut"), seat("wake linger:shut"))
    assert (v.action, v.rule) == ("wake", "wake linger:shut")


def test_linger_rules_draft_rides():
    v = rules.judge(turn("open", draft=True), [rules.draft_built_in()], ME)
    assert v.action == "ride"
    assert judge(turn("open", draft=True)).action == "ride"


@pytest.mark.parametrize("line", ["carry linger:open", "ride linger:*", "ride linger:o*"])
def test_linger_rules_parse_clean(line):
    got, errors = rules.parse(line, rules.SEAT)
    assert errors == () and len(got) == 1


def test_linger_rules_parse_refusals():
    _, errors = rules.parse("ride linger:$me", rules.SEAT)
    assert [e.reason for e in errors] == ["linger: takes a value, not a variable ('$me')"]
    _, errors = rules.parse("ride linger:nope", rules.SEAT)
    assert [e.reason for e in errors] == [
        f"linger:nope matches no class (want one of: {', '.join(_linger.CLASSES)})"]


def test_linger_rules_none_matches_no_condition():
    got, _ = rules.parse("ride linger:*", rules.SEAT)
    assert not rules.matches(got[0], turn(None), ME)
    assert rules.matches(got[0], turn("shut"), ME)


def test_linger_rules_built_in_is_twelve_lines():
    got, errors = rules.parse(rules.BUILT_IN_TEXT, rules.BUILT_IN)
    assert errors == () and len(got) == 12
    assert rules.BUILT_IN_TEXT.splitlines() == [
        "carry! from:$operator", "ride linger:standby", "carry call:$me",
        "carry call:everyone", "carry linger:open", "carry linger:answer",
        "carry linger:continue", "ride linger:*", "ride priority:non-urgent",
        "carry priority:urgent from:$urgent", "wake to:$me", "ride *"]
    assert rules.Facts({}).linger is None
    assert rules.Facts.from_bytes(b"From: a@hq\n\n").linger is None
