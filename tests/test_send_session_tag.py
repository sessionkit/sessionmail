"""Session identity v2 step 3: message send's From carries SEAT+SHORT."""

from __future__ import annotations

import pytest
from test_message_send_json import run, world  # noqa: F401  (world is a fixture)

from sessionmail import _send

SID = "1a2b3c4d-1111-2222-3333-444455556666"


@pytest.mark.parametrize("address, session, rcpt, want", [
    ("alpha", SID, ["bob"], "alpha+1a2b3c4d"),
    ("alpha@h.example", SID, ["bob"], "alpha+1a2b3c4d@h.example"),
    ("alpha", SID.upper(), ["bob"], "alpha+1a2b3c4d"),
    ("alpha", "", ["bob"], "alpha"),
    ("alpha", "-", ["bob"], "alpha"),
    ("alpha", "sess-a", ["bob"], "alpha"),
    ("widget+tm-1.lead", SID, ["bob"], "widget+tm-1.lead"),
    (SID, SID, ["bob"], SID),
    (SID.upper() + "@h", SID, ["bob"], SID.upper() + "@h"),
    ("alpha", SID, ["mouth"], "alpha"),
    ("alpha", SID, ["bob", "mouth@h"], "alpha"),
    ("alpha", SID, ["bob", "mouth+x@h"], "alpha"),
    ("Someone <alpha>", SID, ["bob"], "Someone <alpha>"),
])
def test_session_tagged_rows(address, session, rcpt, want):
    assert _send.session_tagged(address, session, rcpt) == want


def _from(world):
    return world.wire().split(b"\n\n", 1)[0]


def test_the_wire_from_carries_the_session(world, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    r, said = run("beta", "-s", "the point", "-f", str(world.body), "--json")
    assert r.exit_code == 0 and said["sent"] == "yes", r.output
    assert b"\nFrom: Alpha <alpha+1a2b3c4d>\n" in b"\n" + _from(world) + b"\n"


def test_no_session_leaves_from_alone(world, monkeypatch):
    for v in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "SESSIONMAIL_SESSION_ID"):
        monkeypatch.delenv(v, raising=False)
    run("beta", "-s", "the point", "-f", str(world.body), "--json")
    assert b"\nFrom: Alpha <alpha>\n" in b"\n" + _from(world) + b"\n"


def test_mail_to_mouth_leaves_from_alone(world, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    run("mouth", "-s", "the point", "-f", str(world.body), "--json")
    assert b"\nFrom: Alpha <alpha>\n" in b"\n" + _from(world) + b"\n"
