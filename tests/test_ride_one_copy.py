"""One copy per Message-ID in a ride-along.

The ears address a turn To heard+room, Cc heard+airpods; a seat subscribed
to both holds two files of one Message-ID, and the ride-along printed both
(in one measured morning, 30% of a seat's hook text).

- In one scoop, one copy per Message-ID is given: the one whose verdict
  woke the seat, else the first. The others are filed as given, `seen`
  with reason `ride-along dup of NAME`, view `dup`, no line.
- Across scoops: a Message-ID whose line was given is not given again; one
  that was only counted is given again when a copy that woke arrives.
- Each copy has its own verdict: the verdict record names its file.
- Message-ID only: an entry with no Message-ID is never a twin.
"""

from __future__ import annotations

import os
import time

import pytest
from click.testing import CliRunner
from test_pager_listen_judges import FQDN, SESSION, batch, rig  # noqa: F401  (rig is a fixture)
from test_pager_notes_and_actions import enqueue

from sessionmail import _seat, pager
from sessionmail.pager import cli

ROOM, AIRPODS = "heard+room", "heard+airpods"
RULES = f"carry to:{AIRPODS}*\nride *\n"
TURN = "turn-1@ears.invalid"


@pytest.fixture
def twins(rig, monkeypatch):
    """A seat that carries what the ears send its device and rides the
    room's copy; the burst threshold at its default."""
    monkeypatch.delenv(pager.GROUP_AFTER_VAR, raising=False)
    rig.box()
    rig.session_rules(RULES)
    return rig


def _mail_lines(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith("[mail]")]


def _land(rig, mid: str, to: str) -> str:
    name = rig.deliver(mid, to=to)
    enqueue(rig, name)
    return name


def _done(rig) -> list[str]:
    d = _seat.ride_dir(rig.seat, SESSION) / _seat.QUEUE_DONE
    return sorted(os.listdir(d)) if d.is_dir() else []


def _marks(rig, mid: str) -> list[tuple[str, str]]:
    return [(m.mark, m.reason) for m in _seat.read_mark_events(rig.seat, SESSION)
            if m.message_id == mid]


def _views(capture: list) -> list[str]:
    return [i["view"] for row in capture for i in row]


# ── one scoop ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("order", [(ROOM, AIRPODS), (AIRPODS, ROOM)])
def test_two_copies_in_one_scoop_give_one_line_with_the_carry(twins, order):
    names = {to: _land(twins, TURN, to) for to in order}
    lines = batch()
    mail = _mail_lines(lines)
    assert len(mail) == 1 and mail[0].endswith("(carry)"), lines
    assert lines.count("> THE BODY") == 1, lines
    assert twins.queued() == [] and set(names.values()) <= set(_done(twins))
    assert ("seen", f"{pager.RIDE_DUP_REASON} of {names[AIRPODS]}") in _marks(twins, TURN)


def test_two_ridden_copies_keep_the_first(twins):
    first = _land(twins, "plain@x.invalid", ROOM)
    _land(twins, "plain@x.invalid", "atomnote")
    mail = _mail_lines(batch())
    assert len(mail) == 1 and mail[0].endswith("(ride)"), mail
    assert ("seen", f"{pager.RIDE_DUP_REASON} of {first}") in _marks(twins, "plain@x.invalid")


def test_a_count_counts_message_ids_not_files(twins):
    """Four turns, each in both boxes, all ridden: one count of four, not
    two counts or a count of eight."""
    twins.session_rules("ride *\n")
    for i in range(pager.GROUP_AFTER):
        _land(twins, f"t{i}@ears.invalid", ROOM)
        _land(twins, f"t{i}@ears.invalid", AIRPODS)
    mail = _mail_lines(batch())
    assert mail == [(f"[mail] {pager.GROUP_AFTER} for {ROOM} - `message list` to see them"
                     f" (ride {pager.GROUP_AFTER})")], mail


def test_mails_with_no_message_id_are_never_twins(twins):
    box = twins.box()
    for n in (1, 2):
        name = f"{int(time.time())}.M9{n}P{os.getpid()}.judge"
        (box / "new" / name).write_bytes(
            f"X-Original-To: {ROOM}\r\nFrom: ears@{FQDN}\r\nTo: {ROOM}@{FQDN}\r\n"
            f"Subject: no id\r\n\r\nTHE BODY\r\n".encode())
        enqueue(twins, name)
    mail = _mail_lines(batch())
    assert len(mail) == 2, mail


# ── across scoops ───────────────────────────────────────────────────────

@pytest.mark.parametrize("order", [(ROOM, AIRPODS), (AIRPODS, ROOM)])
def test_a_copy_whose_line_was_given_is_not_given_again(twins, order):
    _land(twins, TURN, order[0])
    assert len(_mail_lines(batch())) == 1
    _land(twins, TURN, order[1])
    assert _mail_lines(batch()) == []
    assert twins.queued() == []
    assert ("seen", f"{pager.RIDE_DUP_REASON} of a copy given before") in _marks(twins, TURN)


def test_a_counted_copy_is_given_when_its_carried_twin_arrives(twins):
    """Without this, fix 2 would undo fix 1 whenever the room's copy lands a
    batch ahead of the device's."""
    for i in range(pager.GROUP_AFTER - 1):
        _land(twins, f"chunk-{i}@x.invalid", ROOM)
    _land(twins, TURN, ROOM)
    first = _mail_lines(batch())
    assert len(first) == 1 and "to see them" in first[0], first
    assert ("seen", pager.RIDE_COUNTED_REASON) in _marks(twins, TURN)
    _land(twins, TURN, AIRPODS)
    lines = batch()
    mail = _mail_lines(lines)
    assert len(mail) == 1 and mail[0].endswith("(carry)"), lines
    assert "> THE BODY" in lines


