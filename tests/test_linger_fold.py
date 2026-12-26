"""linger fold: the prototype's 62 timed cases, and the fold, turn_of and log."""
import json
import os
import stat

import pytest

from sessionmail import _linger as L
from sessionmail.rules import Me

CASES = []


def T(i, s, e, me=None): return {"kind": "turn", "id": i, "s": s, "e": e, "me": me}
def S(asked, e): return {"kind": "said", "asked": asked, "e": e}
def B(at, out=False): return {"kind": "back", "at": at, "out": out}


def check(name, events, turn, linger, want):
    CASES.append((name, events, turn, linger, want))


call0 = T("c", -3, 0, "call")
# opens-on-own-line
check("own-line 20", [S(-5, 0)], T("u", 20, 22), 30, "open")
check("own-line 40", [S(-5, 0)], T("u", 40, 42), 30, "shut")
# reply-needs-no-name
check("reply 20-70", [call0], T("u", 20, 70), 30, "open")
check("batch 10", [call0, T("u2", 50, 52)], T("u1", 10, 12), 30, "open")
check("batch 50", [call0, T("u1", 10, 12)], T("u2", 50, 52), 30, "shut")
# split-reply-wakes
p1 = T("p1", 20, 45)
check("split 48", [call0, p1], T("p2", 48, 52), 30, "continue")
check("split 75", [call0, p1], T("p2", 75, 79), 30, "shut")
check("split third", [call0, p1, T("p2", 48, 52)], T("p3", 55, 57), 30, "shut")
# others-talk-no-hold
run1 = [T(f"r{t}", t, t + 2) for t in range(8, 121, 8)]
for t, want in ((8, "open"), (16, "open"), (24, "open"), (40, "shut"), (48, "shut"), (120, "shut")):
    check(f"run1 t={t}", [call0] + run1, T(f"r{t}", t, t + 2), 30, want)
run2 = [T(f"q{t}", t, t + 2) for t in range(8, 121, 5)]
first_after = min(t for t in range(8, 121, 5) if t > 30)
for x in run2:
    t = x["s"]
    want = "open" if t <= 30 else ("continue" if t == first_after else "shut")
    check(f"run2 t={t}", [call0] + run2, x, 30, want)
check("run3 t=40", [call0, S(15, 20)] + run1, T("r40", 40, 42), 30, "open")
run4 = [dict(x, me="call") if x["s"] == 24 else x for x in run1]
check("run4 t=40", [call0] + run4, T("r40", 40, 42), 30, "open")
# closes-on-time
check("close 30", [call0], T("u", 40, 42), 30, "shut")
check("close 120", [call0], T("u", 40, 42), 120, "open")
check("close 0", [call0], T("u", 40, 42), 0, "shut")
check("off: no hop", [call0], T("u", 5, 7), 0, "shut")
# seat-steps-back, setting 120
check("back 40 s later", [call0, B(10)], T("u", 50, 52), 120, "shut")
check("back then call", [call0, B(10), T("c2", 20, 22, "call")], T("u", 30, 32), 120, "open")
check("back then own line", [call0, B(10), S(12, 15)], T("u", 115, 117), 120, "open")
# answer-still-lands, setting 120
a1 = [T("c", -13, -10, "call"), S(-5, 0), B(2)]
check("answer 7", a1, T("u", 7, 9), 120, "answer")
check("answer then 40", a1 + [T("u7", 7, 9)], T("u", 40, 42), 120, "shut")
a2 = [T("c", -13, -10, "call"), S(-3, 4), B(0)]
check("playing 11", a2, T("u", 11, 13), 120, "answer")
check("playing then 44", a2 + [T("u11", 11, 13)], T("u", 44, 46), 120, "shut")
# the live case, 17:13: stepped back, THEN said a line; his next line 7 s later must wake
check("live 17:13", [call0, B(10), S(11, 14)], T("u", 21, 23), 120, "open")
# a turn he was halfway through when the seat stepped back
check("in flight", [call0, B(12)], T("u", 10, 14), 120, "shut")
# steps-right-out
out = [call0, B(10, True)]
check("out 1", out, T("o1", 50, 52), 120, "out")
check("out 2", out + [T("o1", 50, 52)], T("o2", 60, 62), 120, "out")
check("out then call", out + [T("o1", 50, 52)], T("c2", 70, 72, "call"), 120, "call")
check("out, call, then unnamed", out + [T("c2", 70, 72, "call")], T("u", 80, 82), 120, "open")
# user-ends-by-word
check("standby then 40", [call0, T("sb", 5, 7, "standby")], T("u", 47, 49), 120, "shut")
check("standby then 3", [call0, T("sb", 5, 7, "standby")], T("u", 10, 12), 120, "shut")
check("standby to another", [call0, T("sb", 5, 7)], T("u", 47, 49), 120, "open")
# other-name-ends
check("other closes A", [call0, T("b", 5, 7, "other")], T("u", 17, 19), 120, "shut")
check("both named", [call0, T("b", 5, 7, "call")], T("u", 17, 19), 120, "open")
# own-session-only: an heir has no log
check("heir", [], T("u", 5, 7), 30, "shut")


