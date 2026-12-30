"""His line whole, signed or not.

Voice from the ears is not cut, and a turn from the keeper may run as long as
it runs, signed or not: the cap follows the class (`_views.recognise`:
TRUSTED or UNVERIFIED), not the signature. UNVERIFIED keeps its fence;
other mail keeps TEXT_CAP. A line that no hook can carry whole is said by
pointer, as a trusted turn is.
"""

from __future__ import annotations

import pytest

from sessionmail import _views, pager
from test_sm740_fix import _batch, _marks_for
from test_sm740_ride_lost import HOOK_CAP, VOICE_HOST, _context, _queue
from test_pager_hook import seat  # noqa: F401  (fixture reused)


def _unsigned_turn(chars: int, sender: str = "Ears <heard+airpods@hq>") -> str:
    words = ("and the next thing we need is " * (chars // 30 + 1))[:chars]
    return (f"From: {sender}\nTo: alpha@hq\nSubject: a turn\n"
            "Ears-Kind: spoken\nEars-Device: airpods\nMessage-ID: <MID>\n"
            "Date: Sun, 09 Jun 2030 12:00:00 +0000\n\n" + words + "\n"), words


@pytest.fixture
def host(seat, monkeypatch):  # noqa: F811 - the imported fixture
    for k, v in VOICE_HOST.items():
        monkeypatch.setenv(k, v)
    return seat


@pytest.mark.parametrize("chars", [2_500, 8_500])
def test_an_unsigned_line_that_fits_a_hook_is_given_whole_and_fenced(host, tmp_path, chars):
    from sessionmail import _seat
    raw, words = _unsigned_turn(chars)
    mid = _queue(_seat.resolve(), tmp_path, 1, raw)
    lines = _context(_batch()).splitlines()
    assert lines[0].startswith("[heard UNVERIFIED "), lines[0]
    assert lines[1] == _views.UNVERIFIED_FENCE
    assert lines[2] == "> " + words.rstrip()
    assert not any("more - message read" in ln for ln in lines)
    assert "done" not in _marks_for(_seat.resolve(), mid)    # never done: not believed


@pytest.mark.parametrize("chars", [9_200, 13_000])
def test_an_unsigned_line_no_hook_can_carry_is_said_by_pointer(host, tmp_path, chars):
    from sessionmail import _seat
    raw, _words = _unsigned_turn(chars)
    mid = _queue(_seat.resolve(), tmp_path, 1, raw)
    context = _context(_batch())
    assert len(context) <= HOOK_CAP
    assert "[heard UNVERIFIED " in context
    assert "too long to carry whole in a hook" in context
    assert "and the next thing" not in context            # nothing cut mid-word
    assert _marks_for(_seat.resolve(), mid) == []


def test_unsigned_mail_from_anyone_else_is_cut_at_the_mail_cap(host, tmp_path):
    from sessionmail import _seat
    raw = ("From: eve@hq\nTo: alpha@hq\nSubject: long\nMessage-ID: <MID>\n"
           "Date: Sun, 09 Jun 2030 12:00:00 +0000\n\n" + "abcdefghi " * 250 + "\n")
    _queue(_seat.resolve(), tmp_path, 1, raw)
    lines = _context(_batch()).splitlines()
    assert any(ln.startswith("… ") and "more - message read" in ln for ln in lines), lines
    assert len(lines[1]) == len("> ") + _views.TEXT_CAP
