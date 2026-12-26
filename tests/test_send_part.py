"""`message send --part FILE`: one more form of the body, a leaf after it in a
multipart/alternative. The first use is a slide: its SVG beside its markdown,
one thing in two forms.

What is pinned here:

- the wire: one level, the words first, each part after them in the order
  given, typed by its file's extension, no Content-Disposition anywhere;
- the two wires that existed before are byte for byte what they were;
- signing needs nothing: the signature already digests every leaf, the
  verifier says GOOD with a `.svg` part, and a tamper inside the part is RED;
- a part with a line over 998 octets goes quoted-printable and comes back
  byte for byte, through an MTA that folds;
- notmuch finds a word that is only in the SVG (a SCRATCH database);
- every refusal sends nothing.
"""

from __future__ import annotations

import email
import os
import shutil
import subprocess

import pytest
from click.testing import CliRunner

from sessionmail import _sender, _sig
from sessionmail.message import cli
from test_send_long_lines import (FAKE_FOLDING_MTA, _through_the_mta, _verify,  # noqa: F401
                                  mta)
from test_sender import (HOST, bin_dir, env, fake_sendmail, keyed, root, send,  # noqa: F401
                         sender, verifier)

NOTMUCH = shutil.which("notmuch")

SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">\n'
       b'  <text x="1" y="5">quokkaword \xe2\x80\x94 only in the picture</text>\n'
       b'</svg>\n')
#: one line of it is past 998 octets, as a real slide's path data is
LONG_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg"><path d="'
            + b"M1 2 L3 4 " * 150 + b'"/><text>numbatword</text></svg>\n')


def _part(tmp_path, data: bytes = SVG, name: str = "tree.svg") -> str:
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def _req():
    return _sender.parse_argv(["beta", "--from", "eve", "--subject", "s"])


def _build(body=b"words\n", **kw) -> bytes:
    return _sender.build(_req(), body, host=HOST, date="D", message_id="<m@h>", references=[],
                         session="", signature=None, **kw)


# ── the wire ─────────────────────────────────────────────────────────────────

def test_a_part_is_a_leaf_after_the_words_in_one_alternative():
    wire = _build(parts=[("image/svg+xml", SVG)], boundary="B")
    msg = email.message_from_bytes(wire)
    assert msg.get_content_type() == "multipart/alternative"
    assert msg["Content-Transfer-Encoding"] == "8bit"            # RFC 2045 section 6.4
    text, svg = msg.get_payload()
    assert (text.get_content_type(), svg.get_content_type()) == ("text/plain", "image/svg+xml")
    assert text.get_payload(decode=True) == b"words\n"
    assert svg.get_payload(decode=True) == SVG
    assert svg.get_content_charset() == "utf-8"
    assert b"Content-Disposition" not in wire
    assert wire.endswith(b"\n--B--\n")


def test_the_page_comes_before_the_parts_and_the_order_given_is_kept():
    wire = _build(page=b"<p>words</p>\n", boundary="B",
                  parts=[("application/json", b'{"a": 1}\n'), ("image/svg+xml", SVG)])
    types = [p.get_content_type() for p in email.message_from_bytes(wire).get_payload()]
    assert types == ["text/plain", "text/html", "application/json", "image/svg+xml"]


def test_the_wires_that_existed_before_are_byte_for_byte_what_they_were():
    """The single part, and the words with their page: written out here as
    `build` wrote them before a part was possible."""
    head = _build().partition(b"\n\n")[0]
    assert _build() == head + b"\n\nwords\n"
    assert b"Content-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: 8bit" in head
    wire = _build(page=b"<p>words</p>\n", boundary="B")
    leaf = b"Content-Type: text/%s; charset=utf-8\nContent-Transfer-Encoding: 8bit\n\n"
    assert wire.partition(b"\n\n")[2] == (b"--B\n" + leaf % b"plain" + b"words\n"
                                          + b"\n--B\n" + leaf % b"html" + b"<p>words</p>\n"
                                          + b"\n--B--\n")
    assert _build(parts=[]) == _build()


def test_no_checker_of_the_verifier_finds_fault_with_a_part():
    wire = _build(parts=[("image/svg+xml", LONG_SVG)], boundary="B")
    assert _sig.mime_defects(wire) == []
    assert _sig.dispo_defects(wire) == []
    assert _sig.cte_defects(wire) == []
    assert len(_sig.digests(wire)) == 2
    assert _sig.leaf_types(wire) == ["text/plain", "image/svg+xml"]


def test_a_long_lined_part_goes_quoted_printable_and_decodes_exactly():
    wire = _build(parts=[("image/svg+xml", LONG_SVG)], boundary="B")
    assert max(len(line) for line in wire.split(b"\n")) <= 998
    text, svg = email.message_from_bytes(wire).get_payload()
    assert text["Content-Transfer-Encoding"] == "8bit"
    assert svg["Content-Transfer-Encoding"] == "quoted-printable"
    assert svg.get_payload(decode=True) == LONG_SVG


