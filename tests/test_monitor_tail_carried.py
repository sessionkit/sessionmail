"""The monitor's wake line says the mail is below when the wake carries it.

On one morning seat, all 93 pager wakes already held the mail, or its
count line, in the wake prompt: the wake turn's prompt hook ran the
ride-along. The line still ended "They ride along on your next tool call;
if not: message list --unread".

- A page whose verdict carries, with its carry stamp written and the prompt
  hook on (the pager, `hooks`, the `ride_along` switch), ends
  MONITOR_TAIL_CARRIED: it is below, and if not, it rides on the next tool
  call. The line is never false: a page that lands in a running turn (a
  page a moment earlier started it) has no prompt hook, and its mail comes
  on the next tool call. Several mails say `They`.
- Anything else keeps the tail it had: hooks off, `set carry off`, no
  session. A page of reminders alone keeps the reminder tail; a mixed page
  keeps its reminder clause.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from sessionmail import _settings, pager, rules
from test_monitor_notice import SID, box, notice, one_line, write  # noqa: F401  (box is a fixture)
from test_pager_monitor import (DEADLINE, WatchedRunner, driven, lines, monitor,  # noqa: F401
                                rig, settle, until)

CARRIED = pager.MONITOR_TAIL_CARRIED
CARRIED_MANY = pager.MONITOR_TAIL_CARRIED_MANY


def _hooks(value: dict) -> None:
    path = Path(os.environ["HOME"]) / _settings.RELATIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, **value}) + "\n")


def _page_once(rig) -> str:
    b = rig.box()
    runner = WatchedRunner()

    def script() -> None:
        assert until(lambda: rig.listening().exists())
        write(b, "tail1@example.invalid")
        assert until(lambda: rig.seen() >= 1 and runner.said() >= 1)
        settle()

    t = driven(script)
    result = monitor(runner=runner)
    t.join(DEADLINE)
    assert result.exit_code == 0, result.stderr
    [line] = lines(result)
    one_line(line)
    return line


# ── the monitor, end to end ─────────────────────────────────────────────

def test_a_carried_page_with_the_prompt_hook_on_says_it_is_below(rig):
    line = _page_once(rig)
    assert line.endswith(f". {CARRIED}"), line
    assert "message list" not in line, line


def test_a_second_page_two_seconds_after_the_first_still_names_the_next_tool_call(rig):
    """The first page starts the wake turn; the second lands in it, with no
    prompt hook, and its mail comes on the next tool call: the line says so."""
    b = rig.box()
    runner = WatchedRunner()

    def script() -> None:
        assert until(lambda: rig.listening().exists())
        write(b, "first@example.invalid")
        assert until(lambda: runner.said() >= 1)
        time.sleep(2.0)
        write(b, "second@example.invalid")
        assert until(lambda: runner.said() >= 2)
        settle()

    t = driven(script)
    result = monitor(runner=runner)
    t.join(DEADLINE)
    assert result.exit_code == 0, result.stderr
    out = lines(result)
    assert len(out) == 2, out
    for line in out:
        one_line(line)
        assert line.endswith("rides on your next tool call"), line


def test_with_hooks_off_the_tail_names_where_to_look(rig):
    _hooks({"hooks": False})
    assert _page_once(rig).endswith(pager.MONITOR_TAIL_STALE)


def test_with_the_ride_along_switch_off_the_tail_names_where_to_look(rig):
    _hooks({"hooks": True, "ride_along": False})
    assert _page_once(rig).endswith(pager.MONITOR_TAIL_STALE)


def test_with_carry_off_the_tail_names_where_to_look(rig):
    """No carry, no stamp: the wake turn's prompt hook has nothing to run."""
    locked = rules.locked_path()
    locked.parent.mkdir(parents=True, exist_ok=True)
    locked.write_text("set carry off\n", encoding="utf-8")
    assert _page_once(rig).endswith(pager.MONITOR_TAIL_STALE)


# ── the line ────────────────────────────────────────────────────────────

def test_a_named_mail_carried_ends_it_is_below(box):
    n = notice([write(box, "c1@example.invalid")], carried=True)
    assert n.line.endswith(f". {CARRIED}"), n.line


def test_carried_wins_over_a_stale_and_a_fresh_ride(box):
    a = write(box, "c2@example.invalid")
    for fresh in (False, True):
        assert notice([a], fresh=fresh, carried=True).line.endswith(CARRIED)


def test_the_count_only_line_carried_ends_it_is_below():
    class A:
        name, path, message_id = "n1", Path("/nonexistent"), "n1@x"

    line = pager.monitor_line([A()], {}, fresh=False, carried=True)
    assert line.startswith("pager: 1 message waiting") and line.endswith(CARRIED), line


def test_several_mails_carried_say_they(box):
    a, b = write(box, "p1@example.invalid"), write(box, "p2@example.invalid")
    n = notice([a, b], carried=True)
    assert n.line.startswith("pager: 2 messages waiting") and n.line.endswith(
        f". {CARRIED_MANY}"), n.line


def test_a_page_of_reminders_alone_keeps_the_reminder_tail(box):
    a = write(box, "r1@example.invalid")
    n = notice([a], carried=True, reminders={a.name: True})
    assert n.line.endswith(pager.MONITOR_TAIL_REMINDER_ONE), n.line


def test_a_mixed_page_carried_keeps_its_reminder_clause(box):
    a, b = write(box, "m1@example.invalid"), write(box, "m2@example.invalid")
    n = notice([a, b], carried=True, reminders={a.name: True})
    assert n.line.endswith(f"{CARRIED_MANY}. Reminders: {pager.MONITOR_TAIL_REMINDER}"), n.line


def test_not_carried_is_todays_line(box):
    a = write(box, "t1@example.invalid")
    assert notice([a]).line == notice([a], carried=False).line
    assert notice([a]).line.endswith(pager.MONITOR_TAIL_STALE)


# ── the gate ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value, on", [
    ({"hooks": True}, True),
    ({"hooks": False}, False),
    ({"hooks": True, "ride_along": False}, False),
])
def test_the_prompt_hook_gate_reads_hooks_and_the_ride_along_switch(rig, value, on):
    _hooks(value)
    assert pager._prompt_hook_on() is on


def test_the_prompt_hook_gate_never_raises(rig, monkeypatch):
    def broken():
        raise RuntimeError("unreadable")

    monkeypatch.setattr(_settings, "read", broken)
    assert pager._prompt_hook_on() is False
