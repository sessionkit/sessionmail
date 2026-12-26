"""`_index` root mode (S12b): `atom root --notmuch-config` names the index the
`memory` verbs read.

`atom` is a stub on a tmp PATH: it prints $STUB_CONFIG, says one thing on
stderr and exits $STUB_EXIT. Every env here is built from nothing, so no real
`atom`, ATOMSTORE_ROOT or notmuch variable reaches a call.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fakes import write_fake

from sessionmail import _index, _mhs

NOTMUCH = shutil.which("notmuch")
ASK = "atom root --notmuch-config"

STUB = """#!/bin/sh
echo "$*" >> "$STUB_LOG"
[ -n "$STUB_SLEEP" ] && exec sleep "$STUB_SLEEP"
echo "$STUB_CONFIG"
echo "first line" >&2
echo "stub says no" >&2
exit "$STUB_EXIT"
"""


@pytest.fixture(autouse=True)
def fresh_resolver():
    _index.clear_cache()
    yield
    _index.clear_cache()


def base_env(tmp: Path, **extra: str) -> dict[str, str]:
    """A scratch HOME and XDG dir, no `atom` on PATH, plus EXTRA."""
    (tmp / "home").mkdir(exist_ok=True)
    return {"HOME": str(tmp / "home"), "XDG_CONFIG_HOME": str(tmp / "xdg"),
            "SESSIONMAIL_ROOT": str(tmp / "mail"), "PATH": "/usr/bin:/bin", **extra}


def stub_env(tmp: Path, code: int, **extra: str) -> dict[str, str]:
    """`base_env` with the stub `atom` first on PATH, exiting CODE."""
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "atom"
    stub.write_text(STUB)
    stub.chmod(0o755)
    (tmp / "root-config").write_text("[database]\n")
    env = base_env(tmp, STUB_EXIT=str(code), STUB_LOG=str(tmp / "atom.log"),
                   STUB_CONFIG=str(tmp / "root-config"), **extra)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return env


def host_profile(tmp: Path, text: str = "[database]\n") -> Path:
    path = tmp / "xdg" / "notmuch" / "sessionkit" / "config"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def no_host(monkeypatch):
    def never(env):
        raise AssertionError("the host index was resolved")

    monkeypatch.setattr(_index, "_host", never)


def test_exit_0_is_root_mode_with_that_config(tmp_path, no_host):
    env = stub_env(tmp_path, 0, SESSIONMAIL_INDEX="root")
    r = _index.resolve(env)
    assert (r.mode, r.config, r.via, r.refused) == (
        "root", tmp_path / "root-config", ASK, False)
    assert (tmp_path / "atom.log").read_text() == "root --notmuch-config\n"
    assert "root" in _index.MODES


def test_exit_0_naming_nothing_is_refused(tmp_path, no_host):
    env = stub_env(tmp_path, 0, SESSIONMAIL_INDEX="root")
    env["STUB_CONFIG"] = ""
    r = _index.resolve(env)
    assert (r.mode, r.config, r.refused) == ("root", None, True)
    assert f"`{ASK}` named no file (empty output)" in r.refusal


def test_exit_0_naming_a_path_that_is_not_a_file_is_refused(tmp_path, no_host):
    env = stub_env(tmp_path, 0, SESSIONMAIL_INDEX="root")
    env["STUB_CONFIG"] = str(tmp_path / "typo.config")
    r = _index.resolve(env)
    assert (r.mode, r.config, r.refused) == ("root", None, True)
    assert f"`{ASK}` named {tmp_path / 'typo.config'}, which is not a file" in r.refusal


def test_exit_3_is_host(tmp_path):
    path = host_profile(tmp_path)
    r = _index.resolve(stub_env(tmp_path, 3, SESSIONMAIL_INDEX="root"))
    assert r.host and r.config == path


@pytest.mark.parametrize("code", [1, 2])
def test_any_other_exit_is_refused_and_never_host(tmp_path, no_host, code):
    host_profile(tmp_path)
    r = _index.resolve(stub_env(tmp_path, code, SESSIONMAIL_INDEX="root"))
    assert r.refused and r.config is None and not r.host
    assert f"`{ASK}` exit {code}: stub says no" in r.refusal
    assert "first line" not in r.refusal, "stderr's last line only"
    assert r.refusal.endswith("SESSIONMAIL_INDEX=root refuses the host index")


def test_a_timeout_is_refused(tmp_path, no_host, monkeypatch):
    monkeypatch.setattr(_index, "ROOT_TIMEOUT", 0.3)
    r = _index.resolve(stub_env(tmp_path, 0, SESSIONMAIL_INDEX="root", STUB_SLEEP="5"))
    assert r.refused and f"`{ASK}` did not run: no answer in 0.3 s" in r.refusal


def test_atom_missing_with_a_root_set_is_refused(tmp_path, no_host):
    host_profile(tmp_path)
    env = base_env(tmp_path, ATOMSTORE_ROOT=str(tmp_path / "stores"))
    got = _index.memory_env(env)
    assert got["SESSIONMAIL_INDEX"] == "root"
    r = _index.resolve(got)
    assert r.refused and ASK in r.refusal and "not on PATH" in r.refusal


@pytest.mark.parametrize("extra", [{}, {"ATOMSTORE_ROOT": ""}])
def test_atom_missing_with_no_root_is_host(tmp_path, extra):
    path = host_profile(tmp_path)
    env = base_env(tmp_path, **extra)
    got = _index.memory_env(env)
    assert got == env and "SESSIONMAIL_INDEX" not in got
    r = _index.resolve(got)
    assert r.host and r.config == path


def test_memory_env_turns_root_on_when_atom_times_out(tmp_path, monkeypatch):
    monkeypatch.setattr(_index, "ROOT_TIMEOUT", 0.3)
    env = stub_env(tmp_path, 3, STUB_SLEEP="5")
    assert _index.memory_env(env) == {**env, "SESSIONMAIL_INDEX": "root"}


@pytest.mark.parametrize("code, on", [(0, True), (1, True), (2, True), (3, False)])
@pytest.mark.parametrize("unset", [{}, {"SESSIONMAIL_INDEX": ""}])
def test_memory_env_turns_root_on_for_any_exit_but_3(tmp_path, code, on, unset):
    env = stub_env(tmp_path, code, **unset)
    before = dict(env)
    got = _index.memory_env(env)
    assert got == ({**env, "SESSIONMAIL_INDEX": "root"} if on else env)
    assert env == before, "the caller's dict is not edited"


@pytest.mark.parametrize("value", ["host", "store"])
def test_memory_env_leaves_a_set_switch_alone(tmp_path, value):
    env = stub_env(tmp_path, 0, SESSIONMAIL_INDEX=value, ATOMSTORE_ROOT="/x")
    assert _index.memory_env(env) == env
    assert not (tmp_path / "atom.log").exists(), "nothing is asked"


# --- the oracle child: root's config, never root's switch ---------------------

ORACLE = """#!{python}
import json, os
with open(os.environ["ORACLE_LOG"], "w") as log:
    json.dump(dict(os.environ), log)