def build(events, turn):
    """Events to Turns: each line rides on the first turn starting at or after its end."""
    tdicts = {}
    for x in events + [turn]:
        if x["kind"] == "turn":
            tdicts[x["id"]] = x
    tdicts[turn["id"]] = turn
    ordered = sorted(tdicts.values(), key=lambda x: x["s"])
    ridden = {k: [] for k in tdicts}
    for x in events:
        if x["kind"] != "said":
            continue
        home = next((t for t in ordered if t["s"] >= x["e"] and t["s"] <= turn["s"]), turn)
        ridden[home["id"]].append(L.Said(x["e"], x["asked"]))
    turns = {k: L.Turn(k, t["s"], t["e"], t["me"], tuple(ridden[k])) for k, t in tdicts.items()}
    closes = [L.Close(x["at"], x["out"]) for x in events if x["kind"] == "back"]
    return list(turns.values()), closes, turns[turn["id"]]


def test_linger_fold_case_count():
    assert len(CASES) == 62


@pytest.mark.parametrize("name,events,turn,linger,want", CASES, ids=[c[0] + f" #{i}" for i, c in enumerate(CASES)])
def test_linger_fold_case(name, events, turn, linger, want):
    turns, closes, t = build(events, turn)
    assert L.fold(turns, closes, t, linger).cls == want


def _t(i, s, e, me=None, said=()):
    return L.Turn(i, s, e, me, tuple(said))


CALL = _t("c", -3, 0, "call")


def test_linger_fold_duplicate_id_ignored():
    u = _t("u", 20, 22)
    dup = _t("c", 19, 21, "call")  # same id as CALL, would be open if read
    assert L.fold([CALL, dup], [], u, 30).cls == "open"
    other = _t("c", 5, 6, "standby")
    assert L.fold([CALL, other], [], u, 30).cls == "open"


def test_linger_fold_order_free():
    ts = [CALL, _t("a", 5, 7), _t("b", 10, 12), _t("d", 40, 42)]
    u = _t("u", 50, 52)
    assert L.fold(ts, [], u, 30) == L.fold(ts[::-1], [], u, 30)


def test_linger_fold_later_turn_changes_nothing():
    u = _t("u", 10, 12)
    before = L.fold([CALL], [], u, 30)
    after = L.fold([CALL, _t("x", 11, 13, "standby"), _t("y", 12, 20, "call")], [], u, 30)
    assert before == after and before.cls == "open"


def test_linger_fold_why_names_class():
    for ts, u, n in (([CALL], _t("u", 10, 12), 30), ([], _t("u", 10, 12), 30), ([], _t("k", 1, 2, "call"), 30)):
        w = L.fold(ts, [], u, n)
        assert w.cls in w.why


def test_linger_fold_open_window():
    w = L.fold([CALL], [], _t("u", 10, 12), 30)
    assert (w.cls, w.anchor, w.by, w.left, w.close) == ("open", 0, "c", 20, None)
    assert "00:00:10" in w.why
    w = L.fold([], [], _t("u", 10, 12, said=[L.Said(0, -5)]), 30)
    assert (w.by, w.left) == ("own line", 20)
    w = L.fold([], [], _t("u", 10, 12, said=[L.Said(0, -5, "L1")]), 30)
    assert w.by == "L1"


def test_linger_fold_answer_close():
    cl = L.Close(2)
    w = L.fold([], [cl], _t("u", 7, 9, said=[L.Said(0, -5)]), 120)
    assert w.cls == "answer" and w.close == cl


def test_linger_fold_shut_out_close():
    w = L.fold([CALL], [L.Close(10, True)], _t("u", 50, 52), 120)
    assert w.cls == "out" and w.close == L.Close(10, True)


ME = Me.of(session="11111111-2222-3333-4444-555555555555", seat="eve", host="hq")
ISO = "2026-12-13T10:00:00+00:00"
EPOCH = 1797156000.0


def hdr(rule=None, **kw):
    h = {"message-id": "<m1@x>", "ears-start": ISO, "ears-end": "2026-12-13T10:00:05+00:00"}
    if rule is not None:
        h["ears-rule"] = rule
    h.update(kw)
    return h


@pytest.mark.parametrize("rule,want", [
    ("eve@hq=call", "call"), ("everyone=everyone", "call"), ("eve@hq=standby", "standby"),
    ("everyone=standby", "standby"), ("ivan@hq=call", "other"),
    ("ivan@hq=call, eve@hq=call", "call"), ("ivan@hq=standby", None),
    ("alice@hq=reply", None), (None, None),
])
def test_linger_fold_turn_of_me(rule, want):
    t = L.turn_of(hdr(rule), ME)
    assert t is not None and t.me == want and t.id == "<m1@x>"


