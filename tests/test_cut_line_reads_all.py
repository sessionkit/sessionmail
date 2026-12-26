"""The cut line names one command that reads the rest: pager fix 4.

A ride cut a mail at 2,000 characters and ended "… 219 more - message read 4", and a
bare `message read 4` stops at 40 lines or 1,600 characters and says
"--full for the rest", so the pointer always cost a second call. The line
now names `message read --full ROW`, `--full` before the row, since a
pointer may be `-- ID`.
"""

from __future__ import annotations

import shlex

from click.testing import CliRunner

from sessionmail import _maildir, _views, _voice
from sessionmail.message import cli as message_cli
from test_message_list import deliver

BODY = "abcdefghi " * 250          # 2,500 characters: past the cap and past 1,600


def _setup(tmp_path, monkeypatch, mid: str = "long@example.invalid"):
    root = tmp_path / "mail" / "stores"
    monkeypatch.setenv("SESSIONMAIL_ROOT", str(root.parent))
    monkeypatch.setenv("TM_AGENT_ADDRESS", "alpha")
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    deliver(root, "alpha", "1923171201", subject="the long one", mid=mid, body=BODY + "\n")
    path = root / "alpha" / "new" / "1923171201.M1P1.host"
    return path, _maildir.parse(path, 1, True).message_id


def _cut_line_words(path, held: str, box: str = "alpha") -> list[str]:
    from email import policy
    from email.parser import BytesParser
    msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    p = _views.pointer(path.name, held, box)
    cut = _views.view(msg, p).body[-1]
    assert cut.startswith("… ") and " more - " in cut, cut
    return shlex.split(cut.split(" - ", 1)[1])


def test_the_cut_line_names_message_read_full():
    w = _voice.whole("x" * 2_010, "4", 2_000)
    assert w.more_line == "… 10 more - message read --full 4"


def test_the_command_the_cut_line_names_reads_it_all_in_one_call(tmp_path, monkeypatch):
    path, held = _setup(tmp_path, monkeypatch)
    words = _cut_line_words(path, held)
    assert words[:3] == ["message", "read", "--full"], words
    r = CliRunner().invoke(message_cli, ["read", "--peek", *words[2:]])
    assert r.exit_code == 0, r.output
    assert BODY.rstrip() in r.output
    assert "cut here" not in r.output


def test_without_full_the_same_row_is_cut_again(tmp_path, monkeypatch):
    """Why: the old pointer, a bare `message read ROW`, shows less than the
    ride gave and asks for a second call."""
    path, held = _setup(tmp_path, monkeypatch)
    words = [w for w in _cut_line_words(path, held) if w != "--full"]
    r = CliRunner().invoke(message_cli, ["read", "--peek", *words[2:]])
    assert "cut here" in r.output and "--full for the rest" in r.output


def test_a_leading_dash_id_still_opens_with_full_before_the_end_of_options(
        tmp_path, monkeypatch):
    path, held = _setup(tmp_path, monkeypatch, mid="-rf@h")
    words = _cut_line_words(path, held, box="nowhere")         # the by-id form
    assert words[2:4] == ["--full", "--"], words
    r = CliRunner().invoke(message_cli, ["read", "--peek", *words[2:]])
    assert r.exit_code == 0, r.output
    assert BODY.rstrip() in r.output
