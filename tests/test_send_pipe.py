"""`message send --pipe CMD` and `--also-pipe CMD`: the signed bytes out.

Whatever CMD reads is the mail `message verify` accepts: same signature, same
Message-ID. `--pipe` replaces the carrier (no carrier read, no pre-flight);
`--also-pipe` follows the carrier's acceptance and never fails the send.
The CLI and the MCP door: the MCP `message_send` has no pipe parameter.

No live key and no live box: the `keyed` fixture's throwaway agent, a fake MTA
on SESSIONMAIL_SENDMAIL that writes what it reads, and a fake CMD that does the same.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

import pytest

from conftest import TEST_ORIGIN
from test_sender import (EX_MTA, EX_OK, EX_REFUSED, HOST, body_file, fake_sendmail,  # noqa: F401
                         headers_of, bin_dir, env, fake_postfix, keyed, root, sender, verifier)
from test_sender_v2 import message_verify
from test_sender import drop_env, dropped  # noqa: F401
from test_mcp_send import child  # noqa: F401

CMD = """import glob, os, sys
out, rest = sys.argv[1], sys.argv[2:]
rc, err = 0, ""
for a in list(rest):
    if a.startswith("rc="):
        rc = int(a[3:]); rest.remove(a)
    elif a.startswith("err="):
        err = a[4:]; rest.remove(a)
with open(out, "wb") as f:
    f.write(sys.stdin.buffer.read())
with open(out + ".argv", "w") as f:
    f.write("\\x1f".join(rest))
with open(out + ".ran", "a") as f:
    watch = os.environ.get("WATCH_GLOB")
    f.write(str(len(glob.glob(watch)) if watch else 0) + "\\n")