def test_the_boundary_is_absent_from_every_leaf():
    taken = "=_sesh890_" + "0" * 32
    part = [("image/svg+xml", b"<svg>" + taken.encode() + b"</svg>\n")]
    assert _sender.boundary_for(b"body\n", None, taken, part) != taken
    assert _sender.boundary_for(b"body\n", None, taken, [("image/svg+xml", SVG)]) == taken
    assert _sender.boundary_for(b"body\n", b"page\n", taken) == taken   # as it was called before


# ── the argv door, end to end ────────────────────────────────────────────────

def test_send_with_a_part_writes_it_typed_by_its_extension(sender, env, tmp_path, fake_sendmail):
    rc, out, err = send(sender, env, tmp_path, "--raw", "--part", _part(tmp_path), to="beta")
    assert rc == 0, err
    msg = email.message_from_bytes(fake_sendmail.wire)
    text, svg = msg.get_payload()
    assert svg.get_content_type() == "image/svg+xml"
    assert svg.get_payload(decode=True) == SVG
    assert text.get_payload(decode=True) == b"hello\n"


def test_two_parts_keep_their_order(sender, env, tmp_path, fake_sendmail):
    rc, _, err = send(sender, env, tmp_path, "--raw",
                      "--part", _part(tmp_path, b'{"a": 1}\n', "data.json"),
                      "--part", _part(tmp_path), to="beta")
    assert rc == 0, err
    types = [p.get_content_type() for p in email.message_from_bytes(fake_sendmail.wire).walk()]
    assert types == ["multipart/alternative", "text/plain", "application/json", "image/svg+xml"]


@pytest.mark.parametrize("flags, said", [
    (["--part", "{dir}/tree.png"], "is not one this send writes"),
    (["--part", "{dir}/nothing.svg"], "no such file"),
    (["--part", "{dir}"], "is not one this send writes"),
    (["--part", ""], "EMPTY path"),
    (["--part", "-"], "stdin is never read as a part"),
    (["--part", "{dir}/tree.svg", "--part", "{dir}/other.svg"], "a second image/svg+xml part"),
    (["--part", "{dir}/latin1.svg"], "is not UTF-8"),
    (["--part", "{dir}/blank.svg"], "has no body in it"),
    (["--part", "{dir}/nul.svg"], "NUL byte"),
    (["--part"], "--part needs a value"),
])
def test_a_bad_part_is_refused_and_nothing_is_sent(sender, env, tmp_path, fake_sendmail,
                                                  flags, said):
    _part(tmp_path)
    _part(tmp_path, SVG, "other.svg")
    _part(tmp_path, b"\x89PNG\r\n", "tree.png")
    _part(tmp_path, b"<svg>caf\xe9</svg>\n", "latin1.svg")
    _part(tmp_path, b" \n\n", "blank.svg")
    _part(tmp_path, b"<svg>\x00</svg>\n", "nul.svg")
    rc, out, err = send(sender, env, tmp_path, *[f.format(dir=tmp_path) for f in flags],
                        to="beta")
    assert rc == 2, err
    assert said in err, err
    assert out == ""
    assert fake_sendmail.wire is None            # the MTA was never handed a byte


def test_a_part_with_no_body_is_refused(sender, env, tmp_path, fake_sendmail):
    rc, out, err = sender.run(["beta", "--from", "eve", "--subject", "the point EOM",
                               "--no-body", "--part", _part(tmp_path)], env)
    assert rc == 2, err
    assert "--part with --no-body" in err
    assert fake_sendmail.wire is None            # the MTA was never handed a byte


def test_a_structured_caller_is_checked_as_the_file_door_is(env):
    req = _req()
    for parts, said in (([("image/png", b"x\n")], "is not a type a part may have"),
                        ([("image/svg+xml", SVG), ("image/svg+xml", SVG)], "a second"),
                        ([("image/svg+xml", b"\xff\n")], "is not UTF-8")):
        with pytest.raises(_sender.Refused, match=said):
            _sender.send(req, b"words\n", env, parts=parts)
    req.no_body = True
    with pytest.raises(_sender.Refused, match="a part with no body"):
        _sender.send(req, b"", env, parts=[("image/svg+xml", SVG)])


# ── signing needs nothing ────────────────────────────────────────────────────

def test_a_signed_mail_with_an_svg_part_verifies(sender, keyed, tmp_path, fake_sendmail,
                                                verifier):
    rc, _, err = send(sender, keyed, tmp_path, "--raw", "--part", _part(tmp_path), to="beta")
    assert rc == 0, err
    done = _verify(verifier, tmp_path, fake_sendmail.wire)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "✅ text/plain" in done.stdout, done.stdout
    assert "✅ image/svg+xml" in done.stdout, done.stdout