"""


def test_the_oracle_child_gets_the_config_and_not_the_switch(tmp_path):
    """A `message` a script-mail starts under `memory run` stays on host."""
    env = stub_env(tmp_path, 0, ORACLE_LOG=str(tmp_path / "oracle.json"))
    oracle = str(write_fake(tmp_path / "bin" / "fake-mhs", ORACLE))
    env[_mhs.ORACLE_VAR] = oracle
    assert _mhs.run([oracle, "run"], env=env) == 0
    child = json.loads((tmp_path / "oracle.json").read_text())
    assert child["NOTMUCH_CONFIG"] == str(tmp_path / "root-config")
    assert "SESSIONMAIL_INDEX" not in child


# --- end to end: `memory ls /` against the real engine -----------------------


def notmuch_db(tmp: Path, name: str, config: Path, *subjects: str) -> None:
    """A scratch database under TMP/NAME holding one mail per subject, indexed,
    with CONFIG naming it."""
    root = tmp / name
    for sub in ("cur", "new", "tmp"):
        (root / "box" / sub).mkdir(parents=True)
    for i, subject in enumerate(subjects):
        (root / "box" / "new" / f"{i}.M{i}P1.test").write_text(
            f"From: claude@example.invalid\nTo: claude@example.invalid\n"
            f"Subject: {subject}\nDate: Sun, 9 Jun 2030 12:34:56 +1000\n"
            f"Message-ID: <{name}-{i}@x>\n\nbody\n")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f"[database]\npath={root}\n[user]\nname=t\n"
                      "primary_email=t@example.invalid\n[new]\ntags=unread\n")
    run = subprocess.run([NOTMUCH, f"--config={config}", "new", "--no-hooks", "--quiet"],
                         env={"HOME": str(tmp), "PATH": "/usr/bin:/bin"},
                         capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr


@pytest.mark.skipif(NOTMUCH is None, reason="notmuch is not installed")
@pytest.mark.parametrize("code", [0, 3, 2])
def test_memory_ls_reads_the_index_atom_names(tmp_path, code):
    # The seat's root hint: the one memory root, by Message-ID.
    env = stub_env(tmp_path, code, CLAUDE_CODE_AGENT="claude", CLAUDE_ROOT="rootdb-0@x",
                   SESSIONMAIL_SENDMAIL="drop", SESSIONMAIL_VMAILBOX_GEN="/usr/bin/true")
    env["PATH"] += f":{Path(NOTMUCH).parent}"
    notmuch_db(tmp_path, "rootdb", tmp_path / "root-config", "[ROOT]")
    notmuch_db(tmp_path, "hostdb", host_profile(tmp_path))
    p = subprocess.run([sys.executable, "-m", "sessionmail.memory", "ls", "/"],
                       capture_output=True, text=True, env=env, timeout=120, check=False)
    if code == 0:
        assert p.returncode == 0, p.stderr
        assert "[ROOT] from claude ✓" in p.stdout, p.stdout + p.stderr
    elif code == 3:
        assert p.returncode == 1, p.stdout + p.stderr
        assert "<rootdb-0@x> is not in the store" in p.stderr, p.stderr
        assert p.stdout == ""
    else:
        assert p.returncode == 2, p.stdout + p.stderr
        assert f"`{ASK}` exit 2: stub says no" in p.stderr, p.stderr
        assert p.stdout == ""