sys.stderr.write(err)
sys.exit(rc)
"""


@pytest.fixture
def cmd(tmp_path):
    """A fake CMD: `cmd.line(*args)` is the string to give --pipe; what it read is
    `cmd.wire`, how often it ran `cmd.runs`, its argv after the out path `cmd.argv`."""
    script = tmp_path / "pipecmd.py"
    script.write_text(CMD)
    out = tmp_path / "pipe.wire"

    class Fake:
        def line(self, *args: str) -> str:
            return " ".join(shlex.quote(a) for a in (sys.executable, str(script), str(out), *args))

        @property
        def wire(self):
            return out.read_bytes() if out.exists() else None

        @property
        def runs(self) -> list[str]:
            ran = Path(str(out) + ".ran")
            return ran.read_text().split() if ran.exists() else []

        @property
        def argv(self) -> list[str]:
            return Path(str(out) + ".argv").read_text().split("\x1f")

    return Fake()


def go(sender, env, tmp_path, *extra, to="eve"):
    return sender.run([to, "--from", "ivan", "--subject", "Build green",
                       "--body-file", body_file(tmp_path, b"signed body\n"), *extra], env)


def verified(tmp_path, wire: bytes):
    eml = tmp_path / "piped.eml"
    eml.write_bytes(wire)
    return message_verify(eml)


# 1 ── --pipe: the bytes verify, the id is the id, no MTA, no route needed ──────

def test_pipe_hands_cmd_the_signed_mail_and_never_runs_the_mta(sender, keyed, tmp_path, cmd,
                                                              fake_sendmail):
    keyed["SESSIONMAIL_SENDMAIL"] = str(tmp_path / "no-such-mta")      # would refuse as a carrier
    rc, out, err = go(sender, keyed, tmp_path, "--pipe", cmd.line(), to="x+atom@some.realm")
    assert (rc, ) == (EX_OK, ), err
    assert fake_sendmail.wire is None and fake_sendmail.argv is None, "the MTA ran"
    wire = cmd.wire
    assert [v for k, v in headers_of(wire) if k.lower() == "message-id"] == [out.strip()]
    done = verified(tmp_path, wire)
    assert done.exit_code == 0, done.output
    assert "sent via pipe" in err and sys.executable in err
    assert cmd.runs == ["0"]


def test_pipe_qualifies_a_bare_from_with_the_origin(sender, keyed, tmp_path, cmd):
    rc, out, err = go(sender, keyed, tmp_path, "--pipe", cmd.line())
    assert rc == EX_OK, err
    frm = [v for k, v in headers_of(cmd.wire) if k == "From"]
    assert frm == [f"ivan@{TEST_ORIGIN}"]
    assert verified(tmp_path, cmd.wire).exit_code == 0


# 3 ── --pipe failures are the MTA's: exit 3 ────────────────────────────────────

def test_pipe_cmd_exit_1_is_exit_3_with_its_stderr(sender, keyed, tmp_path, cmd):
    rc, out, err = go(sender, keyed, tmp_path, "--pipe", cmd.line("rc=1", "err=nope"))
    assert (rc, out) == (EX_MTA, "") and "nope" in err and "exit 1" in err


def test_pipe_cmd_missing_is_exit_3_nothing_was_sent(sender, keyed, tmp_path):
    rc, out, err = go(sender, keyed, tmp_path, "--pipe", str(tmp_path / "no-such-cmd"))
    assert (rc, out) == (EX_MTA, "") and "NOTHING WAS SENT" in err


# 4 ── --also-pipe: after the MTA, the same bytes; its failure only warns ───────

def test_also_pipe_gets_the_bytes_the_mta_got(sender, keyed, tmp_path, cmd, fake_sendmail):
    rc, out, err = go(sender, keyed, tmp_path, "--also-pipe", cmd.line())
    assert rc == EX_OK, err
    assert fake_sendmail.wire is not None and cmd.wire == fake_sendmail.wire
    assert verified(tmp_path, cmd.wire).exit_code == 0
    assert [v for k, v in headers_of(cmd.wire) if k.lower() == "message-id"] == [out.strip()]


def test_also_pipe_never_runs_when_the_mta_refuses(sender, keyed, tmp_path, cmd, fake_sendmail):
    keyed["FAKE_SENDMAIL_RC"] = "1"
    rc, out, err = go(sender, keyed, tmp_path, "--also-pipe", cmd.line())
    assert rc == EX_MTA, err
    assert cmd.runs == []


def test_also_pipe_failure_is_a_warning_and_the_send_still_exits_0(sender, keyed, tmp_path, cmd,
                                                                  fake_sendmail):
    rc, out, err = go(sender, keyed, tmp_path, "--also-pipe", cmd.line("rc=1", "err=boom"))
    assert rc == EX_OK and out.strip().startswith("<"), err
    warn = [l for l in err.splitlines() if "also-pipe" in l]
    assert len(warn) == 1 and "⚠" in warn[0] and sys.executable in warn[0] and "boom" in warn[0]


def test_also_pipe_cmd_that_cannot_start_is_a_warning_too(sender, keyed, tmp_path, fake_sendmail):
    rc, out, err = go(sender, keyed, tmp_path, "--also-pipe", str(tmp_path / "no-such-cmd"))
    assert rc == EX_OK and "no-such-cmd" in err and "⚠" in err


# 5 ── --also-pipe under the drop: once, after the box file exists ───────────────

def test_also_pipe_under_the_drop_runs_once_after_the_box_file(sender, keyed, tmp_path, cmd,
                                                              drop_env):
    drop_env["WATCH_GLOB"] = str(Path(drop_env["SESSIONMAIL_ROOT"]) / "*/*/new/*")
    rc, out, err = go(sender, drop_env, tmp_path, "--also-pipe", cmd.line())
    assert rc == EX_OK, err
    assert len(dropped(drop_env)) >= 1
    assert cmd.runs == ["1"], "one run, with the box file already there"


# 6 ── refused, exit 2, nothing run ─────────────────────────────────────────────

@pytest.mark.parametrize("flags", [
    ["--pipe", "@", "--bcc", "x@y"],
    ["--also-pipe", "@", "--bcc", "x@y"],
    ["--pipe", "@", "--also-pipe", "@"],
    ["--pipe", ""],
    ["--pipe", 'a "b'],
    ["--also-pipe", ""],
], ids=["pipe-bcc", "also-bcc", "both", "empty", "open-quote", "also-empty"])
def test_a_bad_pipe_request_is_refused_before_anything_runs(sender, keyed, tmp_path, cmd,
                                                           fake_sendmail, flags):
    flags = [cmd.line() if f == "@" else f for f in flags]
    rc, out, err = go(sender, keyed, tmp_path, *flags)
    assert (rc, out) == (EX_REFUSED, ""), err
    assert fake_sendmail.wire is None and cmd.runs == []


# 7 ── a quoted argument is one argv item ───────────────────────────────────────

def test_a_quoted_argument_with_a_space_reaches_cmd_whole(sender, keyed, tmp_path, cmd):
    rc, out, err = go(sender, keyed, tmp_path, "--pipe", cmd.line("a b"))
    assert rc == EX_OK, err
    assert cmd.argv == ["a b"]


# 8 ── the MCP door has no pipe ─────────────────────────────────────────────────

def test_the_mcp_send_tool_has_no_pipe_parameter():
    from sessionmail import _mcp, message
    props = _mcp.server(message.cli, "message")._tool_manager.get_tool(
        "message_send").parameters["properties"]
    assert not [p for p in props if "pipe" in p]


def test_a_pipe_argument_to_the_mcp_tool_never_reaches_the_child(child):
    from test_mcp_send import SEND, call
    result, _ = call({**SEND, "pipe": "/bin/cat", "also_pipe": "/bin/cat"})
    assert child.seen is not None, "the child never ran"
    argv = child.seen["argv"]
    assert not [a for a in argv if "pipe" in a or a == "/bin/cat"], argv