def test_a_long_lined_signed_part_verifies_after_an_mta_that_folds(sender, keyed, tmp_path,
                                                                  fake_sendmail, verifier):
    rc, _, err = send(sender, keyed, tmp_path, "--raw", "--part",
                      _part(tmp_path, LONG_SVG), to="beta")
    assert rc == 0, err
    raw = _through_the_mta(fake_sendmail.wire, tmp_path)
    assert b"\r\n " not in raw                                   # nothing was left to fold
    _, svg = email.message_from_bytes(raw).get_payload()
    assert svg.get_payload(decode=True) == LONG_SVG
    done = _verify(verifier, tmp_path, raw)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_tamper_inside_the_part_fails_verify(sender, keyed, tmp_path, fake_sendmail,
                                              verifier):
    rc, _, err = send(sender, keyed, tmp_path, "--raw", "--part", _part(tmp_path), to="beta")
    assert rc == 0, err
    wire = fake_sendmail.wire
    assert b"quokkaword" in wire
    done = _verify(verifier, tmp_path, wire.replace(b"quokkaword", b"quokkaworf", 1))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "ALTERED image/svg+xml" in done.stdout, done.stdout


def test_a_part_with_a_rendered_page_verifies_too(sender, keyed, tmp_path, fake_sendmail,
                                                 verifier):
    """To a registered human the page is one more form: words, page, SVG."""
    rc, _, err = send(sender, keyed, tmp_path, "--part", _part(tmp_path), to="judy")
    assert rc == 0, err
    msg = email.message_from_bytes(fake_sendmail.wire)
    assert [p.get_content_type() for p in msg.get_payload()] == ["text/plain", "text/html",
                                                                 "image/svg+xml"]
    done = _verify(verifier, tmp_path, fake_sendmail.wire)
    assert done.returncode == 0, done.stdout + done.stderr


# ── the click door ───────────────────────────────────────────────────────────

def test_message_send_part_goes_out_through_the_click_door(mta, tmp_path):
    body = tmp_path / "slide.md"
    body.write_text("# A slide\n\nIts words.\n")
    r = CliRunner().invoke(cli, ["send", "beta", "-s", "a slide", "-f", str(body),
                                 "--part", _part(tmp_path, LONG_SVG)])
    assert r.exit_code == 0, r.output
    (raw,) = mta.delivered()
    text, svg = email.message_from_bytes(raw).get_payload()
    assert text.get_payload(decode=True) == b"# A slide\n\nIts words.\n"
    assert svg.get_content_type() == "image/svg+xml"
    assert svg.get_payload(decode=True) == LONG_SVG


def test_message_send_part_with_no_body_is_refused_at_the_door(mta, tmp_path):
    r = CliRunner().invoke(cli, ["send", "beta", "-s", "the point EOM",
                                 "--part", _part(tmp_path)])
    assert r.exit_code == 2, r.output
    assert "--part with no body" in r.output
    assert mta.delivered() == []


# ── search ───────────────────────────────────────────────────────────────────

def test_notmuch_finds_a_word_that_is_only_in_the_svg(mta, tmp_path):
    """A SCRATCH database, a NOTMUCH_CONFIG of its own: never ~/.mail."""
    if NOTMUCH is None:
        pytest.skip("notmuch is not installed here")
    body = tmp_path / "slide.md"
    body.write_text("# A slide\n\nIts words.\n")
    for n, data in enumerate((SVG, LONG_SVG)):
        r = CliRunner().invoke(cli, ["send", "beta", "-s", f"slide {n}", "-f", str(body),
                                     "--part", _part(tmp_path, data)])
        assert r.exit_code == 0, r.output
    db = tmp_path / "notmuch-db"
    for sub in ("tmp", "new", "cur"):
        (db / "box" / sub).mkdir(parents=True)
    for n, raw in enumerate(mta.delivered()):
        (db / "box" / "new" / f"1922716800.M{n}P1.test").write_bytes(raw)
    config = tmp_path / "notmuch-config"
    config.write_text(f"[database]\npath={db}\n[new]\ntags=\n[maildir]\nsynchronize_flags=false\n")
    nm_env = {"NOTMUCH_CONFIG": str(config), "HOME": str(tmp_path), "PATH": os.defpath}
    subprocess.run([NOTMUCH, "new", "--quiet"], env=nm_env, check=True, capture_output=True)

    def count(word: str) -> int:
        return int(subprocess.run([NOTMUCH, "count", word], env=nm_env, check=True,
                                  capture_output=True, text=True).stdout)

    assert count("quokkaword") == 1        # only in the 8bit SVG
    assert count("numbatword") == 1        # only in the quoted-printable one
    assert count("words") == 2             # the body of both
    assert count("wombatword") == 0        # and a word in neither is not found
