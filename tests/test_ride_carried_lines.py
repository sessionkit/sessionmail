"""The ride-along's count line, and the lines it may not swallow.

When GROUP_AFTER or more mails wait for one address, the scoop prints a
count in place of them. A line whose verdict woke the seat is never one of
them: it is printed by its own view, and only rides are counted. A wake
prompt that held only "5 for heard+airpods", with the turn that woke the
seat inside it, cost the seat two calls to find the turn.
"""

from __future__ import annotations

import pytest
from test_pager_listen_judges import batch, rig  # noqa: F401  (rig is a fixture)
from test_pager_notes_and_actions import enqueue

from sessionmail import pager

HEARD = "heard+airpods"
RULES = "carry subject:*hey*\nride *\n"


def _mail_lines(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith("[mail]")]


@pytest.fixture
def heard(rig, monkeypatch):
    """The rig with a seat that carries a line naming it and rides the rest,
    and the burst threshold at its default."""
    monkeypatch.delenv(pager.GROUP_AFTER_VAR, raising=False)
    rig.box()
    rig.session_rules(RULES)
    return rig


def _land(rig, mids: list[str], to: str = HEARD) -> None:
    for mid in mids:
        enqueue(rig, rig.deliver(mid, to=to))


def test_a_carried_line_in_a_burst_is_printed_whole_beside_the_count(heard):
    _land(heard, [f"chunk-{i}@x.invalid" for i in range(pager.GROUP_AFTER)]
          + ["hey-alpha@x.invalid"])
    lines = batch()
    mail = _mail_lines(lines)
    count = [ln for ln in mail if " - `message list` to see them" in ln]
    assert len(count) == 1, lines
    assert count[0].startswith(f"[mail] {pager.GROUP_AFTER} more for {HEARD} - "), count
    assert count[0].endswith(f"(ride {pager.GROUP_AFTER})"), count
    carried = [ln for ln in mail if "hey-alpha" in ln]
    assert len(carried) == 1 and carried[0].endswith("(carry)"), lines
    # given whole: its body follows its own header line
    assert lines[lines.index(carried[0]) + 1] == "> THE BODY", lines


def test_carried_lines_come_first_then_the_rides_and_their_count(heard):
    """The postcard, then the envelopes: a carried line that arrived last
    is printed first."""
    _land(heard, [f"chunk-{i}@x.invalid" for i in range(pager.GROUP_AFTER)]
          + ["hey-last@x.invalid"])
    mail = _mail_lines(batch())
    assert "hey-last" in mail[0] and mail[0].endswith("(carry)"), mail
    assert f"{pager.GROUP_AFTER} more for {HEARD}" in mail[1], mail
    assert len(mail) == 2, mail


def test_a_lone_ride_for_another_address_follows_the_carried_line(heard):
    _land(heard, ["box-ride@x.invalid"], to="atomnote")
    _land(heard, ["hey-alpha@x.invalid"])
    mail = _mail_lines(batch())
    assert len(mail) == 2, mail
    assert "hey-alpha" in mail[0] and mail[0].endswith("(carry)"), mail
    assert "box-ride" in mail[1] and mail[1].endswith("(ride)"), mail


def test_carried_lines_keep_their_arrival_order_among_themselves(heard):
    _land(heard, ["hey-1@x.invalid", "chunk-a@x.invalid", "hey-2@x.invalid"])
    carried = [ln for ln in _mail_lines(batch()) if ln.endswith("(carry)")]
    assert ["hey-1" in carried[0], "hey-2" in carried[1]] == [True, True], carried


def test_a_burst_of_carried_lines_alone_has_no_count(heard):
    _land(heard, [f"hey-{i}@x.invalid" for i in range(pager.GROUP_AFTER)])
    mail = _mail_lines(batch())
    assert len(mail) == pager.GROUP_AFTER, mail
    assert all(ln.endswith("(carry)") for ln in mail), mail


def test_carried_lines_do_not_make_a_burst_of_too_few_rides(heard):
    """GROUP_AFTER mails for one address, one of them carried: the rides
    alone are under the threshold, so there is no count line at all."""
    _land(heard, [f"chunk-{i}@x.invalid" for i in range(pager.GROUP_AFTER - 1)]
          + ["hey-alpha@x.invalid"])
    mail = _mail_lines(batch())
    assert not any("to see them" in ln for ln in mail), mail
    assert len(mail) == pager.GROUP_AFTER, mail


def test_every_carried_line_of_a_burst_is_printed(heard):
    """Four carried and four ridden for one address: four lines and one count."""
    n = pager.GROUP_AFTER
    _land(heard, [m for i in range(n)
                  for m in (f"hey-{i}@x.invalid", f"chunk-{i}@x.invalid")])
    mail = _mail_lines(batch())
    carried = [ln for ln in mail if ln.endswith("(carry)")]
    assert len(carried) == n, mail
    count = [ln for ln in mail if "to see them" in ln]
    assert len(count) == 1 and count[0].endswith(f"(ride {n})"), mail


def test_a_burst_of_rides_alone_is_counted_as_before(heard):
    _land(heard, [f"chunk-{i}@x.invalid" for i in range(pager.GROUP_AFTER + 1)])
    mail = _mail_lines(batch())
    assert mail == [(f"[mail] {pager.GROUP_AFTER + 1} for {HEARD}"
                     f" - `message list` to see them (ride {pager.GROUP_AFTER + 1})")], mail


def test_mails_that_could_not_be_judged_are_never_counted(heard, monkeypatch):
    """An unjudged mail shows no action, and its verdict (UNJUDGED) is a
    wake: the count is decided by the verdict, not by the text shown."""
    def broken(*args, **kwargs):
        raise RuntimeError("a bug in the judge")

    monkeypatch.setattr(pager, "judge_head", broken)
    _land(heard, [f"odd-{i}@x.invalid" for i in range(pager.GROUP_AFTER)])
    lines = batch()
    mail = _mail_lines(lines)
    assert len(mail) == pager.GROUP_AFTER, lines
    assert not any("to see them" in ln for ln in mail), mail
    assert lines.count("> THE BODY") == pager.GROUP_AFTER, lines


def test_with_no_rules_read_and_none_recorded_nothing_is_counted(heard, monkeypatch):
    """No rules read and no verdict recorded: no verdict at all, which fails
    toward waking as the listener does, so every line is its own."""
    from sessionmail import rules

    def broken(*args, **kwargs):
        raise RuntimeError("a bug in parse")

    monkeypatch.setattr(rules, "load_layers", broken)
    _land(heard, [f"chunk-{i}@x.invalid" for i in range(pager.GROUP_AFTER + 1)])
    mail = _mail_lines(batch())
    assert len(mail) == pager.GROUP_AFTER + 1, mail
    assert not any("to see them" in ln for ln in mail), mail


def test_a_carried_line_that_does_not_fit_is_held_with_the_count_behind_it(
        heard, monkeypatch):
    monkeypatch.setattr(pager, "HOOK_CONTEXT_MAX", pager.SCOOP_TAIL_RESERVE + 20)
    _land(heard, [f"chunk-{i}@x.invalid" for i in range(pager.GROUP_AFTER)]
          + ["hey-alpha@x.invalid"])
    lines = batch()
    assert not _mail_lines(lines) or all("held" in ln for ln in _mail_lines(lines)), lines
    assert any(f"{pager.GROUP_AFTER + 1} more held" in ln for ln in lines), lines
    assert len(heard.queued()) == pager.GROUP_AFTER + 1
