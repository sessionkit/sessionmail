"""nm-deliver with a baked map folder (KIT_MAP_DIR): an account's own maps.

The shims and the scratch notmuch are those of test_postfix_nm_deliver.py.
The own maps are `hash:<folder>/valias` and `hash:<folder>/vmailbox` in the
same postmap shim; postconf's maps stay at `hash:/maps/vmailbox`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from test_postfix_nm_deliver import NOTMUCH, WRAPPER, Db, Host, needs_notmuch, shim

LOOP = "expands to no final address in"


def bake(tmp: Path, folder: str) -> Path:
    """A copy of the wrapper with its `KIT_MAP_DIR=` line set to FOLDER."""
    lines = WRAPPER.read_text().split("\n")
    (at,) = [i for i, line in enumerate(lines) if line == "KIT_MAP_DIR="]
    lines[at] = f"KIT_MAP_DIR='{folder}'"
    path = tmp / "own" / "nm-deliver"
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(lines))
    path.chmod(0o755)
    return path


class Own:
    """A Host or Db whose recipient is served from its own map folder."""

    def __init__(self, host: Host):
        self.host = host
        self.dir = host.tmp / "maps"
        self.dir.mkdir()
        self.valias = f"hash:{self.dir}/valias"
        self.vmailbox = f"hash:{self.dir}/vmailbox"
        host.cfg["maps"].update({self.valias: {}, self.vmailbox: {}})
        self.scratch = host.tmp / "scratch"
        self.scratch.mkdir()
        host.env["TMPDIR"] = str(self.scratch)
        self.wrapper = bake(host.tmp, str(self.dir))

    def alias(self, key: str, value: str) -> None:
        self.host.cfg["maps"][self.valias][key] = value
        self.host.save()

    def box(self, key: str, value: str) -> None:
        self.host.cfg["maps"][self.vmailbox][key] = value
        self.host.save()

    def deliver(self, rcpt: str, **kw):
        kw.setdefault("wrapper", self.wrapper)
        return self.host.deliver(rcpt, **kw)


def fake(tmp_path: Path, mode: str = "ok") -> Own:
    host = Host(tmp_path)
    host.fake_notmuch(mode)
    return Own(host)


def inserts(own: Own) -> list[str]:
    return [c["argv"][-1].removeprefix("--folder=") for c in own.host.calls()
            if c["argv"][0] == "insert"]


def seat(own: Own) -> None:
    own.alias("alice@d", "alice@d, sid@d")
    own.alias("alice+memory@d", "alice+memory@d")
    own.box("alice@d", "agents/seat/")
    own.box("sid@d", "agents/session/")


def in_box(db: Db, box: str) -> list[Path]:
    return [p for p in db.files() if p.parent.parent == db.root / box]


# ---------------------------------------------------------------------------
# Real notmuch


@needs_notmuch
def test_a_seat_row_files_one_indexed_copy_in_each_box(tmp_path):
    own = Own(Db(tmp_path))
    seat(own)
    run = own.deliver("alice@d", msgid="seat@example.invalid")
    assert run.returncode == 0, run.stdout + run.stderr
    db = own.host
    assert len(db.files()) == 2
    for box in ("agents/seat", "agents/session"):
        (landed,) = in_box(db, box)
        assert "body of seat@example.invalid" in landed.read_text()
        assert db.count(f'id:seat@example.invalid and folder:"{box}"') == 1
    assert list(own.scratch.iterdir()) == []


@needs_notmuch
def test_an_identity_row_files_the_seat_box_only(tmp_path):
    own = Own(Db(tmp_path))
    seat(own)
    run = own.deliver("alice+memory@d")
    assert run.returncode == 0, run.stdout + run.stderr
    (landed,) = own.host.files()
    assert landed.parent.parent == own.host.root / "agents" / "seat"


@needs_notmuch
def test_a_retry_after_box_2_fails_leaves_one_file_in_each_box(tmp_path):
    db = Db(tmp_path)
    own = Own(db)
    seat(own)
    broken = tmp_path / "box2-is-broken"
    broken.touch()
    db.notmuch = str(shim(tmp_path / "bin" / "flaky-notmuch", f"""\
import os, sys
if sys.argv[1] == "insert" and sys.argv[-1] == "--folder=agents/session" and os.path.exists({str(broken)!r}):
    print("Error: boom", file=sys.stderr)
    sys.exit(1)
