"""The say that ends the turn (`mouth say --over`), the pager's half.

The mouth leaves `<session dir>/turn/over` after an accepted say; the
failure hook writes a failed call's id to `turn/failed`; the batch hook ends
the turn (`{"continue": false, "stopReason": "over"}`) only when every
condition holds, and every main-thread batch and every UserPromptSubmit
removes both marks. Off by default. Every doubt: the turn goes on.

Hermetic: test_pager_hook's `seat` fixture (sandbox HOME, no listener).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from click.testing import CliRunner
from test_pager_hook import SESSION, arm, seat  # noqa: F401  (fixture reused)

from sessionmail import _injectlog, _over, _seat, pager
from sessionmail.pager import cli

TID = "toolu_over_1"
SAY = 'mouth say --voice af_sky --over "*Done*, it is merged."'


def call(command: str = SAY, tid: str = TID, name: str = "Bash") -> dict:
    return {"tool_name": name, "tool_input": {"command": command}, "tool_use_id": tid,
            "tool_response": "u-1"}


def batch_payload(*calls: dict) -> dict:
    return {"session_id": SESSION, "hook_event_name": "PostToolBatch",
            "tool_calls": list(calls) if calls else [call()]}


def turn() -> Path:
    d = _over.turn_dir(SESSION)
    d.mkdir(parents=True, exist_ok=True)
    return d


def mark(at_ns: int | None = None) -> None:
    (turn() / _over.OVER_FILE).write_text(
        json.dumps({"utt": "u-1", "at_ns": time.time_ns() if at_ns is None else at_ns}))


def run_batch(payload: dict | None = None):
    return CliRunner().invoke(cli, ["hook", "batch"], input=json.dumps(payload or batch_payload()))


def stopped(result) -> bool:
    assert result.exit_code == 0, result.output
    outs = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    assert len(outs) <= 1, f"one JSON object per run, got {len(outs)}"
    return bool(outs) and outs[0].get("continue") is False


@pytest.fixture
def over(seat, monkeypatch):  # noqa: F811
    """The switch on, the listener armed, one batch already run (so the
    ride-along stamp exists and predates the mark)."""
    monkeypatch.setenv(_over.VAR, "1")
    arm(seat)
    run_batch({"session_id": SESSION, "hook_event_name": "PostToolBatch",
               "tool_calls": [call("true", tid="toolu_before")]})
    time.sleep(0.01)
    return seat


# ── decide: each condition, false in turn ───────────────────────────────

def ride(**kw):
    r = _injectlog.Ride()
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def verdict(**over_kw):
    kw = {"on": True, "mark": {"utt": "u", "at_ns": 200}, "failed": set(), "ride": ride(), "armed": True, "since_ns": 100}
    payload = over_kw.pop("payload", batch_payload())
    kw.update(over_kw)
    return _over.decide(payload, **kw)


def test_all_true_ends_the_turn():
    assert verdict() == _over.Verdict(True, "over")


@pytest.mark.parametrize("change, why", [
    ({"on": False}, "the over switch is off"),
    ({"payload": batch_payload(call(), call(tid="t2"))}, "the batch is not one tool call"),
    ({"payload": {"tool_calls": []}}, "the batch is not one tool call"),
    ({"payload": batch_payload(call(name="Read"))}, "the one call is not a Bash call"),
    ({"payload": batch_payload(call("mouth say 'done' && date"))}, "not a `mouth say --over`"),
    ({"payload": batch_payload(call("echo --over"))}, "not a `mouth say --over`"),
    ({"mark": None}, "no mark: the say was not accepted"),
    ({"mark": {"utt": "u"}}, "the mark is not this batch's"),
    ({"mark": {"utt": "u", "at_ns": 100}}, "the mark is not this batch's"),
    ({"failed": {TID}}, "the call failed"),
    ({"ride": ride(items=[{"kind": "mail", "view": "count"}])}, "gave or held"),
    ({"ride": ride(held=1)}, "gave or held"),
    ({"ride": ride(past_budget=1)}, "gave or held"),
    ({"ride": ride(capped="give_by")}, "gave or held"),
    ({"ride": ride(looked=False)}, "could not look"),
    ({"armed": False}, "the listener is not armed"),
])
def test_each_condition_false_in_turn_keeps_the_turn(change, why):
    v = verdict(**change)
    assert not v.stop and why in v.why, v


def test_a_failure_mark_for_another_call_blocks_nothing():
    assert verdict(failed={"toolu_from_an_earlier_batch"}).stop


@pytest.mark.parametrize("command", [
    SAY,
    'mouth say --over "x" && date +%s%N',
    'cd /tmp && mouth say --voice af_sky --over "*Yes*, done"',
])
def test_the_command_key_finds_a_flagged_say(command):
    assert _over.OVER_IN_COMMAND.search(command)


@pytest.mark.parametrize("command", [
    'mouth say "done"', "echo --over", 'mouth play --over x', "mouth say --overture x",
])
def test_the_command_key_refuses_anything_else(command):
    assert not _over.OVER_IN_COMMAND.search(command)


# ── the switch ──────────────────────────────────────────────────────────

def test_the_switch_is_off_by_default(seat, monkeypatch):  # noqa: F811
    monkeypatch.delenv(_over.VAR, raising=False)
    sw = _over.switch(None, SESSION)
    assert not sw.on and "no setting says over" in sw.source


@pytest.mark.parametrize("raw, on", [("1", True), ("on", True), ("0", False), ("off", False)])
def test_the_variable_decides_both_ways(seat, monkeypatch, raw, on):  # noqa: F811
    monkeypatch.setenv(_over.VAR, raw)
    assert _over.switch(None, SESSION).on is on


def test_a_junk_variable_is_ignored_and_said(seat, monkeypatch):  # noqa: F811
    monkeypatch.setenv(_over.VAR, "maybe")
    sw = _over.switch(None, SESSION)
    assert not sw.on and any("maybe is ignored" in w for w in sw.ignored)


def test_pager_status_names_the_switch(seat, monkeypatch):  # noqa: F811
    monkeypatch.setenv(_over.VAR, "1")
    line = pager.over_status_line(None, SESSION)
    assert line.startswith("over: on (SESSIONMAIL_OVER=1)"), line


# ── the failure hook ────────────────────────────────────────────────────

def failure(payload: dict):
    return CliRunner().invoke(cli, ["hook", "error"], input=json.dumps(payload))


FAIL = {"session_id": SESSION, "hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
        "tool_input": {"command": "false"}, "tool_use_id": TID, "error": "Exit code 1"}


def test_the_failure_hook_writes_the_id_with_the_switch_on(seat, monkeypatch):  # noqa: F811
    monkeypatch.setenv(_over.VAR, "1")
    r = failure(FAIL)
    assert r.exit_code == 0 and r.output == ""
    assert _over.failed_ids(SESSION) == {TID}
    assert (_over.turn_dir(SESSION) / ".gitignore").read_text().strip() == "*"


def test_the_failure_hook_writes_nothing_with_the_switch_off(seat, monkeypatch):  # noqa: F811
    monkeypatch.delenv(_over.VAR, raising=False)
    r = failure(FAIL)
    assert r.exit_code == 0 and r.output == ""
    assert not _over.turn_dir(SESSION).exists()


def test_the_failure_hook_writes_nothing_inside_a_subagent(seat, monkeypatch):  # noqa: F811
    monkeypatch.setenv(_over.VAR, "1")
    r = failure({**FAIL, "agent_id": "a1"})
    assert r.exit_code == 0 and _over.failed_ids(SESSION) == set()


# ── the batch hook, end to end ──────────────────────────────────────────

def test_a_flagged_say_alone_ends_the_turn_and_both_marks_go(over):
    mark()
    r = run_batch()
    assert stopped(r)
    assert json.loads(r.stdout.splitlines()[0])["stopReason"] == "over"
    assert _over.read_mark(SESSION) is None


def test_the_switch_off_never_ends_the_turn_and_still_removes_the_mark(over, monkeypatch):
    monkeypatch.setenv(_over.VAR, "0")
    mark()
    assert not stopped(run_batch())
    assert _over.read_mark(SESSION) is None


def test_a_mark_older_than_the_last_batch_is_not_obeyed(over):
    mark(at_ns=1)
    assert not stopped(run_batch())


def test_a_failed_say_call_keeps_the_turn(over):
    mark()
    failure(FAIL)
    assert not stopped(run_batch())
    assert _over.failed_ids(SESSION) == set(), "the batch removes the failure mark too"


def test_a_background_say_s_mark_never_ends_a_later_plain_call(over):
    """A say in a background call lands its mark after its
    own batch; the next batch, one good Bash call, must not end the turn."""
    mark()
    assert not stopped(run_batch(batch_payload(call("git status", tid="toolu_next"))))


def test_an_interrupted_turn_s_mark_is_removed_by_the_next_prompt(over):
    """An interrupted turn: the turn is interrupted after the say, before
    its batch hook; the next prompt's UserPromptSubmit removes the mark."""
    mark()
    r = CliRunner().invoke(cli, ["hook", "batch"], input=json.dumps(
        {"session_id": SESSION, "hook_event_name": "UserPromptSubmit", "prompt": "next"}))
    assert r.exit_code == 0
    assert _over.read_mark(SESSION) is None
    assert not stopped(run_batch())


