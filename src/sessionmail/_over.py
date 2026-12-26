"""_over - the say that ends the turn (`mouth say --over`).

A seat's last word of a turn is often a spoken line. Without this, the
model is called once more after it, only to stop. With the `over` switch
on, a say flagged `--over` can end the turn where it stands:

- The mouth leaves a mark, `<session dir>/turn/over` (JSON: `utt`,
  `at_ns`), once the say is ACCEPTED. A say that fails, is denied or never
  runs leaves none, so the mark is the proof that it went out.
- The error hook (`pager hook error`, on PostToolUseFailure) appends
  the failed call's `tool_use_id` to `turn/failed`. A batch hook is told no
  exit status; only that event says a call failed.
- The batch hook (`pager hook batch`, on PostToolBatch) asks `decide` after
  its ride-along, and ends the turn (`{"continue": false, "stopReason":
  "over"}`) only when every condition holds. Every PostToolBatch run on the
  main thread removes both marks at its end, and so does every
  UserPromptSubmit run: a new prompt makes any mark stale.
- Only a batch that COULD end the turn is held: the switch on and its one
  call carrying the key (`carries_key`). Every other batch, an off seat's
  all of them, runs the hook as before: its lines are printed before their
  giving is recorded. A held batch records first and prints at the end, so
  the stop rides in the same JSON object as the context.
- Each held batch writes one `over` row in the session's pager.jsonl: `stop`
  and `why` (the verdict), so a day with the switch on can be counted.

Every doubt fails towards "the turn goes on", which is what happens today.

The switch is `over`, a boolean, read as `pager_required` is: the variable
SESSIONMAIL_OVER (1/true/on, 0/false/off) wins both ways; else the most
specific layer that holds `"over"` in its mail.json decides (session over
seat over host); missing everywhere is OFF. A seat named for an agent has
no seat layer, so it sets the variable in its agent file.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TURN_DIR = "turn"
OVER_FILE = "over"
FAILED_FILE = "failed"
KEY = "over"
VAR = "SESSIONMAIL_OVER"
STOP_REASON = "over"
#: The pager.jsonl row each held batch writes: `stop`, `why`.
ROW_EVENT = "over"
_ON = ("1", "true", "on")
_OFF = ("0", "false", "off")

#: The second key: the batch's one call must itself be a flagged say. The
#: mark proves a say was accepted; this says it was THIS call's (a say in a
#: background call can land its mark during a later batch).
OVER_IN_COMMAND = re.compile(r"(?:^|[\s;&|(])mouth\s+say\b[^\n]*?(?<!\S)--over(?![\w-])")


def _one_flagged_call(payload: Mapping[str, Any]) -> tuple[Mapping[str, Any] | None, str]:
    """(the batch's one call, "") when it is ONE Bash call whose command is
    a `mouth say ... --over`; else (None, why not)."""
    calls = payload.get("tool_calls") if isinstance(payload, Mapping) else None
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], Mapping):
        return None, "the batch is not one tool call"
    call = calls[0]
    if call.get("tool_name") != "Bash":
        return None, "the one call is not a Bash call"
    tool_input = call.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, Mapping) else None
    if not isinstance(command, str) or not OVER_IN_COMMAND.search(command):
        return None, "the call is not a `mouth say --over`"
    return call, ""


def carries_key(payload: Mapping[str, Any]) -> bool:
    """Is the batch one Bash call that is itself a flagged say? The cheap
    test, read before the switch: a batch without it can never end the turn."""
    return _one_flagged_call(payload)[0] is not None


def turn_dir(session: str, env: Mapping[str, str] | None = None) -> Path | None:
    """`<session dir>/turn/`, or None with no session id. Not made here."""
    if not session or session == "-":
        return None
    from . import _seat
    return _seat._settings().session_dir(session, env) / TURN_DIR


def switch(seat, session: str, env: Mapping[str, str] | None = None):
    """The `over` switch: a `_seat.Required` (on, the source that decided it,
    each setting that was there and decided nothing). Never raises."""
    from . import _layer, _seat
    from . import _settings as host_settings
    env = os.environ if env is None else env
    ignored: list[str] = []
    raw = (env.get(VAR) or "").strip()
    if raw.lower() in _ON:
        return _seat.Required(True, f"{VAR}={raw}")
    if raw.lower() in _OFF:
        return _seat.Required(False, f"{VAR}={raw}")
    if raw:
        ignored.append(f"{VAR}={raw} is ignored: only 1/true/on or 0/false/off decide it")
    found = None
    reader_missing = False
    try:
        layers = _seat._required_layers(seat, session, dict(env))
    except _layer.LayerError as exc:
        layers = []
        if _layer.NOT_INSTALLED in str(exc):
            reader_missing = True
        else:
            ignored.append(f"the seat and session layers could not be found ({exc})")
    for name, directory in layers:
        try:
            values, origins = _layer.read(directory, name)
        except _layer.LayerError as exc:
            if _layer.NOT_INSTALLED in str(exc):
                reader_missing = True
                break
            ignored.append(f"the {name} layer is skipped: {exc}")
            continue
        if KEY not in values:
            continue
        value = values[KEY]
        where = origins.get(KEY) or str(directory / _layer.FILE)
        if isinstance(value, bool):
            found = _seat.Required(value, f'"{KEY}": {json.dumps(value)} in {where}')
        else:
            ignored.append(f'"{KEY}": {json.dumps(value)} in {where} is ignored: '
                           "only a boolean decides it")
    if reader_missing:
        ignored.append("the layered reader (sessiontools.settings) is not installed, so only "
                       "the host file was read")
        present, value, why = host_settings.host_value(KEY, env)
        where = host_settings.path(env)
        if why:
            ignored.append(why)
        elif present and isinstance(value, bool):
            found = _seat.Required(value, f'"{KEY}": {json.dumps(value)} in {where}')
        elif present:
            ignored.append(f'"{KEY}": {json.dumps(value)} in {where} is ignored: '
                           "only a boolean decides it")
    if found is not None:
        return _seat.Required(found.on, found.source, tuple(ignored))
    return _seat.Required(False, "the default: no setting says over", tuple(ignored))


def read_mark(session: str, env: Mapping[str, str] | None = None) -> dict | None:
    """The mouth's mark, or None: missing, unreadable or not a JSON object."""
    d = turn_dir(session, env)
    if d is None:
        return None
    try:
        data = json.loads((d / OVER_FILE).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def failed_ids(session: str, env: Mapping[str, str] | None = None) -> set[str]:
    """The tool_use_ids the failure hook wrote down; empty when none."""
    d = turn_dir(session, env)
    if d is None:
        return set()
    try:
        text = (d / FAILED_FILE).read_text()
    except OSError:
        return set()
    return {line.strip() for line in text.splitlines() if line.strip()}


def record_failure(session: str, tool_use_id: str, env: Mapping[str, str] | None = None) -> None:
    """Append TOOL_USE_ID to `turn/failed`, made private (0700, a
    `.gitignore` of `*`: the session dir is under a git repo). Raises
    OSError; the hook swallows it."""
    d = turn_dir(session, env)
    if d is None or not tool_use_id:
        return
    from . import _seat
    d.parent.mkdir(parents=True, exist_ok=True)
    _seat._settings().ensure_private_dir(d)
    with open(d / FAILED_FILE, "a", encoding="utf-8") as fh:
        fh.write(tool_use_id + "\n")


def clear(session: str, env: Mapping[str, str] | None = None) -> None:
    """Remove both marks. Missing is fine; never raises."""
    d = turn_dir(session, env)
    if d is None:
        return
    for name in (OVER_FILE, FAILED_FILE):
        try:
            (d / name).unlink()
        except OSError:
            pass


def stamp_ns(path: Path | None) -> int:
    """PATH's mtime in ns, or 0 when there is none."""
    if path is None:
        return 0
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


@dataclass(frozen=True)
class Verdict:
    """Whether the turn ends here, and why (the first condition that failed,
    or "over")."""

    stop: bool
    why: str


def decide(payload: Mapping[str, Any], *, on: bool, mark: dict | None, failed: set[str],
           ride, armed: bool, since_ns: int) -> Verdict:
    """End the turn only when ALL hold, in this order:

    1. the switch is on;
    2. the batch is ONE tool call, a Bash call;
    3. that call's command is itself a `mouth say ... --over`;
    4. the mouth's mark is there (the say was accepted) and newer than the
       last batch (SINCE_NS, the ride-along stamp before this batch);
    5. no failure mark names the call;
    6. the ride-along looked (a scoop that could not read the queue cannot
       say it gave nothing), and gave nothing and held nothing: no item (a
       mail, a heard line, a count line), nothing held or past the budget,
       no cap;
    7. this seat's listener is armed, so a later page can still wake it.
    """
    if not on:
        return Verdict(False, "the over switch is off")
    call, why = _one_flagged_call(payload)
    if call is None:
        return Verdict(False, why)
    if mark is None:
        return Verdict(False, "no mark: the say was not accepted")
    at = mark.get("at_ns")
    if not isinstance(at, int) or isinstance(at, bool) or at <= since_ns:
        return Verdict(False, "the mark is not this batch's")
    tid = call.get("tool_use_id")
    if not isinstance(tid, str) or not tid or tid in failed:
        return Verdict(False, "the call failed")
    if not ride.looked:
        return Verdict(False, "the ride-along could not look")
    if ride.items or ride.held or ride.past_budget or ride.capped:
        return Verdict(False, "the ride-along gave or held something")
    if not armed:
        return Verdict(False, "the listener is not armed")
    return Verdict(True, STOP_REASON)
