"""Linger: a pure fold over a log of turns and step backs, and the log.

The linger is a pure function of the log: `fold(turns, closes, turn, linger)`.
Nothing stores "open until". The fold never reads the mail's arrival time,
a file, a clock or the environment.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from pathlib import Path

from . import _parsers

# GAP: the second part of a reply the user paused in (measured on three
# days of one heard log: 87 to 88% of pauses under 30 s are within 15 s).
GAP = 15
# TAIL: the user's answer after a step back (the same days: 82% of answers
# start within 15 s of the seat's line ending).
TAIL = 15

#: The verbs' names: the only place the three words are written. The click
#: commands and every message that names a verb read them.
VERB = "linger"
VERB_CLOSE = "close"
VERB_OUT = "out"

CLASSES = ("call", "standby", "other", "open", "continue", "answer", "out", "shut")
LOG_FILE = "linger"


@dataclass(frozen=True)
class Said:
    """One of this session's own spoken lines."""
    end: float
    asked: float | None = None
    id: str | None = None


@dataclass(frozen=True)
class Turn:
    id: str
    start: float
    end: float
    me: str | None = None          # "call", "standby", "other" or None
    said: tuple[Said, ...] = ()


@dataclass(frozen=True)
class Close:
    """The seat's step back."""
    at: float
    out: bool = False
    reason: str | None = None


@dataclass(frozen=True)
class Window:
    cls: str
    anchor: float | None = None    # when the clock last restarted
    by: str | None = None          # a turn's id, a line's id, or "own line"
    left: float | None = None      # seconds of linger left at the turn's start (open)
    close: Close | None = None     # the step back in force for this turn
    why: str = ""


def _hms(t: float, tz: tzinfo = timezone.utc) -> str:
    return datetime.fromtimestamp(t, tz).strftime("%H:%M:%S")


def fold(turns: Sequence[Turn], closes: Sequence[Close], turn: Turn, linger: int,
         *, tz: tzinfo = timezone.utc) -> Window:
    """Class TURN. Only turns starting before it, and it, are read. TZ is the
    zone the why's times are written in: the caller passes it."""
    seen = {turn.id}
    earlier: list[Turn] = []
    for t in turns:
        if t.id in seen:
            continue
        seen.add(t.id)
        if t.start < turn.start:
            earlier.append(t)
    earlier.sort(key=lambda t: t.start)
    read = earlier + [turn]

    lines: dict[float, tuple[float, Said]] = {}   # end -> (asked, said), one a distinct end
    for t in read:
        for s in t.said:
            if s.end not in lines:
                lines[s.end] = (s.end if s.asked is None else s.asked, s)
    said = sorted(lines.values(), key=lambda p: p[1].end)
    backs = sorted(closes, key=lambda c: c.at)

    anchor: float | None = None
    by: str | None = None
    hop: float | None = None
    back: Close | None = None
    result: Window | None = None

    pts = [(s.end, 0, (asked, s)) for asked, s in said]
    pts += [(c.at, 1, c) for c in backs]
    pts += [(t.start, 2, t) for t in read]
    pts.sort(key=lambda p: (p[0], p[1]))
    consumed: set[int] = set()   # ids of step backs a call has undone

    for i, (_, order, x) in enumerate(pts):
        if order == 0:
            asked, s = x
            if back is not None and asked <= back.at:
                continue
            back = None
            if anchor is None or s.end >= anchor:
                anchor, by = s.end, s.id or "own line"
        elif order == 1:
            if id(x) in consumed:
                continue                # undone by a call that ended after it
            back, anchor, by, hop = x, None, None, None
        else:
            t = x
            b = back
            for _, o2, y in pts[i + 1:]:
                if o2 == 1 and y.at < t.end:
                    b = y
            at_anchor, at_by = anchor, by
            left = None
            close = None
            if t.me == "call":
                c = "call"
                back = None
                # a step back inside the call is undone by it: the call ends after it
                consumed.update(id(y) for _, o2, y in pts[i + 1:] if o2 == 1 and y.at < t.end)
                if anchor is None or t.end >= anchor:
                    anchor, by = t.end, t.id
                hop = t.end
            elif t.me == "standby":
                c = "standby"
                anchor = by = hop = None
                close = b
            elif t.me == "other":
                c = "other"
                anchor = by = hop = None
                close = b
            elif b is not None:
                tails = [s.end for asked, s in said if asked <= b.at and s.end <= t.start]
                if linger > 0 and tails and t.start - max(tails) <= TAIL:
                    c = "answer"
                else:
                    c = "out" if b.out else "shut"
                close = b
                if b is not back:
                    back, anchor, by, hop = b, None, None, None
            elif linger > 0 and anchor is not None and t.start - anchor <= linger:
                c = "open"
                hop = t.end
                left = linger - (t.start - anchor)
            elif linger > 0 and hop is not None and t.start - hop <= GAP:
                c = "continue"
                hop = None
            else:
                c = "shut"
                hop = None
            if t is turn:
                result = Window(c, at_anchor, at_by, left, close, _why(c, t, at_anchor, left, close, linger, tz))
    assert result is not None
    return result