def test_mail_in_the_say_s_batch_keeps_the_turn_and_is_given(over, tmp_path):
    s = _seat.resolve()
    mid = "over-1@hq.session-mail"
    path = tmp_path / "1791800001.M1P1.hq:2,"
    path.write_text(f"From: beta@hq\nTo: {SESSION}@hq\nX-Original-To: {SESSION}@hq\n"
                    f"Subject: a reply\nMessage-ID: <{mid}>\n"
                    "Date: Sun, 09 Jun 2030 12:00:00 +0000\n\nok\n")
    os.link(path, _seat.queue_new(s, SESSION) / path.name)
    mark()
    r = run_batch()
    assert not stopped(r)
    assert "a reply" in json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_a_state_line_rides_in_the_same_object_as_the_stop(seat, monkeypatch):  # noqa: F811
    """The first batch after arming says the listening line; with a mark it
    still ends the turn, the line and the stop in ONE object."""
    monkeypatch.setenv(_over.VAR, "1")
    arm(seat)
    _seat.touch(_seat.resolve(), _seat.RIDE_ALONG_STAMP, SESSION)
    time.sleep(0.01)
    mark()
    r = run_batch()
    assert stopped(r)
    out = json.loads(r.stdout)
    assert out["continue"] is False and "additionalContext" in out["hookSpecificOutput"]


