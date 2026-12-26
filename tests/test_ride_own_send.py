"""A session's own send never rides back to it.

A seat that files to a store it is subscribed to, or writes its own
`+memory`, gets its own mail back: in one measured morning, 60% of the mail
text the pager gave a seat, and one wake. The seat already holds every word.

- A mail whose X-Session-From is the reading session's, whose From is this
  seat's, and which came through any address but the session's own, rides
  as `own send`, before the rules: no rule, not even `wake!`, pages on it.
- The ride-along files it with no line, no characters and NO MARK (view
  `own`), never counted: it was never given, and a mark would read as a
  giving to every reader of marks, so another copy of the same Message-ID
  would be filed as a twin or kept from paging.
- Anything in doubt is judged by the rules: another session of the same
  seat (a predecessor and its heir), the session header with another
  sender, and a mail the session sent to its own address.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from click.testing import CliRunner
from test_pager_listen_judges import (  # noqa: F401  (rig is a fixture)
    EX_PAGE, EX_TIMEOUT, FQDN, SESSION, batch, later, rig, run)
from test_pager_notes_and_actions import enqueue

from sessionmail import _seat, _why, pager, rules
from sessionmail.pager import cli

SEAT = "alpha"
OWN = f"X-Session-From: {SESSION}\r\n"
MINE = f"{SEAT}@{FQDN}"


@pytest.fixture
def seat(rig, monkeypatch):
    """The rig on the built-in rules, the burst threshold at its default."""
    monkeypatch.delenv(pager.GROUP_AFTER_VAR, raising=False)
    rig.box()
    return rig


def _land(rig, mid: str, *, to: str = "atomnote", sender: str = MINE,
          extra: str = OWN) -> str:
    name = rig.deliver(mid, to=to, sender=sender, extra=extra)
    enqueue(rig, name)
    return name


def _mail_lines(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith("[mail]")]


def _named(lines: list[str], mid: str) -> list[str]:
    return [ln for ln in lines if mid in ln]


def _marks(rig, mid: str) -> list[tuple[str, str]]:
    return [(m.mark, m.reason) for m in _seat.read_mark_events(rig.seat, SESSION)
            if m.message_id == mid]


def _done(rig) -> list[str]:
    d = _seat.ride_dir(rig.seat, SESSION) / _seat.QUEUE_DONE
    return sorted(os.listdir(d)) if d.is_dir() else []


# ── the ride-along ──────────────────────────────────────────────────────

@pytest.mark.parametrize("to", ["atomnote", f"{SEAT}+memory", SEAT])
def test_an_own_send_is_filed_with_no_line_and_no_mark(seat, to):
    """Through a store it files to, its own `+memory`, or its seat box."""
    name = _land(seat, "own-1@x.invalid", to=to)
    lines = batch()
    assert not _named(lines, "own-1@x.invalid"), lines
    assert _marks(seat, "own-1@x.invalid") == []
    assert seat.queued() == [] and name in _done(seat)


def test_an_own_send_beside_other_mail_takes_no_line_of_its_own(seat):
    _land(seat, "own-2@x.invalid")
    _land(seat, "theirs-2@x.invalid", sender=f"beta@{FQDN}", extra="")
    mail = _mail_lines(batch())
    assert len(mail) == 1 and "s theirs-2" in mail[0], mail


def test_own_sends_are_never_counted(seat):
    """GROUP_AFTER own sends and fewer rides for one address: no count line,
    and each ride keeps its own line."""
    n = pager.GROUP_AFTER
    for i in range(n):
        _land(seat, f"own-{i}@x.invalid")
    for i in range(n - 1):
        _land(seat, f"ride-{i}@x.invalid", sender=f"beta@{FQDN}", extra="")
    mail = _mail_lines(batch())
    assert not any("to see them" in ln for ln in mail), mail
    assert len(mail) == n - 1, mail


def test_an_own_send_is_an_inject_log_item_with_view_own(seat, monkeypatch):
    rows: list = []
    real = pager._scoop

    def spy(*args, **kwargs):
        out = real(*args, **kwargs)
        ride = kwargs.get("ride")
        if ride is not None:
            rows.append(list(ride.items))
        return out

    monkeypatch.setattr(pager, "_scoop", spy)
    _land(seat, "own-3@x.invalid")
    batch()
    items = [i for row in rows for i in row]
    assert [(i["id"], i["view"], i["given"]) for i in items] == [
        ("own-3@x.invalid", "own", 0)], rows


def test_pager_why_says_this_session_sent_it_and_names_no_giving(seat):
    _land(seat, "own-4@x.invalid")
    batch()
    out = CliRunner().invoke(cli, ["why", "own-4@x.invalid"]).stdout
    assert "ride - this session sent it" in out and "no mark" in out, out
    assert ": given at " not in out, out


# ── no mark: a copy it is meant to get still comes ─────────────────────

def test_the_store_copy_first_does_not_hide_the_copy_to_its_own_address(seat):
    """Two copies of one mail are judged apart: through a store it is an
    own send; through the session's own address it is meant to come back.
    The store's copy a batch first must not file the other as a twin."""
    _land(seat, "both-1@x.invalid")
    assert not _named(batch(), "s both-1")
    _land(seat, "both-1@x.invalid", to=SESSION)
    mail = [ln for ln in batch() if "s both-1" in ln]
    assert len(mail) == 1 and mail[0].endswith("(carry)"), mail