def test_linger_fold_turn_of_times():
    t = L.turn_of(hdr(), ME)
    assert t.end - t.start == 5 and t.start == datetime_epoch(ISO)
    t = L.turn_of({"message-id": "a", "ears-end": ISO}, ME)
    assert t.start == t.end
    t = L.turn_of({"message-id": "a", "ears-start": ISO}, ME)
    assert t.start == t.end
    assert L.turn_of({"message-id": "a"}, ME) is None
    assert L.turn_of({"message-id": "a", "ears-start": "nope", "ears-end": "2026-12-13"}, ME) is None
    t = L.turn_of({"message-id": "a", "ears-start": "bad", "ears-end": ISO}, ME)
    assert t.start == t.end == datetime_epoch(ISO)


def datetime_epoch(s):
    from datetime import datetime
    return datetime.fromisoformat(s).timestamp()


def test_linger_fold_turn_of_said():
    sess = "11111111-2222-3333-4444-555555555555"
    h = hdr("eve@hq=call",
            **{"ears-said": f"{sess}@hq=2026-12-13T09:59:50+00:00, other@hq=2026-12-13T09:59:51+00:00",
               "ears-said-asked": f"{sess}@hq=2026-12-13T09:59:40+00:00, other@hq=2026-12-13T09:59:41+00:00",
               "ears-said-id": f"{sess}@hq=L9"})
    t = L.turn_of(h, ME)
    assert t.said == (L.Said(datetime_epoch("2026-12-13T09:59:50+00:00"),
                             datetime_epoch("2026-12-13T09:59:40+00:00"), "L9"),)
    h["ears-said-asked"] = f"{sess}@hq=junk"
    del h["ears-said-id"]
    assert L.turn_of(h, ME).said[0].asked is None and L.turn_of(h, ME).said[0].id is None


def test_linger_fold_log_roundtrip(tmp_path):
    p = tmp_path / "sub" / L.LOG_FILE
    t = _t("a", 1.5, 2.5, "call", [L.Said(2.0, 1.0, "L"), L.Said(2.4)])
    c = L.Close(3.0, True, "why")
    L.append(p, L.turn_line(t))
    L.append(p, L.close_line(c))
    assert L.read(p) == ([t], [c])
    assert json.loads(p.read_text().splitlines()[0])["said"] == [[2.0, 1.0, "L"], [2.4, None, None]]


def test_linger_fold_log_first_id_wins(tmp_path):
    p = tmp_path / "l"
    L.append(p, L.turn_line(_t("a", 1, 2)))
    L.append(p, L.turn_line(_t("a", 5, 6, "call")))
    assert L.read(p)[0] == [_t("a", 1, 2)]


def test_linger_fold_log_skips_bad_lines(tmp_path):
    p = tmp_path / "l"
    L.append(p, L.turn_line(_t("a", 1, 2)))
    with open(p, "a") as f:
        f.write('[1]\n{"kind":"zzz"}\n{"kind":"turn","id":"b"}\n{"kind":"close","at":4,"out":false,"reas')
    assert L.read(p) == ([_t("a", 1, 2)], [])


def test_linger_fold_log_missing(tmp_path):
    assert L.read(tmp_path / "none") == ([], [])


def test_linger_fold_log_mode(tmp_path):
    p = tmp_path / "d" / "l"
    old = os.umask(0)
    try:
        L.append(p, L.close_line(L.Close(1)))
    finally:
        os.umask(old)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


@pytest.mark.parametrize("linger,want", [(0, "shut"), (30, "open"), (5, "continue")])
def test_linger_fold_linger_setting(linger, want):
    assert L.fold([CALL], [], _t("u", 10, 12), linger).cls == want


def test_linger_fold_classes_and_constants():
    assert (L.GAP, L.TAIL) == (15, 15) and len(L.CLASSES) == 8


def test_linger_fold_continue_one_hop():
    p1 = _t("p1", 20, 45)
    assert L.fold([CALL, p1], [], _t("p2", 48, 52), 30).cls == "continue"
    assert L.fold([CALL, p1, _t("p2", 48, 52)], [], _t("p3", 55, 57), 30).cls == "shut"


def test_linger_fold_no_hop_when_off():
    assert L.fold([CALL], [], _t("u", 5, 7), 0).cls == "shut"


@pytest.mark.parametrize("rule,want", [
    ("everyone=standby, eve@hq=call", "call"),
    ("everyone=everyone, eve@hq=standby", "standby"),
    ("everyone=standby, ivan@hq=call", "standby"),
    ("everyone=everyone, ivan@hq=call", "call"),
    ("ivan@hq=standby, eve@hq=call", "call"),
])
def test_linger_fold_turn_of_own_entry_outranks_everyone(rule, want):
    assert L.turn_of(hdr(rule), ME).me == want


@pytest.mark.parametrize("at", [95, 105])
def test_linger_fold_a_call_undoes_a_step_back_before_or_inside_it(at):
    # a call that ends after a step back undoes it, however the two overlap
    call = L.Turn("c", 100, 110, "call")
    nxt = L.Turn("n", 115, 116)
    assert L.fold([call, nxt], [L.Close(at)], nxt, 30).cls == "open"


def test_linger_fold_a_step_back_inside_an_unnamed_turn_still_shuts_it():
    call = L.Turn("c", 80, 90, "call")
    unnamed = L.Turn("u", 100, 110)
    assert L.fold([call, unnamed], [L.Close(105)], unnamed, 30).cls == "shut"
