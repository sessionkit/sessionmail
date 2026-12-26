"""send folds a --header over 998 octets (RFC 5322 2.1.1), at spaces only."""
from __future__ import annotations

import email
import re
from email import policy

import pytest
from click.testing import CliRunner
from test_send_long_lines import mta  # noqa: F401 (fixture)

from sessionmail import _sender
from sessionmail.message import cli

UNFOLD = re.compile(r"\r?\n(?=[ \t])")


def _ids(n=34):
    return ", ".join(f"<{i:04d}.{'x' * 20}@host.example>" for i in range(n))


def test_header_line_folds_and_unfolds_exactly():
    value = _ids()
    assert len(value) > 1000
    out = _sender.header_line("Meets", value)
    lines = out.split("\n")
    assert len(lines) > 1
    for ln in lines:
        assert len(ln) <= 78 or " " not in ln.strip()
    assert UNFOLD.sub("", out) == f"Meets: {value}"


def test_header_line_edge_998_unchanged_999_folds():
    name = "Meets"
    pad = 998 - len(f"{name}: ")
    value = ("a " * 600)[:pad - 1] + "b"
    assert len(f"{name}: {value}") == 998
    assert _sender.header_line(name, value) == f"{name}: {value}"
    value2 = value + "c"
    out = _sender.header_line(name, value2)
    assert "\n" in out and UNFOLD.sub("", out) == f"{name}: {value2}"


def test_validate_refuses_a_word_no_line_can_hold():
    import dataclasses
    base = _make_request()
    req = dataclasses.replace(base, headers=[("Meets", "ok " + "x" * 1000)])
    with pytest.raises(_sender.Refused) as e:
        _sender.validate(req)
    assert e.value.kind == "header"
    assert "'Meets'" in str(e.value) and "1000 octets" in str(e.value)


def _make_request():
    import inspect
    sig = inspect.signature(_sender.Request)
    kw = {}
    for k, p in sig.parameters.items():
        if p.default is inspect.Parameter.empty:
            kw[k] = "alpha" if k in ("from_", "to") else "s"
    kw["from_"] = "alpha"
    return _sender.Request(**kw)


def test_round_trip_through_the_folding_mta(mta, tmp_path):  # noqa: F811
    body = tmp_path / "b.txt"
    body.write_text("body\n")
    value = _ids()
    r = CliRunner().invoke(cli, ["send", "beta", "-s", "hdr", "--header", f"Meets: {value}",
                                 "-f", str(body)])
    assert r.exit_code == 0, r.output
    (raw,) = mta.delivered()
    msg = email.message_from_bytes(raw, policy=policy.default)
    assert msg["Meets"] == value


def test_build_writes_the_long_header_folded():
    """build() itself folds: the fake MTA folds body lines only, so the round
    trip above cannot tell a folded header from one long line."""
    import dataclasses
    value = _ids()
    req = dataclasses.replace(_make_request(), to="beta", headers=[("Meets", value)])
    raw = _sender.build(req, b"body\n", host="alpha", date="Wed, 16 Dec 2026 06:00:00 +1100",
                        message_id="<1.2@alpha>", references=[], session="", signature=None)
    head = raw.split(b"\n\n", 1)[0].decode()
    assert len(value) > _sender.LINE_MUST
    assert max(len(line) for line in head.split("\n")) <= _sender.LINE_MUST
    assert email.message_from_bytes(raw, policy=policy.default)["Meets"] == value


def test_header_line_counts_octets_not_characters():
    """RFC 5322 2.1.1 counts octets: 606 characters of UTF-8 are 1,006."""
    value = ("éé " * 200).strip()
    line = f"Meets: {value}"
    assert len(line) < _sender.LINE_MUST < len(line.encode("utf-8"))
    out = _sender.header_line("Meets", value)
    assert "\n" in out and UNFOLD.sub("", out) == line