def test_a_counted_copy_is_not_counted_again_by_its_ridden_twin(twins):
    for i in range(pager.GROUP_AFTER):
        _land(twins, f"chunk-{i}@x.invalid", ROOM)
    assert len(_mail_lines(batch())) == 1
    _land(twins, "chunk-0@x.invalid", "atomnote")
    assert _mail_lines(batch()) == []


# ── each copy's own verdict ─────────────────────────────────────────────

def test_each_copy_is_read_by_its_own_verdict_not_the_last_written(twins):
    """The listener judged both copies and wrote the room's ride LAST.
    Before fix 2 both copies showed the last verdict, `ride`."""
    from sessionmail import rules
    airpods = _land(twins, TURN, AIRPODS)
    room = _land(twins, TURN, ROOM)
    pager.record_verdict(twins.seat, SESSION, TURN,
                         rules.Verdict("wake", f"carry to:{AIRPODS}*", "session", 1,
                                       carry=True), pager.LISTEN_BY, name=airpods)
    pager.record_verdict(twins.seat, SESSION, TURN,
                         rules.Verdict("ride", "ride *", "session", 2),
                         pager.LISTEN_BY, name=room)
    mail = _mail_lines(batch())
    assert len(mail) == 1 and mail[0].endswith("(carry)"), mail


def test_a_verdict_names_its_copy(twins):
    from sessionmail import rules
    pager.record_verdict(twins.seat, SESSION, TURN, rules.Verdict("ride", None, "x", None),
                         pager.LISTEN_BY, name="1.M1P1.judge")
    record = _seat.read_verdicts(twins.seat, SESSION)[-1]
    assert record["file"] == "1.M1P1.judge"


def test_a_record_written_before_records_named_their_file_still_counts(twins):
    from sessionmail import rules
    _land(twins, TURN, ROOM)
    pager.record_verdict(twins.seat, SESSION, TURN,
                         rules.Verdict("wake", "wake *", "session", 1, carry=True),
                         pager.LISTEN_BY)
    mail = _mail_lines(batch())
    assert len(mail) == 1 and mail[0].endswith("(carry)"), mail


# ── what a seat can ask afterwards ──────────────────────────────────────

def test_pager_why_names_the_copy_given_and_its_twin(twins):
    _land(twins, TURN, ROOM)
    airpods = _land(twins, TURN, AIRPODS)
    batch()
    out = CliRunner().invoke(cli, ["why", TURN]).stdout
    given = [ln for ln in out.splitlines() if ": given at " in ln]
    assert any(ln.endswith(": ride-along") for ln in given), out
    assert any(ln.endswith(f"ride-along dup of {airpods}") for ln in given), out


def test_a_twin_is_an_inject_log_item_with_view_dup(twins, monkeypatch):
    rows: list = []
    real = pager._scoop

    def spy(*args, **kwargs):
        out = real(*args, **kwargs)
        ride = kwargs.get("ride")
        if ride is not None:
            rows.append(list(ride.items))
        return out

    monkeypatch.setattr(pager, "_scoop", spy)
    _land(twins, TURN, ROOM)
    _land(twins, TURN, AIRPODS)
    batch()
    views = _views(rows)
    assert views.count("dup") == 1 and len(views) == 2, rows
    dup = next(i for row in rows for i in row if i["view"] == "dup")
    assert dup["given"] == 0 and dup["id"] == TURN


# ── a recovered entry ───────────────────────────────────────────────────

def _mark_given(rig, mid: str) -> None:
    _seat.write_mark(rig.seat, mid, "seen", SESSION, "2030-06-09T12:00:00+00:00",
                     pager.RIDE_REASON)


def test_a_recovered_entry_already_marked_given_is_given_again(twins):
    """A scoop that died after its marks and before its finish leaves a
    taking directory. Nobody can know its output reached the model, so the
    next scoop gives the entry again: it is never a twin of the past."""
    name = twins.deliver(TURN, to=AIRPODS)
    _mark_given(twins, TURN)
    taking = _seat.ride_dir(twins.seat, SESSION) / f"{_seat.TAKING_PREFIX}{SESSION}.999999999"
    taking.mkdir(parents=True)
    os.link(twins.box() / "new" / name, taking / name)
    lines = batch()
    mail = [ln for ln in _mail_lines(lines) if TURN in ln]
    assert len(mail) == 1 and mail[0].endswith("(carry)"), lines
    assert "> THE BODY" in lines
    reasons = [r for m, r in _marks(twins, TURN) if m == "seen"]
    assert any(r.startswith(f"{pager.RIDE_REASON} recovered from {taking.name}")
               for r in reasons), reasons


def test_the_same_entry_from_the_queue_is_a_twin_of_the_past(twins):
    """The control: not recovered, the same mark makes it a twin."""
    _land(twins, TURN, AIRPODS)
    _mark_given(twins, TURN)
    assert _mail_lines(batch()) == []


def test_through_the_listener_each_copy_is_recorded_under_the_name_the_scoop_reads(twins):
    """Through the real listener: it judges both copies, links
    them into the queue and records each verdict with its file; the scoop
    finds each copy's own record by the same name, and gives one line."""
    from test_pager_listen_judges import later, run

    names: list[str] = []
    later(0.2, lambda: names.extend([twins.deliver(TURN, to=AIRPODS),
                                     twins.deliver(TURN, to=ROOM)]))
    run("--timeout", "2")
    records = [r for r in _seat.read_verdicts(twins.seat, SESSION) if r["message_id"] == TURN]
    assert {r.get("file") for r in records} == set(names), records
    assert sorted(twins.queued()) == sorted(names)
    mail = _mail_lines(batch())
    assert len(mail) == 1 and mail[0].endswith("(carry)"), mail
