"""`message list` on a big box asks the index, and stops reading at N.

One heard box held 92,510 files; `message list heard+airpods -n 2` took
23 s, because it read every header block for its Message-ID and Supersedes
before it cut. Now a cut, unfiltered listing of a box over FAST_LIST_ROWS
reads the header blocks of its newest rows only, until the cut has its
rows, and asks the index (notmuch) the rest: which mails carry a
Supersedes, and for the rows never read, which hold a superseded id or one
this session marked read or done (`--unread`).

- Same rows, same numbers, same footer as the full walk, on a box with a
  superseded mail inside the newest N and one outside it, with and without
  `--unread`; a correction the index has not reached yet still hides what
  it corrects when it is among the rows read, and one older than the cut,
  which only the index names.
- The index is asked whether a mail carries the Supersedes header, in the
  s-expression syntax: the infix `Supersedes:*` is the word "supersedes"
  in any field, so it missed corrections and matched mail that only says
  the word.
- When the index cannot answer, every header block is read, as before,
  and stderr says so.
- A filtered listing, `-n 0`, and a small box read every header, and ask
  the index nothing.

These use the REAL notmuch on a database under tmp_path (the conftest's
sandbox moved HOME and the mail root; the host's profile is a tmp config).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from sessionmail import _index, _maildir, _notmuch, _seat, message
from sessionmail.message import cli
from test_message_list import deliver

NOTMUCH = shutil.which("notmuch")
pytestmark = pytest.mark.skipif(NOTMUCH is None, reason="notmuch is not installed")

SESSION = "5e55a714-0000-4000-8000-000000000777"
BOX = "alpha"
FIRST = 1923171200


@pytest.fixture
def indexed(tmp_path, monkeypatch):
    """BOX under the sandboxed mail root, 30 mails, a REAL notmuch database
    over the root with Supersedes indexed, host mode. `index()` runs
    `notmuch new`; nothing is indexed until a test calls it."""
    root = Path(os.environ["SESSIONMAIL_ROOT"], "stores")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    config = _index.profile_config()
    config.parent.mkdir(parents=True)
    config.write_text(f"[database]\npath={root}\n[new]\ntags=unread;\n"
                      "[index]\nheader.Supersedes=Supersedes\n"
                      "[maildir]\nsynchronize_flags=false\n")
    monkeypatch.setenv(_notmuch.BINARY_VAR, NOTMUCH)
    monkeypatch.delenv(_index.VAR, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    monkeypatch.setenv("TM_AGENT_ADDRESS", BOX)
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    _index.clear_cache()

    class Fixture:
        def __init__(self) -> None:
            self.root = root

        def mail(self, n: int, **kw) -> str:
            return deliver(root, BOX, str(FIRST + n), subject=f"mail {n}", **kw)

        def mid(self, n: int) -> str:
            return f"{FIRST + n}@example.invalid"

        def index(self) -> None:
            subprocess.run([NOTMUCH, f"--config={config}", "new", "--quiet", "--no-hooks"],
                           check=True, capture_output=True, timeout=60)

        def mark(self, n: int, mark: str) -> None:
            _seat.write_mark(_seat.resolve(), self.mid(n), mark, SESSION,
                             "2030-06-09T12:00:00+00:00", "test")

    fx = Fixture()
    for n in range(1, 31):
        fx.mail(n)
    yield fx
    _index.clear_cache()


def listing(monkeypatch, *argv: str, fast: bool):
    """`message list` with the fast path on (FAST_LIST_ROWS 0) or off."""
    monkeypatch.setattr(message, "FAST_LIST_ROWS", 0 if fast else 10**9)
    return CliRunner().invoke(cli, ["list", *argv], prog_name="message")


def both(monkeypatch, *argv: str):
    fast, full = listing(monkeypatch, *argv, fast=True), listing(monkeypatch, *argv, fast=False)
    assert fast.exit_code == full.exit_code == 0, (fast.output, full.output)
    assert "could not answer" not in fast.stderr, fast.stderr
    return fast, full


def footer(result) -> str:
    return result.stdout.splitlines()[-1]


# ── same rows, same footer ──────────────────────────────────────────────

def test_superseded_inside_and_outside_the_cut_list_alike(indexed, monkeypatch):
    indexed.mail(31, supersedes=indexed.mid(28))       # inside the newest 5
    indexed.mail(32, supersedes=indexed.mid(3))        # outside them
    indexed.index()
    fast, full = both(monkeypatch, BOX, "-n", "5")
    assert fast.stdout == full.stdout
    assert "(2 superseded, 25 older than -n 5)" in footer(fast), footer(fast)
    assert "mail 28" not in fast.stdout and "mail 31" in fast.stdout


def test_a_correction_the_index_has_not_reached_still_hides_what_it_corrects(
        indexed, monkeypatch):
    indexed.index()
    indexed.mail(31, supersedes=indexed.mid(29))       # delivered after the index
    fast, full = both(monkeypatch, BOX, "-n", "5")
    assert fast.stdout == full.stdout
    assert "mail 29" not in fast.stdout


@pytest.mark.parametrize("n", ["5", "40"])
def test_unread_lists_alike_against_marks(indexed, monkeypatch, n):
    indexed.mail(31, supersedes=indexed.mid(4))
    indexed.index()
    for k, mark in ((30, "read"), (27, "done"), (12, "read"), (6, "done"), (2, "seen")):
        indexed.mark(k, mark)
    fast, full = both(monkeypatch, BOX, "--unread", "-n", n)
    assert fast.stdout == full.stdout
    if n == "5":
        # The reasons in the order the full walk first meets them, oldest first.
        assert ("(1 superseded, 2 marked done (--unread), 2 marked read (--unread), "
                "21 older than -n 5)") in footer(fast), footer(fast)


def test_the_default_cut_lists_alike(indexed, monkeypatch):
    for n in range(31, 60):
        indexed.mail(n)
    indexed.mail(60, supersedes=indexed.mid(2))
    indexed.index()
    fast, full = both(monkeypatch, BOX)
    assert fast.stdout == full.stdout


def test_a_correction_older_than_the_cut_hides_what_it_corrects(indexed, monkeypatch):
    indexed.mail(10, supersedes=indexed.mid(3))        # both outside the newest 5
    indexed.index()
    fast, full = both(monkeypatch, BOX, "-n", "5")
    assert fast.stdout == full.stdout
    assert "(1 superseded, 24 older than -n 5)" in footer(fast), footer(fast)


# ── it stops reading at N ───────────────────────────────────────────────

def test_the_fast_list_reads_few_header_blocks(indexed, monkeypatch):
    indexed.mail(31, supersedes=indexed.mid(3))
    indexed.index()
    read: list[str] = []
    real = _maildir.row_ids

    def counted(path):
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(_maildir, "row_ids", counted)
    listing(monkeypatch, BOX, "-n", "2", fast=True)
    assert len(read) <= 3, read                         # 2 rows and 1 superseder


def test_the_word_supersedes_is_not_the_header(indexed, monkeypatch):
    indexed.mail(4, body="this supersedes nothing\n")    # the word, no header
    indexed.index()
    read: list[str] = []
    real = _maildir.row_ids

    def counted(path):
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(_maildir, "row_ids", counted)
    listing(monkeypatch, BOX, "-n", "2", fast=True)
    assert len(read) == 2, read                         # the 2 rows, nothing else


# ── when the index cannot answer ────────────────────────────────────────

def test_no_engine_reads_every_header_and_says_so(indexed, monkeypatch):
    indexed.index()
    full = listing(monkeypatch, BOX, "-n", "5", fast=False)
    monkeypatch.setenv(_notmuch.BINARY_VAR, str(indexed.root / "no-such-notmuch"))
    fast = listing(monkeypatch, BOX, "-n", "5", fast=True)
    assert fast.exit_code == 0 and fast.stdout == full.stdout
    assert f"message list: the index could not answer for {BOX}" in fast.stderr
    assert "reading every header" in fast.stderr


def test_an_index_that_cannot_be_opened_reads_every_header(indexed, monkeypatch):
    full = listing(monkeypatch, BOX, "-n", "5", fast=False)
    fast = listing(monkeypatch, BOX, "-n", "5", fast=True)    # no database yet
    assert fast.stdout == full.stdout
    assert "could not answer" in fast.stderr and "Cannot open database" in fast.stderr


def test_a_box_the_index_holds_nothing_of_reads_every_header(indexed, monkeypatch):
    indexed.index()
    for n in range(5):
        deliver(indexed.root, "beta", str(FIRST + n), subject=f"beta {n}")
    full = listing(monkeypatch, "beta", "-n", "2", fast=False)
    fast = listing(monkeypatch, "beta", "-n", "2", fast=True)
    assert fast.stdout == full.stdout
    assert "the index holds nothing in this box" in fast.stderr, fast.stderr


# ── what never asks the index ───────────────────────────────────────────

@pytest.mark.parametrize("argv", [
    (BOX, "-n", "5", "--from", "beta"),
    (BOX, "-n", "5", "--subject", "mail"),
    (BOX, "-n", "0"),
])
def test_a_filtered_or_whole_listing_asks_the_index_nothing(indexed, monkeypatch, argv):
    indexed.index()

    def never(*a, **k):
        raise AssertionError("the index was asked")

    monkeypatch.setattr(message, "_from_index", never)
    assert listing(monkeypatch, *argv, fast=True).exit_code == 0


def test_a_small_box_asks_the_index_nothing(indexed, monkeypatch):
    def never(*a, **k):
        raise AssertionError("the index was asked")

    monkeypatch.setattr(message, "_from_index", never)
    r = CliRunner().invoke(cli, ["list", BOX, "-n", "5"], prog_name="message")
    assert r.exit_code == 0 and message.FAST_LIST_ROWS > 30
