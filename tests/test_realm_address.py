"""message send, the drop and message path take a store's realm address.

Slice 3 of the store-names design. The
sender checks an address whose domain postfix serves against the maps, as it
checks one at this host. The drop keeps an address whose key the generator
printed. `message path NAME@REALM --why` names the box, and says when postfix
does not serve the realm yet. postfix's answers here are fakes: the live
refusal is proved at a live sitting.

From the review of the first patch:
the address branch in `resolve_box` answers a realm address alone, so an
address at this host, and a plus address at another host, resolve as they
did before; and `--why` says "cannot be delivered" only where the carrier is
an MTA, since the drop delivers by the generator's rows.
"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
from click.testing import CliRunner

from sessionmail import _drop, _seat
from sessionmail import _sender as sender
from sessionmail.message import cli

HOST = "testhost"
REALM = "fm.internal"
#: This machine's own name, as `_host.live` reads it: the path tests run in
#: process, so "this host" is the real one.
LIVE = socket.gethostname().split(".")[0].lower()


def _mkbox(d: Path) -> Path:
    for s in ("new", "cur", "tmp"):
        (d / s).mkdir(parents=True, exist_ok=True)
    return d


# ── the sender's pre-flight ──────────────────────────────────────────────────

@pytest.fixture
def postfix(tmp_path):
    """A PATH whose postconf serves HOST and REALM and whose postmap knows
    `atomkit@fm.internal` and `alpha@testhost`; every postmap key is logged."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "postconf").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *virtual_mailbox_domains*) echo "testhost, fm.internal" ;;\n'
        '  *virtual_mailbox_maps*) echo "hash:/fake/vmailbox"; echo "hash:/fake/valias" ;;\n'
        "esac\n")
    (b / "postmap").write_text(
        "#!/bin/sh\n"
        f'echo "$2" >> "{tmp_path}/asked"\n'
        'case "$2" in atomkit@fm.internal|alpha@testhost) echo box/; exit 0 ;; esac\n'
        "exit 1\n")
    for f in b.iterdir():
        f.chmod(0o755)
    return {"PATH": f"{b}:/usr/bin:/bin", "HOME": str(tmp_path)}, tmp_path / "asked"


def test_a_realm_address_with_a_row_passes(postfix):
    env, asked = postfix
    sender.preflight(sender.Request(to="atomkit@fm.internal"), HOST, env, [])
    assert "atomkit@fm.internal" in asked.read_text().split()


def test_a_typing_error_at_the_realm_is_refused_before_the_send(postfix):
    env, _ = postfix
    with pytest.raises(sender.Refused) as e:
        sender.preflight(sender.Request(to="alpha@testhost", cc=["nosuch@FM.internal"]),
                         HOST, env, [])
    assert e.value.code == sender.EX_MTA == 3
    assert "nosuch@fm.internal" in str(e.value) and "NOTHING WAS SUBMITTED" in str(e.value)
    assert "there is no mailbox row for that name at fm.internal" in str(e.value)


def test_a_realm_plus_address_is_looked_up_by_its_base(postfix):
    env, asked = postfix
    sender.preflight(sender.Request(to="atomkit+atom@fm.internal"), HOST, env, [])
    assert "atomkit@fm.internal" in asked.read_text().split()


def test_a_domain_postfix_does_not_serve_is_still_not_checked(postfix):
    env, asked = postfix
    sender.preflight(sender.Request(to="someone@example.com"), HOST, env, [])
    assert not asked.exists()


# ── the drop ─────────────────────────────────────────────────────────────────

def test_qualify_keeps_an_address_the_generator_printed():
    keys = {"atomkit@fm.internal": "agents/atomkit/"}
    assert _drop.qualify("Atomkit@FM.internal", HOST, None, keys) == "atomkit@fm.internal"
    assert _drop.qualify("atomkit+atom@fm.internal", HOST, None, keys) == "atomkit+atom@fm.internal"
    assert _drop.qualify("nosuch@fm.internal", HOST, None, keys) is None
    assert _drop.qualify("atomkit@fm.internal", HOST) is None          # no keys: as before
    assert _drop.qualify("alpha@testhost", HOST, None, keys) == "alpha@testhost"


def test_the_drop_plans_a_realm_address_to_its_box(tmp_path):
    box = _mkbox(tmp_path / "agents" / "atomkit")
    maps = _drop.Maps(tmp_path, HOST, {"atomkit@fm.internal": "agents/atomkit/",
                                       "atomkit@testhost": "agents/atomkit/"}, {},
                      env={"HOME": str(tmp_path)})
    maps._names = frozenset({HOST})
    assert _drop.plan(["atomkit@fm.internal"], maps) == [
        ("atomkit@fm.internal", "atomkit@fm.internal", box.resolve())]
    # A wrong name at a realm this host has stores in: the sender's words.
    with pytest.raises(_drop.NotDelivered) as e:
        _drop.plan(["nosuch@fm.internal"], maps)
    assert "there is no mailbox row for that name at fm.internal" in str(e.value)
    assert "not on this host" not in str(e.value)
    # A domain no row is keyed at is another host's, as before.
    with pytest.raises(_drop.NotDelivered) as e:
        _drop.plan(["someone@example.com"], maps)
    assert "not on this host" in str(e.value)


# ── message path ─────────────────────────────────────────────────────────────

