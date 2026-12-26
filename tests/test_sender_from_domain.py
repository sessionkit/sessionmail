"""`postfix.from_domain`: the postfix path qualifies a bare From before it signs.

Two accounts on one machine would otherwise send From the same domain, the one
postfix appends. The envelope sender (`-f`) follows the From. Unset, the From
stays bare. No live key and no live box: a capturing sendmail and the suite's
sandbox settings home. Only the signature test takes a key (`keyed`'s throwaway
agent); the From and the envelope are the same signed or not.
"""

from __future__ import annotations

import json

import pytest
from conftest import write_mail_settings

from sessionmail import _operator
from test_sender import (fake_sendmail, headers_of,  # noqa: F401
                         bin_dir, env, keyed, root, sender)
from test_sender_v2 import crypto_ok, send_req

DOMAIN = "realm.example"


@pytest.fixture(autouse=True)
def own_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(tmp_path))


def sent_from(fake) -> tuple[str, str]:
    """The wire's From and the envelope sender, `-f`'s value."""
    argv = fake.argv
    return dict(headers_of(fake.wire))["From"], argv[argv.index("-f") + 1].strip()


def test_the_variable_qualifies_a_bare_from_and_the_envelope(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env)
    assert sent_from(fake_sendmail) == (f"ivan@{DOMAIN}", f"ivan@{DOMAIN}")


def test_the_signature_covers_the_qualified_from(sender, keyed, fake_sendmail):
    keyed["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, keyed)
    wire = fake_sendmail.wire
    assert crypto_ok(wire, keyed["SESSIONMAIL_ORIGIN"])
    signed_from = f"From: ivan@{DOMAIN}\n".encode()          # the wire's first line
    assert wire.startswith(signed_from)
    forged = wire.replace(signed_from, b"From: ivan@other.example\n", 1)
    assert not crypto_ok(forged, keyed["SESSIONMAIL_ORIGIN"])


def test_the_settings_file_qualifies_too(sender, env, fake_sendmail):
    write_mail_settings(_operator.settings_home(), json.dumps(
        {"version": 1, "hooks": False, "postfix": {"from_domain": DOMAIN}}))
    send_req(sender, env)
    assert sent_from(fake_sendmail) == (f"ivan@{DOMAIN}", f"ivan@{DOMAIN}")


def test_unset_leaves_from_and_envelope_bare(sender, env, fake_sendmail):
    assert "SESSIONMAIL_FROM_DOMAIN" not in env
    send_req(sender, env)
    assert sent_from(fake_sendmail) == ("ivan", "ivan")


def test_a_display_name_is_kept(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, from_="Ivan <ivan>")
    assert sent_from(fake_sendmail) == (f"Ivan <ivan@{DOMAIN}>", f"ivan@{DOMAIN}")


def test_a_qualified_from_is_left_alone(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, from_="ivan@elsewhere.example")
    assert sent_from(fake_sendmail) == ("ivan@elsewhere.example", "ivan@elsewhere.example")


# ── the sender's own bare addresses follow the From ──────────────────────────
# A bare recipient gets postfix's myorigin in transit: in a second account on
# one host, that is the other account's twin. Own addresses only: SEAT and
# SEAT+tag; every other bare name stays as typed.

def rcpts(fake) -> dict[str, str]:
    h = dict(headers_of(fake.wire))
    return {k: h[k] for k in ("To", "Cc", "Bcc") if k in h}


def test_an_own_bare_tag_address_follows_the_from_domain(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, to="ivan+memory")
    assert rcpts(fake_sendmail)["To"] == f"ivan+memory@{DOMAIN}"


def test_the_own_bare_seat_follows_too(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, to="ivan")
    assert rcpts(fake_sendmail)["To"] == f"ivan@{DOMAIN}"


def test_other_bare_names_stay_bare(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, to="eve", cc=["trent", "ivanna"])
    assert rcpts(fake_sendmail) == {"To": "eve", "Cc": "trent, ivanna"}


def test_cc_and_bcc_own_addresses_follow(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, to="eve", cc=["ivan+ask", "trent"], bcc=["IVAN+Memory"])
    assert rcpts(fake_sendmail) == {"To": "eve", "Cc": f"ivan+ask@{DOMAIN}, trent",
                                    "Bcc": f"IVAN+Memory@{DOMAIN}"}


def test_a_display_name_on_an_own_address_is_kept(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, from_="Ivan <ivan>", to="Ivan <ivan+memory>")
    assert rcpts(fake_sendmail)["To"] == f"Ivan <ivan+memory@{DOMAIN}>"


def test_an_own_address_already_qualified_is_left_alone(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, to="ivan+memory@elsewhere.example")
    assert rcpts(fake_sendmail)["To"] == "ivan+memory@elsewhere.example"


def test_unset_leaves_an_own_bare_address_bare(sender, env, fake_sendmail):
    assert "SESSIONMAIL_FROM_DOMAIN" not in env
    send_req(sender, env, to="ivan+memory")
    assert rcpts(fake_sendmail)["To"] == "ivan+memory"


def test_a_qualified_from_still_keeps_its_own_bare_address(sender, env, fake_sendmail):
    env["SESSIONMAIL_FROM_DOMAIN"] = DOMAIN
    send_req(sender, env, from_="ivan@elsewhere.example", to="ivan+memory")
    assert rcpts(fake_sendmail)["To"] == f"ivan+memory@{DOMAIN}"