os.execv({NOTMUCH!r}, [{NOTMUCH!r}, *sys.argv[1:]])
"""))
    run = own.deliver("alice@d", msgid="retry@example.invalid")
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout.startswith("4.3.0 nm-deliver: notmuch insert failed (rc 1): Error: boom"), run.stdout
    assert run.stdout.splitlines()[0].endswith("(box agents/session)"), run.stdout
    assert len(in_box(db, "agents/seat")) == 1
    assert in_box(db, "agents/session") == []
    assert list(own.scratch.iterdir()) == []
    broken.unlink()
    run = own.deliver("alice@d", msgid="retry@example.invalid")
    assert run.returncode == 0, run.stdout + run.stderr
    assert len(in_box(db, "agents/seat")) == 1
    assert len(in_box(db, "agents/session")) == 1


# ---------------------------------------------------------------------------
# Fake notmuch


def test_a_right_side_outside_the_domain_is_skipped_and_the_rest_filed(tmp_path):
    own = fake(tmp_path)
    own.alias("alice@d", "alice@d x@elsewhere")
    own.box("alice@d", "agents/seat/")
    own.box("x@elsewhere", "agents/away/")
    run = own.deliver("alice@d")
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == "nm-deliver: skipped <x@elsewhere>: outside d: never forwarded\n"
    assert inserts(own) == ["agents/seat"]


def test_a_right_side_with_no_box_is_skipped(tmp_path):
    own = fake(tmp_path)
    own.alias("alice@d", "alice@d, stale@d")
    own.box("alice@d", "agents/seat/")
    run = own.deliver("alice@d")
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout == "nm-deliver: skipped <stale@d>: no box\n"
    assert inserts(own) == ["agents/seat"]


def test_a_recipient_where_nothing_resolves_bounces_and_runs_no_insert(tmp_path):
    own = fake(tmp_path)
    own.alias("alice@d", "stale@d, x@elsewhere")
    run = own.deliver("alice@d")
    assert run.returncode == 67, run.stdout + run.stderr
    assert run.stdout.startswith("5.1.1 <alice@d>: no mailbox mapping\n"), run.stdout
    assert "skipped <stale@d>: no box" in run.stdout
    assert own.host.calls() == []
    assert list(own.scratch.iterdir()) == []


def test_a_failed_insert_puts_the_status_line_before_the_skips(tmp_path):
    own = fake(tmp_path, "fail")
    own.alias("alice@d", "stale@d, alice@d")
    own.box("alice@d", "agents/seat/")
    run = own.deliver("alice@d")
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout.splitlines() == [
        "4.3.0 nm-deliver: notmuch insert failed (rc 1): Error: boom (box agents/seat)",
        "nm-deliver: skipped <stale@d>: no box"]


def test_an_insert_that_hangs_is_deferred_with_its_box(tmp_path):
    own = fake(tmp_path)
    own.box("alice@d", "agents/seat/")
    own.host.notmuch = str(shim(tmp_path / "bin" / "slow-insert", """\
import sys, time
if sys.argv[1] == "insert":
    time.sleep(60)
"""))
    run = own.deliver("alice@d", extra={"NM_DELIVER_TIMEOUT": "1"}, timeout=30)
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout.startswith("4.4.1 "), run.stdout
    assert run.stdout.splitlines()[0].endswith("(box agents/seat)"), run.stdout


def test_two_addresses_of_one_box_are_one_insert(tmp_path):
    own = fake(tmp_path)
    own.alias("alice@d", "a@d, b@d")
    own.box("a@d", "agents/seat/")
    own.box("b@d", "agents/seat/")
    run = own.deliver("alice@d")
    assert run.returncode == 0, run.stdout + run.stderr
    assert inserts(own) == ["agents/seat"]


def test_the_extension_is_cut_and_valias_is_never_asked_the_domain(tmp_path):
    own = fake(tmp_path)
    own.alias("alice@d", "SID@D")
    own.alias("@d", "other@d")
    own.box("sid@d", "agents/session/")
    own.box("other@d", "agents/other/")
    run = own.deliver("Alice+x@d")
    assert run.returncode == 0, run.stdout + run.stderr
    assert inserts(own) == ["agents/session"]
    assert "@d" not in own.host.lookups.read_text().split()


def chain(own: Own, hops: int) -> None:
    for i in range(hops):
        own.alias(f"a{i}@d", f"a{i + 1}@d")
    own.box(f"a{hops}@d", "agents/seat/")


def test_a_chain_of_8_hops_is_followed(tmp_path):
    own = fake(tmp_path)
    chain(own, 8)
    run = own.deliver("a0@d")
    assert run.returncode == 0, run.stdout + run.stderr
    assert inserts(own) == ["agents/seat"]


@pytest.mark.parametrize("hops", [9, 10])
def test_a_longer_chain_defers(tmp_path, hops):
    own = fake(tmp_path)
    chain(own, hops)
    run = own.deliver("a0@d")
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout == f"4.3.5 nm-deliver: <a0@d> expands past 8 rounds in {own.valias}\n"
    assert own.host.calls() == []


def test_a_loop_has_no_final_address_and_defers(tmp_path):
    own = fake(tmp_path)
    own.alias("a@d", "b@d")
    own.alias("b@d", "a@d")
    own.box("a@d", "agents/a/")
    own.box("b@d", "agents/b/")
    run = own.deliver("a@d")
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout == f"4.3.5 nm-deliver: <a@d> {LOOP} {own.valias} (a loop)\n"
    assert own.host.calls() == []


def test_a_cycle_with_a_way_out_files_each_box_once(tmp_path):
    """Rows that name each other and themselves are not a map fault."""
    own = fake(tmp_path)
    own.alias("a@d", "a@d, b@d")
    own.alias("b@d", "b@d, a@d")
    own.box("a@d", "agents/a/")
    own.box("b@d", "agents/b/")
    run = own.deliver("a@d")
    assert run.returncode == 0, run.stdout + run.stderr
    assert sorted(inserts(own)) == ["agents/a", "agents/b"]


def test_a_recipient_only_postconfs_maps_hold_bounces(tmp_path):
    own = fake(tmp_path)
    host = own.host
    host.row("alpha@d", "agents/alpha/")
    asked = tmp_path / "postconf.log"
    host.env["NM_DELIVER_POSTCONF"] = str(shim(tmp_path / "bin" / "logged-postconf", f"""\
