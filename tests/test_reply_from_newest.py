"""SM-1066: the `send -r` From: lookup reads new/ and the newest names first,
and when copies of one Message-ID tie, the DM copy wins.

`message._reply_from` finds the parent in the session box, then the seat
box, by `_sender.find_parents`: notmuch first, then a walk for what the
index has not seen. A reply's parent has usually just arrived, so it is the
walk that answers, and in the filesystem's own order (APFS: a hash of the
name) it read about half the box: 28,668 of 41,925 heads for the newest file
in cur/, enough to time out a caller with a 5 s send limit.

Every count here is HEADS READ (a spy on `_sender._head`, or
`ParentBudget.heads`), never seconds. notmuch is kept off PATH, so every
lookup is the unindexed walk. The files are created in a shuffled order, so
no filesystem's creation order can line up with the name order by luck.

The tie rule (changes/reply-dm-copy-tie, PROPOSED): newest first; after the first match only the same-second
siblings are read; among them the copy whose X-Original-To reaches the
session id (the DM copy) wins. Copies a second or more apart are not ties:
the newest wins, with no DM preference.
"""
from __future__ import annotations

import calendar
import inspect
import os
import random
from pathlib import Path

import pytest

from sessionmail import _maildir, _sender, message

SID = "0e56fb2f-0000-4000-8000-00000000abcd"
SEAT = "alpha"
BASE = calendar.timegm((2030, 6, 9, 0, 0, 0))     # 2030-06-09T00:00:00Z


@pytest.fixture
def boxes(tmp_path, monkeypatch):
    """A session with a seat word AND a session id, a mail root, no notmuch."""
    monkeypatch.setenv("CLAUDE_CODE_AGENT", "Alpha")
    monkeypatch.delenv("TM_AGENT_ADDRESS", raising=False)
    monkeypatch.delenv("EMAIL", raising=False)
    monkeypatch.setenv("SESSIONMAIL_ROOT", str(tmp_path / "mail"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    empty = tmp_path / "no-notmuch"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))      # the walk answers, never the index
    for box in (SID, SEAT):
        for sub in ("tmp", "new", "cur"):
            (_maildir.root() / box / sub).mkdir(parents=True, exist_ok=True)
    return tmp_path


@pytest.fixture
def heads(monkeypatch):
    """Every path `_sender._head` reads, in order."""
    read: list[str] = []
    real = _sender._head

    def spy(path, *a, **kw):
        read.append(str(path))
        return real(path, *a, **kw)

    monkeypatch.setattr(_sender, "_head", spy)
    return read


def name_for(sec: int, n: int, cur: bool) -> str:
    """postfix virtual(8) shape; a reader's move to cur/ appends `:2,S`."""
    name = f"{sec}.V100000fI{0x1000 + n:x}M{n:06d}.alpha"
    return name + ":2,S" if cur else name


def mail(mid: str, original_to: str, n: int = 0) -> str:
    return ("\n".join([f"X-Original-To: {original_to}",
                       "From: someone@example.invalid",
                       f"To: {original_to}@example.invalid",
                       "Date: Sun, 09 Jun 2030 00:00:00 +0000",
                       f"Subject: line {n}",
                       f"Message-ID: <{mid}>"]) + "\n\nbody\n")


def plant(box: str, n_cur: int, n_new: int, original_to: str = SEAT,
          seed: int = 1066) -> dict[str, list[Path]]:
    """N_CUR files in cur/, then N_NEW newer ones in new/, one second apart,
    each with its own Message-ID `m<i>@x`. Written in a SHUFFLED order."""
    d = _maildir.box_dir(box)
    plan = []
    for i in range(n_cur + n_new):
        in_new = i >= n_cur
        plan.append((d / ("new" if in_new else "cur") / name_for(BASE + i, i, not in_new),
                     mail(f"m{i}@x", original_to, i)))
    order = list(plan)
    random.Random(seed).shuffle(order)
    for path, raw in order:
        path.write_text(raw)
    return {"cur": [p for p, _ in plan[:n_cur]], "new": [p for p, _ in plan[n_cur:]]}


