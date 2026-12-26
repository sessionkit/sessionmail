"""Identity packet 5: `message verify` checks a birth's commitment.

A birth mail (`Type: birth`) carries `Session-Id:` and `Pubkey:` headers. With a good
signature, the Pubkey must be the signing key and the Session-Id must be
sha256(pubkey wire)[:16] as a UUID; else BAD, rc 1, reason `birth-commitment`.
Real keys and the shipped verifier, through test_verify_json's rig.

Run: uv run pytest -q tests/test_verify_birth.py
"""
import json
import shutil

import pytest
from test_verify_json import Rig, keygen, wire

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None,
                                reason="ssh-keygen not on this machine")


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def birth(rig, sid=None, pubkey=None, kind=b"Type: birth\n", mid="b1"):
    sid = rig.sid if sid is None else sid
    extra = kind
    if sid:
        extra += f"Session-Id: {sid}\n".encode()
    if pubkey is not False:
        extra += f"Pubkey: {rig.keyline if pubkey is None else pubkey}\n".encode()
    return rig.v2(wire(mid, extra))


def test_a_birth_that_commits_to_its_signer_passes(rig):
    r = rig.run(birth(rig))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "birth             : ✅ id and key commit" in r.stdout


def test_an_uppercase_session_id_still_commits(rig):
    r = rig.run(birth(rig, sid=rig.sid.upper()))
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_session_id_one_digit_off_is_refused(rig):
    bad = rig.sid[:-1] + ("0" if rig.sid[-1] != "0" else "1")
    r = rig.run(birth(rig, sid=bad))
    assert r.returncode == 1
    assert "birth             : ❌ Session-Id does not re-derive from the signing key" in r.stdout
    assert "✅ id and key commit" not in r.stdout


def test_a_pubkey_of_another_key_is_refused(rig):
    kt, kb = keygen(rig.d / "third")
    r = rig.run(birth(rig, pubkey=f"{kt} {kb}"))
    assert r.returncode == 1
    assert "birth             : ❌ Pubkey is not the signing key" in r.stdout


def test_a_birth_with_no_session_id_is_refused(rig):
    r = rig.run(birth(rig, sid=""))
    assert r.returncode == 1
    assert "birth             : ❌ Session-Id does not re-derive" in r.stdout


def test_a_birth_with_no_pubkey_is_refused(rig):
    r = rig.run(birth(rig, pubkey=False))
    assert r.returncode == 1
    assert "birth             : ❌ Pubkey is not the signing key" in r.stdout


def test_a_mail_that_is_not_a_birth_prints_no_birth_line(rig):
    r = rig.run(birth(rig, sid="deadbeef", kind=b"Type: note\n"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "birth" not in r.stdout


def test_json_names_birth_commitment(rig):
    bad = rig.sid[:-1] + ("0" if rig.sid[-1] != "0" else "1")
    r = rig.run(birth(rig, sid=bad), "--json")
    assert r.returncode == 1
    obj = json.loads(r.stdout)
    assert obj["rc"] == 1 and obj["signature"] is None
    assert "birth-commitment" in r.stdout


def test_trust_fails_at_leg_1_with_the_reason(rig):
    bad = rig.sid[:-1] + ("0" if rig.sid[-1] != "0" else "1")
    r = rig.run(birth(rig, sid=bad), "--trust")
    assert r.returncode == 1
    assert r.stdout.strip().splitlines()[-1] == "TRUST: FAIL leg=1-signature reason=birth-commitment"


def test_a_raw_8bit_type_still_verifies(rig):
    """An undecodable byte (\\xff, never UTF-8) makes compat32 hand the
    header back as a Header, which has no .strip(): no traceback."""
    r = rig.run(birth(rig, kind=b"Type: b\xffrth\n"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Traceback" not in r.stderr and "birth" not in r.stdout


def test_a_raw_8bit_pubkey_is_refused_not_crashed(rig):
    r = rig.run(birth(rig, pubkey=False, kind=b"Type: birth\nPubkey: ssh-ed25519 AA\xc3\n"))
    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    assert "birth             : ❌ Pubkey is not the signing key" in r.stdout