import os, sys
with open({str(asked)!r}, "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
os.execv({str(host.postconf)!r}, [{str(host.postconf)!r}, *sys.argv[1:]])
"""))
    run = own.deliver("alpha@d")
    assert run.returncode == 67, run.stdout + run.stderr
    assert "recipient_delimiter" in asked.read_text()
    assert "virtual_mailbox_maps" not in asked.read_text()
    assert own.host.calls() == []


@pytest.mark.parametrize("name", ["gone", "a-file", "has$dollar", "relative"])
def test_a_map_folder_that_is_not_one_defers(tmp_path, name):
    own = fake(tmp_path)
    (tmp_path / "a-file").write_text("")
    (tmp_path / "has$dollar").mkdir()
    folder = "." if name == "relative" else str(tmp_path / name)
    run = own.deliver("alice@d", wrapper=bake(tmp_path, folder))
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout == (f"4.3.5 nm-deliver: map folder '{folder}' (set at install) "
                          "is not a folder\n")
    assert own.host.calls() == []


@pytest.mark.parametrize("which", ["valias", "vmailbox"])
def test_a_broken_own_map_defers(tmp_path, which):
    own = fake(tmp_path)
    own.box("alice@d", "agents/seat/")
    own.host.cfg["broken"] = [getattr(own, which)]
    own.host.save()
    run = own.deliver("alice@d")
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout.startswith("4.3.0 nm-deliver: postmap -q failed"), run.stdout
    assert own.host.calls() == []


def test_an_unsafe_value_in_the_own_vmailbox_defers(tmp_path):
    own = fake(tmp_path)
    own.alias("alice@d", "alice@d, sid@d")
    own.box("alice@d", "agents/seat/")
    own.box("sid@d", "agents/../x/")
    run = own.deliver("alice@d")
    assert run.returncode == 75, run.stdout + run.stderr
    assert run.stdout.startswith("4.3.5 nm-deliver: <sid@d> maps to"), run.stdout
    assert own.host.calls() == []


@pytest.mark.parametrize("head,msgid", [
    ("Message-ID: <plain@x>\n", "plain@x"),
    ("message-id:\n <folded@x>\r\n", "folded@x"),
    ('Message-ID: <q"uote@x>\n', 'q""uote@x'),
    ("Subject: none\n", None),
])
def test_the_message_id_it_asks_notmuch_for(tmp_path, head, msgid):
    """The header block only: the body's Message-ID line is not the mail's.
    With none, nothing is counted and the mail is filed."""
    own = fake(tmp_path)
    own.box("alice@d", "agents/seat/")
    run = subprocess.run([str(own.wrapper), "alice@d"], capture_output=True, text=True,
                         input=f"{head}\r\nMessage-ID: <body@x>\n",
                         env={**own.host.env, "NM_DELIVER_NOTMUCH": own.host.notmuch}, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
    counted = [c["argv"] for c in own.host.calls() if c["argv"][0] == "count"]
    assert counted == ([["count", f'id:"{msgid}" and folder:"agents/seat"']] if msgid else [])
    assert inserts(own) == ["agents/seat"]


def test_the_package_copy_expands_nothing(tmp_path):
    assert WRAPPER.read_text().split("\n").count("KIT_MAP_DIR=") == 1
    host = Host(tmp_path)
    host.fake_notmuch()
    host.row("alice@d", "agents/seat/")
    host.row("sid@d", "agents/session/")
    host.cfg["params"]["virtual_alias_maps"] = "hash:/maps/valias"
    host.cfg["maps"]["hash:/maps/valias"] = {"alice@d": "alice@d, sid@d"}
    host.save()
    run = host.deliver("alice@d", extra={"KIT_MAP_DIR": str(tmp_path), "TMPDIR": str(tmp_path)})
    assert run.returncode == 0, run.stdout + run.stderr
    (call,) = host.calls()
    assert call["argv"] == ["insert", "--keep", "--create-folder", "--folder=agents/seat"]
    assert host.lookups.read_text().split() == ["alice@d"]