def walk_order(root: Path) -> list[str]:
    """The filesystem's own visiting order, as `find_messages` takes it
    when not asked for the newest first."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "tmp" and not d.startswith(".")]
        if os.path.basename(dirpath) in ("new", "cur"):
            out += [os.path.join(dirpath, f) for f in filenames]
    return out


# ── the name's epoch second ───────────────────────────────────────────────

@pytest.mark.parametrize("name,second", [
    ("1792109180.V100000fI129dcf5fM288561.alpha", "1792109180"),        # postfix
    ("1792109180.V100000fI129dcf5fM288561.alpha:2,S", "1792109180"),    # moved to cur/
    ("1792109180.M288561P4242Q7R1a2b.alpha", "1792109180"),             # the drop
    ("msg1", ""),
    ("abc.def", ""),
    ("", ""),
])
def test_epoch_second_is_the_names_delivery_second(name, second):
    assert _sender.epoch_second(name) == second


# ── the order: new/ first, newest names first, nothing skipped ────────────

def test_a_parent_in_new_is_the_first_head_read(boxes, heads):
    """The just-arrived case: the parent is the newest file, still in new/."""
    planted = plant(SID, 2000, 300)
    parent = planted["new"][-1]
    mid = f"m{2299}@x"
    assert message._reply_from(mid, "declared") == (SEAT, "")
    # one head to find it, one for its X-Original-To (message.py, _reply_from)
    assert len(heads) == 2 and heads == [str(parent), str(parent)]
    budget = _sender.ParentBudget(seconds=1e9)
    got = _sender.find_parents(_maildir.box_dir(SID), {mid}, os.environ,
                               budget=budget, newest=True)
    assert got == {mid: str(parent)}
    assert budget.heads == 1


def test_the_newest_parent_in_cur_costs_new_plus_one(boxes, heads):
    """A reader has moved it to cur/: new/ is read first, then the newest name."""
    planted = plant(SID, 2000, 3)
    mid = f"m{1999}@x"
    parent = planted["cur"][-1]
    assert message._reply_from(mid, "declared") == (SEAT, "")
    assert len(heads) == 3 + 1 + 1          # new/, the parent, its X-Original-To
    budget = _sender.ParentBudget(seconds=1e9)
    got = _sender.find_parents(_maildir.box_dir(SID), {mid}, os.environ,
                               budget=budget, newest=True)
    assert got == {mid: str(parent)}
    assert budget.heads == 3 + 1


def test_new_is_read_before_cur_whatever_order_the_filesystem_lists(boxes, monkeypatch, heads):
    """new/ first is the walk's own rule, not the filesystem's luck. APFS
    happens to list `new` before `cur`, so the tests above would pass without
    the rule there; another filesystem may list `cur` first. Here the listing
    is forced to put cur/ first, and the just-arrived parent in new/ is still
    the first head read."""
    real = os.walk

    def cur_first(top, *a, **kw):
        for dirpath, dirnames, filenames in real(top, *a, **kw):
            dirnames.sort()                    # cur, new, tmp: cur/ first
            yield dirpath, dirnames, filenames

    monkeypatch.setattr(_sender.os, "walk", cur_first)
    planted = plant(SID, 2000, 3)
    parent = planted["new"][-1]
    mid = f"m{2002}@x"
    # the forced listing really does put cur/ first, so this is not vacuous
    assert "/cur/" in walk_order(_maildir.box_dir(SID))[0]
    budget = _sender.ParentBudget(seconds=1e9)
    got = _sender.find_parents(_maildir.box_dir(SID), {mid}, os.environ,
                               budget=budget, newest=True)
    assert got == {mid: str(parent)}
    assert budget.heads == 1
    heads.clear()
    assert message._reply_from(mid, "declared") == (SEAT, "")
    assert heads == [str(parent), str(parent)]


def test_the_oldest_parent_is_still_found_and_answers_the_same(boxes, heads):
    """The worst case moves to the oldest file. It is still read and found:
    the order is a search order, nothing is skipped."""
    planted = plant(SID, 500, 3)
    mid = "m0@x"
    budget = _sender.ParentBudget(seconds=1e9)
    got = _sender.find_parents(_maildir.box_dir(SID), {mid}, os.environ,
                               budget=budget, newest=True)
    assert got == {mid: str(planted["cur"][0])}
    assert budget.heads == 503
    assert message._reply_from(mid, "declared") == (SEAT, "")


def test_an_absent_parent_still_reads_every_file_and_falls_back(boxes, heads):
    plant(SID, 200, 3)
    plant(SEAT, 0, 0)
    sender, why = message._reply_from("nowhere@x", "declared")
    assert sender == "declared"
    assert "is not in this session's boxes" in why
    assert len(heads) == 203


@pytest.mark.parametrize("which", ["new", "newest-cur", "oldest", "middle"])
def test_with_one_copy_the_file_and_from_are_what_the_old_order_finds(boxes, which):
    """One copy per Message-ID: only the number of heads read may change, never
    the file found or the From: it gives. Today's order is the default walk."""
    planted = plant(SID, 400, 5, original_to=SID)
    i = {"new": 404, "newest-cur": 399, "oldest": 0, "middle": 211}[which]
    mid = f"m{i}@x"
    d = _maildir.box_dir(SID)
    old = _sender.find_parents(d, {mid}, os.environ)
    new = _sender.find_parents(d, {mid}, os.environ, newest=True)
    assert old == new and old[mid] in map(str, planted["cur"] + planted["new"])
    assert message._reply_from(mid, "declared") == (SID, "")