def test_no_listener_keeps_the_turn(seat, monkeypatch):  # noqa: F811
    monkeypatch.setenv(_over.VAR, "1")
    run_batch({"session_id": SESSION, "hook_event_name": "PostToolBatch",
               "tool_calls": [call("true", tid="toolu_before")]})
    time.sleep(0.01)
    mark()
    assert not stopped(run_batch())


def test_a_subagent_s_batch_leaves_the_seat_s_mark_alone(over):
    mark()
    r = CliRunner().invoke(cli, ["hook", "batch"],
                           input=json.dumps({**batch_payload(), "agent_id": "a1"}))
    assert r.exit_code == 0 and r.stdout == ""
    assert _over.read_mark(SESSION) is not None


# ── the review's cases: a blind scoop, an off seat's order, the off stamp ──

def over_rows() -> list[dict]:
    return [r for r in _injectlog.read_rows(SESSION) if r.get("event") == _over.ROW_EVENT]


def test_a_scoop_that_could_not_look_keeps_the_turn(over, monkeypatch):
    """take_queue raises OSError: the scoop says "could not look" and returns
    nothing, which is not the same as giving nothing."""
    def boom(*a, **k):
        raise OSError("queue gone")
    monkeypatch.setattr(_seat, "take_queue", boom)
    mark()
    r = run_batch()
    assert not stopped(r), r.output
    assert over_rows()[-1]["why"] == "the ride-along could not look"


def test_a_scoop_that_raised_never_ends_the_turn(over, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("a bug in the scoop")
    monkeypatch.setattr(_seat, "take_queue", boom)
    mark()
    r = run_batch()
    assert isinstance(r.exception, RuntimeError)
    assert '"continue": false' not in r.stdout
    assert over_rows()[-1] == {**over_rows()[-1], "stop": False, "why": "the ride-along raised"}


def test_an_off_stamp_with_a_live_listener_is_not_armed(over):
    """A seat that stood down with `pager stop` keeps its listening stamp a
    while; the off stamp wins, as the deaf check reads it."""
    s = _seat.resolve()
    (_seat.stamp_dir(s, SESSION) / _seat.OFF_STAMP).touch()
    assert _seat.is_listening(s, SESSION) is not None
    mark()
    assert not stopped(run_batch())
    assert over_rows()[-1]["why"] == "the listener is not armed"


def _order_of_print_and_record(tmp_path, monkeypatch, payload: dict) -> list[str]:
    import click
    s = _seat.resolve()
    path = tmp_path / "1791800002.M1P1.hq:2,"
    path.write_text(f"From: beta@hq\nTo: {SESSION}@hq\nX-Original-To: {SESSION}@hq\n"
                    "Subject: a reply\nMessage-ID: <order-1@hq.session-mail>\n"
                    "Date: Sun, 09 Jun 2030 12:00:00 +0000\n\nok\n")
    os.link(path, _seat.queue_new(s, SESSION) / path.name)
    order: list[str] = []
    real_echo, real_mark = click.echo, _seat.write_mark

    def echo(message=None, *a, **k):
        if isinstance(message, str) and "additionalContext" in message:
            order.append("print")
        return real_echo(message, *a, **k)

    def write_mark(*a, **k):
        order.append("record")
        return real_mark(*a, **k)

    monkeypatch.setattr(click, "echo", echo)
    monkeypatch.setattr(_seat, "write_mark", write_mark)
    r = run_batch(payload)
    assert r.exit_code == 0 and "a reply" in r.stdout, r.output
    return list(dict.fromkeys(order))


def test_an_off_seat_prints_before_it_records(over, monkeypatch, tmp_path):
    """Off by default leaves an off seat's hook as it was: a mail's line is
    printed, then its giving recorded (shown twice, never dropped)."""
    monkeypatch.setenv(_over.VAR, "0")
    mark()
    assert _order_of_print_and_record(tmp_path, monkeypatch, batch_payload()) == ["print", "record"]
    assert over_rows() == []


def test_a_batch_without_the_key_prints_before_it_records(over, monkeypatch, tmp_path):
    order = _order_of_print_and_record(tmp_path, monkeypatch,
                                       batch_payload(call("git status", tid="toolu_plain")))
    assert order == ["print", "record"]
    assert over_rows() == []


def test_each_held_batch_writes_one_over_row(over):
    mark()
    assert stopped(run_batch())
    rows = over_rows()
    assert len(rows) == 1
    assert rows[0]["stop"] is True and rows[0]["why"] == "over"
    assert rows[0]["tool_use_ids"] == [TID] and rows[0]["via"] == "batch"