def test_a_forged_own_send_does_not_hide_the_mail_whose_id_it_carries(seat):
    """A forgery with another mail's Message-ID, landing a batch earlier,
    is filed; the real mail is given when it comes."""
    _land(seat, "victim-1@x.invalid")
    batch()
    _land(seat, "victim-1@x.invalid", sender=f"beta@{FQDN}", extra="")
    assert _named(batch(), "s victim-1")


def test_a_forged_own_send_in_the_same_batch_does_not_hide_it(seat):
    _land(seat, "victim-2@x.invalid")
    _land(seat, "victim-2@x.invalid", sender=f"beta@{FQDN}", extra="")
    assert len([ln for ln in batch() if "s victim-2" in ln]) == 1


def test_an_own_send_counts_in_no_reader_of_marks(seat):
    """Never given, so never not done, and never twice."""
    _land(seat, "own-5@x.invalid")
    batch()
    events = _seat.read_mark_events(seat.seat, SESSION)
    since = datetime.now().astimezone() + timedelta(days=1)
    assert _seat.overdue_ids(events, {}, SESSION, since) == {}
    assert "own-5@x.invalid" not in _seat.given_since(events, SESSION, datetime.min.replace(
        tzinfo=timezone.utc))
    assert "own-5@x.invalid" not in pager._ride_given(events)


def test_a_verdict_the_listener_recorded_is_read_back_by_the_batch(seat):
    """The path a real seat takes: the listener judges the arrival first
    (and does not page on it); the batch reads that verdict, not a new one."""
    seat.stopped()
    later(0.2, lambda: seat.deliver("rec-1@x.invalid", to=f"{SEAT}+memory",
                                    sender=MINE, extra=OWN))
    assert run("--timeout", "1").exit_code == EX_TIMEOUT
    assert len(seat.queued()) == 1, "the listener queued it for the ride-along"
    records = [r for r in pager.verdicts_for(seat.seat, SESSION, "rec-1@x.invalid")]
    assert records and all(r.get("by") == pager.LISTEN_BY for r in records), records
    assert records[-1].get("layer") == pager.OWN_LAYER, records
    assert not _named(batch(), "s rec-1")
    assert [r.get("by") for r in pager.verdicts_for(seat.seat, SESSION,
                                                     "rec-1@x.invalid")] == [pager.LISTEN_BY]


# ── judged by the rules: anything in doubt ──────────────────────────────

def test_another_session_of_the_seat_is_given_its_mail(seat):
    """A predecessor and its heir share the seat: the mail one sends the
    other must reach it."""
    _land(seat, "heir-1@x.invalid", to=f"{SEAT}+memory", extra="X-Session-From: sess-b\r\n")
    assert _named(batch(), "s heir-1"), "a line for the other session's mail"


def test_the_session_header_with_another_sender_is_not_an_own_send(seat):
    _land(seat, "other-1@x.invalid", sender=f"beta@{FQDN}")
    assert _named(batch(), "s other-1")


def test_a_mail_the_session_sends_to_its_own_address_is_judged_by_the_rules(seat):
    """A note to itself, a timer: it means to get it back."""
    _land(seat, "self-1@x.invalid", to=SESSION)
    mail = [ln for ln in batch() if "s self-1" in ln]
    assert len(mail) == 1 and mail[0].endswith("(carry)"), mail


def test_a_short_session_header_is_not_a_prefix_match(seat):
    _land(seat, "short-1@x.invalid", extra=f"X-Session-From: {SESSION[:3]}\r\n")
    assert _named(batch(), "s short-1")


# ── the listener: it never pages ────────────────────────────────────────

@pytest.mark.parametrize("extra, code", [(OWN, EX_TIMEOUT), ("", EX_PAGE)])
def test_not_even_a_wake_bang_pages_on_an_own_send(seat, extra, code):
    """The control (no session header) pages on the same mail."""
    seat.session_rules("wake! *\n")
    seat.stopped()
    later(0.2, lambda: seat.deliver("bang-1@x.invalid", to=f"{SEAT}+memory",
                                    sender=MINE, extra=extra))
    result = run("--timeout", "1")
    assert result.exit_code == code, (result.stdout, result.stderr)


def test_an_own_send_never_promotes_to_a_page():
    assert not pager.promotes(pager._own_verdict())
    assert pager.action_text(pager._own_verdict()) == "ride: own send"


def test_with_no_session_nothing_is_an_own_send():
    facts = rules.Facts.from_bytes(
        f"From: {MINE}\r\nTo: atomnote@{FQDN}\r\n{OWN}\r\n".encode())
    me = rules.Me.of(session="", seat=SEAT, host=FQDN)
    assert not pager.own_send(facts, me, "")
    assert pager.own_send(facts, rules.Me.of(session=SESSION, seat=SEAT, host=FQDN), SESSION)


def test_the_why_layer_is_one_name_in_both_modules():
    assert pager.OWN_LAYER == _why.OWN_LAYER == "own send"


def test_after_an_own_send_is_filed_the_copy_to_its_own_address_pages(seat):
    """The listener's never-twice check reads marks: with none written for
    the own send, the copy the session is meant to get still pages."""
    _land(seat, "both-2@x.invalid")
    batch()
    seat.stopped()
    later(0.2, lambda: seat.deliver("both-2@x.invalid", to=SESSION))
    result = run("--timeout", "3")
    assert result.exit_code == EX_PAGE, (result.stdout, result.stderr)