def test_a_name_off_the_maildir_format_is_read_not_skipped(boxes):
    plant(SID, 50, 2)
    odd = _maildir.box_dir(SID) / "cur" / "msg1"
    odd.write_text(mail("odd@x", SID))
    assert message._reply_from("odd@x", "declared") == (SID, "")


# ── the tie rule: same second, the DM copy wins ───────────────────────────

def pair(box: str, mid: str, sec: int, dm_inode: int, seat_inode: int,
         sub: str = "new") -> tuple[Path, Path]:
    """One message delivered to both the session id and the seat, as postfix
    puts it in the session box: two files, one per original recipient."""
    d = _maildir.box_dir(box) / sub
    dm = d / f"{sec}.V100000fI{dm_inode:x}M1.alpha"
    seat = d / f"{sec}.V100000fI{seat_inode:x}M2.alpha"
    dm.write_text(mail(mid, SID))
    seat.write_text(mail(mid, f"sessionmail+sm-1.worker.{SEAT}"))
    return dm, seat


@pytest.mark.parametrize("dm_inode,seat_inode", [(0x24, 0x27), (0x27, 0x24)],
                         ids=["dm-name-lower", "dm-name-higher"])
def test_a_dm_copy_beside_a_seat_copy_in_one_second_wins_either_name_order(
        boxes, monkeypatch, dm_inode, seat_inode):
    monkeypatch.setenv("EMAIL", f"sessionmail+sm-1.worker.{SEAT}")
    plant(SID, 300, 2)
    pair(SID, "tie@x", BASE + 9000, dm_inode, seat_inode)
    assert message._reply_from("tie@x", "declared") == (SID, "")


def test_the_tie_reads_only_the_same_second_siblings(boxes, monkeypatch, heads):
    monkeypatch.setenv("EMAIL", f"sessionmail+sm-1.worker.{SEAT}")
    plant(SID, 2000, 3)
    dm, seat = pair(SID, "tie@x", BASE + 9000, 0x24, 0x27)
    assert message._reply_from("tie@x", "declared") == (SID, "")
    # walk: seat copy (higher name) first; tie: it again, then the DM copy;
    # then the DM copy's X-Original-To. Nothing else in the 2,005 files.
    assert set(heads) == {str(dm), str(seat)}
    assert len(heads) <= 4


def test_copies_a_second_apart_are_not_a_tie_the_newest_wins(boxes, monkeypatch):
    """No DM preference across seconds: the newer seat copy wins over an
    older DM copy, and a newer DM copy over an older seat copy."""
    monkeypatch.setenv("EMAIL", f"sessionmail+sm-1.worker.{SEAT}")
    plant(SID, 100, 2)
    d = _maildir.box_dir(SID) / "new"
    (d / f"{BASE + 9000}.V100000fI24M1.alpha").write_text(mail("apart@x", SID))
    (d / f"{BASE + 9001}.V100000fI27M2.alpha").write_text(
        mail("apart@x", f"sessionmail+sm-1.worker.{SEAT}"))
    assert message._reply_from("apart@x", "declared") == (f"sessionmail+sm-1.worker.{SEAT}", "")
    (d / f"{BASE + 9000}.V100000fI30M3.alpha").write_text(
        mail("apart2@x", f"sessionmail+sm-1.worker.{SEAT}"))
    (d / f"{BASE + 9001}.V100000fI31M4.alpha").write_text(mail("apart2@x", SID))
    assert message._reply_from("apart2@x", "declared") == (SID, "")