def _why(c: str, t: Turn, anchor: float | None, left: float | None,
         close: Close | None, linger: int, tz: tzinfo = timezone.utc) -> str:
    at = f"turn {_hms(t.start, tz)}"
    if c == "open":
        return f"open: {at}, clock restarted {_hms(anchor, tz)}, {left:g}s of {linger}s left"
    if c in ("answer", "out", "shut") and close is not None:
        return f"{c}: {at}, step back {_hms(close.at, tz)}"
    if c == "continue":
        return f"continue: {at}, within {GAP}s of the last open turn"
    if c == "call":
        return f"call: {at}, ends {_hms(t.end, tz)}, clock restarts"
    if c in ("standby", "other"):
        return f"{c}: {at}, the linger shuts"
    return f"shut: {at}, {linger}s linger not running"


def now_window(turns: Sequence[Turn], closes: Sequence[Close], now: float, linger: int,
               *, tz: tzinfo = timezone.utc) -> Window:
    """The fold of an unnamed turn that starts and ends at NOW (id `""`):
    what an unnamed line would meet if it came now."""
    turns, closes = recent(turns, closes, now)
    return fold(turns, closes, Turn("", now, now), linger, tz=tz)


def state_line(window: Window, now: float, linger: int, source: str,
               *, tz: tzinfo = timezone.utc) -> str:
    """The linger's state as one line, its times `HH:MM:SS` in TZ."""
    if linger <= 0:
        return f"off (linger 0, {source})"
    if window.cls == "open" and window.anchor is not None:
        return (f"open until {_hms(window.anchor + linger, tz)} "
                f"(opened by {window.by or 'own line'}; linger {linger}s, {source})")
    close = window.close
    if close is not None:
        why = f" ({close.reason})" if close.reason else ""
        if close.out:
            return f"out since {_hms(close.at, tz)}{why}"
        return f"closed by this seat at {_hms(close.at, tz)}{why}"
    if window.anchor is not None:
        return f"shut since {_hms(window.anchor + linger, tz)}"
    return "shut (no turn or line has opened it)"


# == reading a voice mail ======================================================


def _time(value: str | None) -> float | None:
    if not value:
        return None
    v = value.strip()
    if v[-1:] in "zZ":
        v = v[:-1] + "+00:00"
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return None
    if d.tzinfo is None:
        return None
    return d.timestamp()


def turn_of(headers: Mapping[str, str], me) -> Turn | None:
    start = _time(headers.get("ears-start"))
    end = _time(headers.get("ears-end"))
    if start is None:
        start = end
    if end is None:
        end = start
    if start is None or end is None:
        return None
    entries = _parsers.parse_rule(headers.get("ears-rule")).entries
    who = None
    for ok, rule in ((lambda e: me.called(e.key) and e.rule == "standby", "standby"),
                     (lambda e: me.called(e.key) and e.rule == "call", "call"),
                     (lambda e: e.key == "everyone" and e.rule == "standby", "standby"),
                     (lambda e: e.key == "everyone" and e.rule == "everyone", "call"),
                     (lambda e: e.rule == "call", "other")):
        if any(ok(e) for e in entries):
            who = rule
            break

    def table(name: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for e in _parsers.parse_rule(headers.get(name)).entries:
            out.setdefault(e.key, e.rule)
        return out

    asked, ids = table("ears-said-asked"), table("ears-said-id")
    said = []
    for e in _parsers.parse_rule(headers.get("ears-said")).entries:
        if not me.called(e.key):
            continue
        sent = _time(e.rule)
        if sent is None:
            continue
        said.append(Said(sent, _time(asked.get(e.key)), ids.get(e.key) or None))
    return Turn(headers.get("message-id", ""), start, end, who, tuple(said))


# == the log ===================================================================


# KEEP: how far back the log is read when a turn is folded, in seconds (a
# day). The file itself is never rewritten or trimmed: with two writers of
# one log (the listener and the ride-along), a rewrite could lose the other's
# line. An older line is simply not read.
KEEP = 86400


def recent(turns: Sequence[Turn], closes: Sequence[Close], at: float,
           keep: float = KEEP) -> tuple[list[Turn], list[Close]]:
    """The turns whose `start`, and the closes whose `at`, are not more than
    KEEP seconds before AT. A later line is kept: the fold reads what it needs."""
    return ([t for t in turns if at - t.start <= keep],
            [c for c in closes if at - c.at <= keep])


def turn_line(turn: Turn) -> dict:
    return {"kind": "turn", "id": turn.id, "start": turn.start, "end": turn.end, "me": turn.me,
            "said": [[s.end, s.asked, s.id] for s in turn.said]}


def close_line(close: Close) -> dict:
    return {"kind": "close", "at": close.at, "out": close.out, "reason": close.reason}


def append(path: Path, line: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(line, separators=(",", ":")) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(v)
    return float(v)


def _opt(v) -> float | None:
    return None if v is None else _num(v)


def read(path: Path) -> tuple[list[Turn], list[Close]]:
    turns: list[Turn] = []
    closes: list[Close] = []
    ids: set[str] = set()
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return turns, closes
    for raw in text.splitlines():
        try:
            d = json.loads(raw)
            if not isinstance(d, dict):
                continue
            if d.get("kind") == "turn":
                tid = d["id"]
                if not isinstance(tid, str) or tid in ids:
                    continue
                me = d.get("me")
                if me not in ("call", "standby", "other", None):
                    continue
                said = tuple(Said(_num(s[0]), _opt(s[1]), s[2]) for s in d.get("said", []))
                turns.append(Turn(tid, _num(d["start"]), _num(d["end"]), me, said))
                ids.add(tid)
            elif d.get("kind") == "close":
                closes.append(Close(_num(d["at"]), bool(d.get("out", False)), d.get("reason")))
        except (ValueError, KeyError, IndexError, TypeError):
            continue
    return turns, closes