@pytest.fixture
def realm_box(tmp_path, monkeypatch):
    base = tmp_path / "mail"
    box = _mkbox(base / "agents" / "fm.internal" / "foobar")
    proj = _mkbox(base / "agents" / "proj")
    monkeypatch.setenv("SESSIONMAIL_ROOT", str(base))
    monkeypatch.setenv("TM_AGENT_ADDRESS", "alpha")
    monkeypatch.setenv("SESSIONMAIL_SENDMAIL", "/usr/sbin/sendmail")     # the carrier is an MTA
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    monkeypatch.setattr(_seat, "_postfix_maps",
                        lambda p: ["hash:/fake/vmailbox"] if p == "virtual_mailbox_maps" else None)
    rows = {"foobar@fm.internal": "agents/fm.internal/foobar/", f"proj@{LIVE}": "agents/proj/"}
    asked: list[str] = []

    def lookup(key, maps):
        asked.append(key)
        return ("/fake/vmailbox", rows[key]) if key in rows else None

    monkeypatch.setattr(_seat, "_postmap_lookup", lookup)
    served = {"domains": HOST, "asked": asked, "proj": proj}
    monkeypatch.setattr(_seat, "_postconf_value", lambda p: {
        "virtual_mailbox_base": str(base),
        "virtual_mailbox_domains": served["domains"]}.get(p))
    # No generator is run: a miss in the compiled map is a miss.
    monkeypatch.setattr(_drop, "_print_argv",
                        lambda e: (_ for _ in ()).throw(_drop.NotDelivered("none", 69)))
    return box, served


def _path(*args):
    return CliRunner().invoke(cli, ["path", *args])


def test_path_names_the_box_and_says_the_realm_is_not_served_yet(realm_box):
    box, _ = realm_box
    r = _path("foobar@fm.internal", "--why")
    assert r.exit_code == 0, r.output
    assert r.stdout.strip() == str(box.resolve())
    assert "foobar@fm.internal -> agents/fm.internal/foobar/" in r.stderr
    assert "does not serve fm.internal" in r.stderr and "cannot be delivered" in r.stderr


def test_on_the_drop_why_does_not_say_cannot_be_delivered(realm_box, monkeypatch):
    """The drop delivers by the generator's rows, whatever postfix serves."""
    box, _ = realm_box
    monkeypatch.setenv("SESSIONMAIL_SENDMAIL", "drop")
    r = _path("foobar@fm.internal", "--why")
    assert r.exit_code == 0, r.output
    assert r.stdout.strip() == str(box.resolve())
    assert "foobar@fm.internal -> agents/fm.internal/foobar/" in r.stderr
    assert "cannot be delivered" not in r.stderr and "does not serve" not in r.stderr


def test_an_address_at_this_host_resolves_as_it_did(realm_box):
    """`proj@<this host>` has a mailbox row, and is still no box to `message
    path`, as on master: the address branch answers a realm address alone.
    The maps are never asked for it as an address."""
    _, ctx = realm_box
    for address in (f"proj@{LIVE}", f"proj@{LIVE}.example.ts.net"):
        r = _path(address)
        assert r.exit_code == 2, r.output
        assert f"no box '{address}'" in r.output
        assert "no mailbox row delivers" not in r.output
    assert f"proj@{LIVE}" not in ctx["asked"]


def test_a_plus_address_at_another_host_is_left_as_master_has_it(realm_box):
    """Master reads everything after the first `+` as the tag, so it answers
    `proj+memory@elsewhere` with THIS host's proj box. That is wrong, and it
    is not this slice's to change: with no row for the address, the branch
    steps aside and the old steps answer as before. A card is asked for it."""
    _, ctx = realm_box
    r = _path("proj+memory@elsewhere.example", "--why")
    assert r.exit_code == 0, r.output
    assert r.stdout.strip() == str(ctx["proj"])
    assert "proj@elsewhere.example" in ctx["asked"]      # the row was looked for, and is not there


def test_path_says_nothing_more_once_postfix_serves_the_realm(realm_box):
    box, served = realm_box
    served["domains"] = f"{HOST}, {REALM}"
    r = _path("FooBar+tag@fm.internal", "--why")
    assert r.exit_code == 0, r.output
    assert r.stdout.strip() == str(box.resolve())
    assert "cannot be delivered" not in r.stderr


def test_path_refuses_a_realm_name_with_no_row(realm_box):
    r = _path("nosuch@fm.internal")
    assert r.exit_code == 2
    assert "no mailbox row delivers nosuch@fm.internal" in r.output


def test_path_reads_the_generators_print_when_postfix_has_no_row(realm_box, monkeypatch, tmp_path):
    box, _ = realm_box
    monkeypatch.setattr(_seat, "_postmap_lookup", lambda key, maps: None)
    gen = tmp_path / "gen"
    gen.write_text("#!/bin/sh\nprintf 'foobar@fm.internal\\tagents/fm.internal/foobar/\\n'\n")
    gen.chmod(0o755)
    monkeypatch.setattr(_drop, "_print_argv",
                        lambda e: (tmp_path / "mail", HOST, str(gen), [], True))
    r = _path("foobar@fm.internal", "--why")
    assert r.exit_code == 0, r.output
    assert r.stdout.strip() == str(box.resolve())
    assert "the generator's print" in r.stderr