def test_a_same_second_sibling_of_another_message_is_not_a_copy(boxes, monkeypatch):
    """The tie reads the sibling, sees another Message-ID, and leaves it."""
    monkeypatch.setenv("EMAIL", f"sessionmail+sm-1.worker.{SEAT}")
    plant(SID, 50, 2)
    d = _maildir.box_dir(SID) / "new"
    (d / f"{BASE + 9000}.V100000fI24M1.alpha").write_text(mail("other@x", SID))
    (d / f"{BASE + 9000}.V100000fI27M2.alpha").write_text(
        mail("mine@x", f"sessionmail+sm-1.worker.{SEAT}"))
    assert message._reply_from("mine@x", "declared") == (f"sessionmail+sm-1.worker.{SEAT}", "")


def test_a_tie_with_no_dm_copy_keeps_the_first_copy_found(boxes, monkeypatch, heads):
    """Two same-second copies, neither to the session id: the tie looks at
    both, finds no DM copy, and the copy the newest-first walk found (the
    higher name) stands."""
    monkeypatch.setenv("EMAIL", f"sessionmail+sm-1.worker.{SEAT}")
    plant(SID, 200, 2)
    d = _maildir.box_dir(SID) / "new"
    low = d / f"{BASE + 9000}.V100000fI24M1.alpha"
    high = d / f"{BASE + 9000}.V100000fI27M2.alpha"
    low.write_text(mail("nodm@x", "sessionmail+sm-1.foreman"))
    high.write_text(mail("nodm@x", f"sessionmail+sm-1.worker.{SEAT}"))
    assert message._reply_from("nodm@x", "declared") == (f"sessionmail+sm-1.worker.{SEAT}", "")
    assert set(heads) == {str(low), str(high)}


def test_the_tie_rule_lives_in_one_function():
    """The rule is proposed, not ratified: kept small, and easy to reverse."""
    src = inspect.getsource(message)
    assert src.count("_dm_copy_wins(") == 2       # its def and its one call
    assert "_dm_copy_wins" not in inspect.getsource(_sender)


# ── the threading lookup: not asked for the newest order, result unchanged ─

def test_the_walk_keeps_the_filesystem_order_unless_asked(boxes, heads):
    """`find_parents` / `find_messages` default to today's order: the threading
    lookup (`_sender._deliver`, `find_parents(root_of(env), targets, env,
    budget=budget)`) does not pass `newest`, so it reads what it read before."""
    for f in (_sender.find_parents, _sender.find_messages):
        assert inspect.signature(f).parameters["newest"].default is False
    plant(SID, 300, 4)
    root = Path(os.environ["SESSIONMAIL_ROOT"])
    order = walk_order(root)
    target = order[len(order) // 2]
    mid = _sender.header_values(Path(target).read_bytes(), "Message-ID")[0].strip("<>")
    heads.clear()
    budget = _sender.ParentBudget(seconds=1e9)
    got = _sender.find_parents(root, {mid}, os.environ, budget=budget)
    assert got == {mid: target}
    assert heads == order[:order.index(target) + 1]


def test_the_threading_lookup_picks_todays_copy_among_duplicates(boxes):
    """With several copies under the root, the threading lookup still takes the
    first in the filesystem's order, as before SM-1066."""
    pair(SID, "dup@x", BASE + 9000, 0x24, 0x27)
    pair(SEAT, "dup@x", BASE + 9000, 0x40, 0x41)
    root = Path(os.environ["SESSIONMAIL_ROOT"])
    first = next(p for p in walk_order(root) if "dup@x" in Path(p).read_text())
    budget = _sender.ParentBudget(seconds=1e9)
    assert _sender.find_parents(root, {"dup@x"}, os.environ, budget=budget) == {"dup@x": first}


def test_the_sends_threading_call_does_not_ask_for_the_newest_order():
    """The send's own threading call, as it reads: no `newest`."""
    src = inspect.getsource(_sender._deliver)
    assert "find_parents(root_of(env), targets, env, budget=budget)" in src
    assert "newest" not in src
