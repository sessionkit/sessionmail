"""vmailbox-gen keys each store by its Name, at the host and the realm.

Slice 2 of the store-names design: a
folder's `.store-pin` gives NAME@host and NAME@fqdn, and atom gives
NAME@REALM. What this file holds, each from the slice or from the review
of its first patch:

- the folder walk's rows are printed as they always were; a store's row gives
  way on a key that is taken, and stderr names both;
- only the mailbox map asks atom, once a run, and only when some folder holds
  a pin: the alias run asks nothing;
- the last good realm rows are written by the writing run alone. No print
  mode writes beside the map, and a print reads the kept rows of ITS tree
  instead of calling atom;
- the atom call is cut at SESSIONMAIL_ATOM_TIMEOUT seconds, and a cut, a
  failure or a missing atom all leave the kept rows serving, each only while
  its folder still holds a pin of that Name.

atom here is a fake script: it prints a tsv, fails, hangs, or counts its
calls. Every run names `--out` under tmp_path, so the kept rows it could read
are never this machine's own. Several tests run a second time under the
plain PATH a launch agent has: on a Mac that is the stock bash 3.2 and awk.
"""

from __future__ import annotations

import os
import subprocess
import time
from importlib.resources import as_file, files
from pathlib import Path

import pytest

from test_postfix_vmailbox_gen import SEAT_NOTE, _valias, needs_jq

HOST = "testhost"
SUFFIX = "example.ts.net"
FQDN = f"{HOST}.{SUFFIX}"
HEADER = "name\trealm\taddress\tfolder"
PLAIN = "/usr/bin:/bin:/usr/sbin:/sbin"
ATOMKIT = "atomkit\tfm.internal\tatomkit@fm.internal\tagents/atomkit/"
SESSIONKIT = "sessionkit\tfm.internal\tsessionkit@fm.internal\tagents/sessionkit-store/"

both_paths = pytest.mark.parametrize("path", [None, PLAIN], ids=["path", "plain-path"])


@pytest.fixture
def generator() -> Path:
    with as_file(files("sessionmail").joinpath("postfix/vmailbox-gen")) as path:
        yield Path(path)


def _box(path: Path, pin: str | None = None) -> None:
    for leaf in ("new", "cur", "tmp"):
        (path / leaf).mkdir(parents=True)
    if pin is not None:
        (path / ".store-pin").write_text(
            f"store: abc\nroot: <r@x>\nname: {pin}\ntype: program\n")


def _fake_atom(tmp_path: Path, body: str) -> Path:
    atom = tmp_path / "fakebin" / "atom"
    atom.parent.mkdir(exist_ok=True)
    atom.write_text("#!/bin/sh\n" + body)
    atom.chmod(0o755)
    return atom


def _tsv(*rows: str) -> str:
    text = "\n".join((HEADER, *rows)) + "\n"
    return f"cat <<'EOF'\n{text}EOF\necho 'atom: 2 stores' >&2\n"


def _counting(tmp_path: Path, *rows: str) -> tuple[Path, Path]:
    """An atom that answers ROWS and adds a line to the calls file each run."""
    calls = tmp_path / "atom-calls"
    return _fake_atom(tmp_path, f'echo "$*" >> "{calls}"\n' + _tsv(*rows)), calls


def _calls(calls: Path) -> int:
    return len(calls.read_text().splitlines()) if calls.exists() else 0


def _run(generator: Path, tmp_path: Path, atom: Path | str | None, *args: str,
         path: str | None = None, limit: int | None = None, valias: bool = False):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": path or os.environ.get("PATH", PLAIN),
        "HOME": str(home),
        "TMPDIR": str(tmp_path),
        "MAGICDNS_SUFFIX": SUFFIX,
        "LC_ALL": "C",
        "SESSIONMAIL_ATOM": str(atom) if atom is not None else str(tmp_path / "no-atom"),
    }
    if limit is not None:
        env["SESSIONMAIL_ATOM_TIMEOUT"] = str(limit)
    return subprocess.run(
        [str(generator), "--host", HOST, "--root", str(tmp_path / "root"),
         "--out", str(tmp_path / "map" / "vmailbox"),
         *([] if valias else ["--no-valias"]), *args],
        capture_output=True, text=True, env=env, check=False)


def _rows(out: str) -> set[str]:
    return set(out.splitlines())


def _realm(text: str) -> list[str]:
    return sorted(x for x in text.splitlines() if "@fm.internal" in x)


def _tree(tmp_path: Path) -> list[tuple[str, int, int]]:
    """Every path under tmp_path with its size and mtime, less the counting
    stub's own log."""
    return sorted((str(p), p.stat().st_size if p.is_file() else -1, p.stat().st_mtime_ns)
                  for p in tmp_path.rglob("*") if p.name != "atom-calls")


@pytest.fixture
def boxes(tmp_path: Path) -> Path:
    agents = tmp_path / "root" / "agents"
    _box(agents / "atomkit", pin="atomkit")
    # The rename-adopt layout: the folder keeps its old name, the pin the new.
    _box(agents / "sessionkit-store", pin="sessionkit")
    _box(agents / "plain")
    (tmp_path / "map").mkdir()
    (tmp_path / "home").mkdir()
    return agents


@pytest.fixture
def kept(generator, tmp_path, boxes) -> Path:
    """One good writing run: the map is written and the realm rows are kept."""
    good = _fake_atom(tmp_path, _tsv(ATOMKIT, SESSIONKIT))
    r = _run(generator, tmp_path, good, "--no-postmap")
    assert r.returncode == 0, r.stderr
    k = tmp_path / "map" / "vmailbox.realm"
    assert k.is_file()
    return k


# ── host rows from the pin ───────────────────────────────────────────────────

@both_paths
def test_a_pin_names_its_folder_at_the_host(generator, tmp_path, boxes, path):
    r = _run(generator, tmp_path, _fake_atom(tmp_path, _tsv()), "--print", path=path)
    assert r.returncode == 0, r.stderr
    rows = _rows(r.stdout)
    assert f"sessionkit@{HOST}\tagents/sessionkit-store/" in rows
    assert f"sessionkit@{FQDN}\tagents/sessionkit-store/" in rows
    assert f"sessionkit-store@{HOST}\tagents/sessionkit-store/" in rows
    # A pin of the folder's own name adds nothing: one row a key.
    assert sorted(x for x in rows if x.startswith("atomkit@")) == sorted(
        [f"atomkit@{HOST}\tagents/atomkit/", f"atomkit@{FQDN}\tagents/atomkit/"])
    assert r.stderr == ""


@both_paths
def test_the_folder_walk_keeps_its_row(generator, tmp_path, boxes, path):
    # A store named for another folder: the folder keeps it, stderr names both.
    _box(boxes / "squatter", pin="plain")
    r = _run(generator, tmp_path, _fake_atom(tmp_path, _tsv()), "--print", path=path)
    assert r.returncode == 0, r.stderr
    assert f"plain@{HOST}\tagents/plain/" in _rows(r.stdout)
    assert f"plain@{HOST}\tagents/squatter/" not in _rows(r.stdout)
    assert f"plain@{HOST} stays with agents/plain/" in r.stderr
    assert "agents/squatter/" in r.stderr


def test_two_folders_on_one_key_are_both_printed_as_before(generator, tmp_path, boxes):
    """`proj` flat and `proj` under a store folder share `proj@host`. Master
    printed both rows (postfix takes the first in C order, and `two_boxes`
    reads by that rule); a pin elsewhere in the tree changes neither."""
    _box(boxes / "proj")
    (boxes / "store").mkdir()
    (boxes / "store" / ".tm-store").write_text("")
    _box(boxes / "store" / "proj")
    r = _run(generator, tmp_path, _fake_atom(tmp_path, _tsv()), "--print")
    assert r.returncode == 0, r.stderr
    assert [x for x in r.stdout.splitlines() if x.startswith(f"proj@{HOST}\t")] == [
        f"proj@{HOST}\tagents/proj/", f"proj@{HOST}\tagents/store/proj/"]
    assert "stays with" not in r.stderr


@both_paths
def test_two_stores_of_one_name_the_first_folder_in_byte_order(generator, tmp_path, boxes, path):
    """The walk meets `B-store` first (C order of the raw names); the map's
    paths are folded, and `agents/a-store/` is first in byte order. The
    answer does not follow the walk, so it is the same from every caller."""
    _box(boxes / "B-store", pin="shared")
    _box(boxes / "a-store", pin="shared")
    r = _run(generator, tmp_path, _fake_atom(tmp_path, _tsv()), "--print", path=path)
    assert r.returncode == 0, r.stderr
    assert [x for x in r.stdout.splitlines() if x.startswith("shared@")] == [
        f"shared@{HOST}\tagents/a-store/", f"shared@{FQDN}\tagents/a-store/"]
    assert "two stores are named shared: agents/a-store/ has the name" in r.stderr
    assert "agents/b-store/" in r.stderr


# ── realm rows from atom ─────────────────────────────────────────────────────

@both_paths
def test_realm_rows_come_from_atom_stdout_only(generator, tmp_path, boxes, path):
    # The realm's own store has a box and NO address: an empty field, not a
    # field to fold away, so its folder is never read as its address.
    _box(boxes / "fm.internal", pin="fm.internal")
    atom = _fake_atom(tmp_path, _tsv(
        ATOMKIT, SESSIONKIT, "fm.internal\tfm.internal\t\tagents/fm.internal/"))
    r = _run(generator, tmp_path, atom, "--print", path=path)
    assert r.returncode == 0, r.stderr
    assert _realm(r.stdout) == ["atomkit@fm.internal\tagents/atomkit/",
                                "sessionkit@fm.internal\tagents/sessionkit-store/"]
    assert "atom: 2 stores" not in r.stdout
    assert r.stderr == ""


def test_a_realm_row_needs_a_box_under_the_boxes_folder(generator, tmp_path, boxes):
    (tmp_path / "root" / "agents" / "half").mkdir()          # no triad
    atom = _fake_atom(tmp_path, _tsv(
        "a\tfm.internal\ta@fm.internal\tagents/half/",
        "b\tfm.internal\tb@fm.internal\tagents/../agents/atomkit/",
        "c\tfm.internal\tc@fm.internal\t/etc/",
        "d\tfm.internal\td@fm.internal\tagents/nosuch/"))
    r = _run(generator, tmp_path, atom, "--print")
    assert r.returncode == 0, r.stderr
    assert "@fm.internal" not in r.stdout


@both_paths
def test_a_realm_address_must_be_a_plain_address(generator, tmp_path, boxes, path):
    """A key with a space would end at the space in postfix's map."""
    atom = _fake_atom(tmp_path, _tsv(
        "atomkit\tfm.internal\tatom kit@fm.internal\tagents/atomkit/",
        "sessionkit\tfm.internal\tSessionKit@FM.internal\tagents/sessionkit-store/"))
    r = _run(generator, tmp_path, atom, "--print", path=path)
    assert r.returncode == 0, r.stderr
    assert _realm(r.stdout) == ["sessionkit@fm.internal\tagents/sessionkit-store/"]
    assert "atom kit@fm.internal: not a plain address" in r.stderr


def test_no_pin_no_atom_call(generator, tmp_path):
    _box(tmp_path / "root" / "agents" / "plain")
    atom, calls = _counting(tmp_path, ATOMKIT)
    r = _run(generator, tmp_path, atom, "--print")
    assert r.returncode == 0, r.stderr
    assert _calls(calls) == 0
    assert r.stdout == (f"plain@{HOST}\tagents/plain/\n"
                        f"plain@{FQDN}\tagents/plain/\n")


def test_the_call_says_format_not_f(generator, tmp_path, boxes):
    """atom's -f is --file only (flag 2 of the 30 Nov 2026 rulings): the call
    spells --format. An atom that refuses -f, as atom store list will, still
    gives its rows; with -f back in the call this fails on the realm rows."""
    calls = tmp_path / "atom-calls"
    atom = _fake_atom(tmp_path, f'echo "$*" >> "{calls}"\n'
                      'for a in "$@"; do [ "$a" = -f ] && '
                      '{ echo "No such option: -f" >&2; exit 2; }; done\n'
                      + _tsv(ATOMKIT))
    r = _run(generator, tmp_path, atom, "--print")
    assert r.returncode == 0, r.stderr
    assert calls.read_text().split() == ["store", "list", "--dir", str(boxes), "--format", "tsv"]
    assert _realm(r.stdout) == ["atomkit@fm.internal\tagents/atomkit/"]


# ── one writer: the writing run, and no print mode ───────────────────────────

MODES = [
    ("--print",),
    ("--print", "--no-fqdn"),
    ("--plus-rows", "sessionmail+sm-1.foreman", "s1"),
    ("--subscription-box", "atomnote"),
    ("--state-leaf", "seats"),
    ("--tools-leaf", "seats"),
    ("--capabilities",),
]


@pytest.mark.parametrize("mode", MODES, ids=lambda m: m[0] + ("-no-fqdn" if "--no-fqdn" in m else ""))
def test_no_print_mode_writes_beside_the_map(generator, tmp_path, boxes, mode):
    """With no kept rows yet, and again with them: every mode that is not the
    writing run leaves the map's folder, and all of tmp_path, as it found it."""
    atom, calls = _counting(tmp_path, ATOMKIT, SESSIONKIT)
    before = _tree(tmp_path)
    _run(generator, tmp_path, atom, *mode, valias=True)
    assert _tree(tmp_path) == before
    assert list((tmp_path / "map").iterdir()) == []
    # Only the map's own print may ask atom, and only while no rows are kept.
    assert _calls(calls) == (1 if mode[0] == "--print" else 0)

    wrote = _run(generator, tmp_path, atom, "--no-postmap")
    assert wrote.returncode == 0, wrote.stderr
    asked = _calls(calls)
    before = _tree(tmp_path)
    _run(generator, tmp_path, atom, *mode, valias=True)
    assert _tree(tmp_path) == before
    assert _calls(calls) == asked            # the kept rows serve: no call


def _fleet_env(tmp_path: Path, atom: Path) -> dict[str, str]:
    """The environment `_valias` built, for a second run over the same fleet."""
    return {"PATH": f"{tmp_path / 'bin'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(tmp_path / "home"), "TMPDIR": str(tmp_path),
            "MAGICDNS_SUFFIX": SUFFIX, "LC_ALL": "C",
            "FAKE_PS_TABLE": str(tmp_path / "ps.txt"),
            "FAKE_PS_TABLE_LOCAL": str(tmp_path / "ps-local.txt"),
            "FAKE_SESSION_CALLS": str(tmp_path / "session-calls"),
            "SESSION_SIDECAR_DIR": str(tmp_path / "claude-sessions"),
            "SESSIONMAIL_HOME": str(tmp_path / "sessionmail"),
            "SESSIONMAIL_ATOM": str(atom)}


@needs_jq
def test_the_alias_run_asks_atom_for_nothing_and_a_writing_run_once(generator, tmp_path):
    """A subscription is present, so the alias run resolves boxes through
    `generate`, and the subscribed box holds a pin. The alias print asks
    nothing and writes nothing; the writing run, map and alias map both,
    asks once; an alias-only write asks nothing."""
    out = tmp_path / "map" / "vmailbox"
    out.parent.mkdir()
    pinned = tmp_path / "root" / "agents" / "atomnote"
    pinned.mkdir(parents=True)
    (pinned / ".store-pin").write_text("name: atomnote\n")
    atom, calls = _counting(
        tmp_path, "atomnote\tfm.internal\tatomnote@fm.internal\tagents/atomnote/")
    done = _valias(generator, tmp_path,
                   [{"session_id": "s1", "agent": "ivan"}], {}, ["s1", "atomnote"],
                   "--out", str(out),
                   subs={"seats/ivan/subscriptions/atomnote": SEAT_NOTE},
                   env_over={"SESSIONMAIL_ATOM": str(atom)})
    assert done.returncode == 0, done.stderr
    assert f"atomnote@{HOST}\t" in done.stdout          # the subscription resolved
    assert "@fm.internal" not in done.stdout
    assert _calls(calls) == 0
    assert list(out.parent.iterdir()) == []

    argv = [str(generator), "--no-postmap", "--host", HOST,
            "--root", str(tmp_path / "root"), "--out", str(out)]
    wrote = subprocess.run(argv, capture_output=True, text=True,
                           env=_fleet_env(tmp_path, atom), check=False)
    assert wrote.returncode == 0, wrote.stderr
    assert "1 subscription(s)" in wrote.stdout
    assert _calls(calls) == 1
    assert _realm(out.read_text()) == ["atomnote@fm.internal\tagents/atomnote/"]
    assert (out.parent / "valias").read_text() == done.stdout
    assert (out.parent / "vmailbox.realm").is_file()

    again = subprocess.run([*argv, "--valias-only"], capture_output=True, text=True,
                           env=_fleet_env(tmp_path, atom), check=False)
    assert again.returncode == 0, again.stderr
    assert _calls(calls) == 1


# ── the last good rows ───────────────────────────────────────────────────────

@both_paths
def test_atom_fails_after_a_good_run_the_kept_rows_serve(generator, tmp_path, kept, path):
    out = tmp_path / "map" / "vmailbox"
    assert kept.read_text().splitlines()[0] == f"root\t{(tmp_path / 'root' / 'agents').resolve()}"
    was = kept.read_bytes()
    # A pin changes its Name: that kept row no longer counts.
    (tmp_path / "root" / "agents" / "sessionkit-store" / ".store-pin").write_text("name: renamed\n")
    bad = _fake_atom(tmp_path, "echo first >&2\necho 'exec: uv: not found' >&2\nexit 3\n")
    r = _run(generator, tmp_path, bad, "--no-postmap", path=path)
    assert r.returncode == 0, r.stderr
    assert _realm(out.read_text()) == ["atomkit@fm.internal\tagents/atomkit/"]
    # Why, in atom's own last word, and which rows were kept.
    assert "rc 3: exec: uv: not found" in r.stderr
    assert "kept 1 from" in r.stderr and r.stderr.rstrip().endswith(": atomkit")
    assert kept.read_bytes() == was                  # a failed call keeps nothing new
    assert [p.name for p in out.parent.iterdir() if p.name.startswith("vmailbox.realm.")] == []


def test_a_failed_run_never_writes_the_kept_file(generator, tmp_path, boxes):
    bad = _fake_atom(tmp_path, "echo garbage\n")      # rc 0, no header
    r = _run(generator, tmp_path, bad, "--no-postmap")
    assert r.returncode == 0, r.stderr
    names = sorted(p.name for p in (tmp_path / "map").iterdir())
    assert "vmailbox" in names
    assert [n for n in names if n.startswith("vmailbox.realm")] == []    # no kept file, no temp of one
    assert "its answer has no tsv header" in r.stderr and "none are kept" in r.stderr


def test_a_host_that_never_had_atom_is_told_nothing_of_it(generator, tmp_path, boxes):
    """Most who install the kit: no atom named, none on PATH, and no rows kept from one."""
    r = _run(generator, tmp_path, "", "--no-postmap", path=PLAIN)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "map" / "vmailbox").exists()
    assert "atom" not in r.stderr and "realm" not in r.stderr


def test_no_atom_on_the_host_is_said_once_a_run(generator, tmp_path, kept):
    r = _run(generator, tmp_path, None, "--no-postmap")
    assert r.returncode == 0, r.stderr
    assert r.stderr.count("atom gave no realm rows") == 1
    assert "No such file or directory" in r.stderr and "kept 2 from" in r.stderr


@both_paths
def test_a_print_reads_the_kept_rows_and_asks_nothing(generator, tmp_path, kept, path):
    atom, calls = _counting(tmp_path, "other\tfm.internal\tother@fm.internal\tagents/plain/")
    r = _run(generator, tmp_path, atom, "--print", path=path)
    assert r.returncode == 0, r.stderr
    assert _calls(calls) == 0
    assert _realm(r.stdout) == ["atomkit@fm.internal\tagents/atomkit/",
                                "sessionkit@fm.internal\tagents/sessionkit-store/"]
    assert r.stdout == (tmp_path / "map" / "vmailbox").read_text()
    assert r.stderr == ""


def test_kept_rows_serve_their_own_tree_alone(generator, tmp_path, kept):
    """The kept file names the boxes folder it was read for. Beside a map
    another tree is printed against, its rows are not that tree's: atom is
    asked. (A print with no --out reads beside the LIVE map.)"""
    lines = kept.read_text().splitlines()
    kept.write_text("\n".join(["root\t/some/other/mail/agents", *lines[1:]]) + "\n")
    atom, calls = _counting(tmp_path, ATOMKIT)
    r = _run(generator, tmp_path, atom, "--print")
    assert r.returncode == 0, r.stderr
    assert _calls(calls) == 1
    assert _realm(r.stdout) == ["atomkit@fm.internal\tagents/atomkit/"]


# ── the cut ──────────────────────────────────────────────────────────────────

@both_paths
@pytest.mark.parametrize("body", ["sleep 60\n", "sleep 60 &\nwait\n"], ids=["atom-hangs", "its-child-hangs"])
def test_a_hung_atom_is_cut_and_the_kept_rows_serve(generator, tmp_path, kept, path, body):
    out = tmp_path / "map" / "vmailbox"
    hung = _fake_atom(tmp_path, body)
    t = time.monotonic()
    r = _run(generator, tmp_path, hung, "--no-postmap", path=path, limit=1)
    took = time.monotonic() - t
    assert r.returncode == 0, r.stderr
    assert took < 20, f"the run took {took:.1f} s against a 1 s limit"
    assert "cut at 1 s" in r.stderr and "kept 2 from" in r.stderr
    assert _realm(out.read_text()) == ["atomkit@fm.internal\tagents/atomkit/",
                                       "sessionkit@fm.internal\tagents/sessionkit-store/"]


def test_a_hung_atom_does_not_hold_a_print(generator, tmp_path, boxes):
    hung = _fake_atom(tmp_path, "sleep 60\n")
    before = _tree(tmp_path)
    t = time.monotonic()
    r = _run(generator, tmp_path, hung, "--print", limit=1)
    took = time.monotonic() - t
    assert r.returncode == 0, r.stderr
    assert took < 20, f"the print took {took:.1f} s against a 1 s limit"
    assert "cut at 1 s" in r.stderr and "none are kept" in r.stderr
    assert "@fm.internal" not in r.stdout
    assert f"atomkit@{HOST}\tagents/atomkit/" in _rows(r.stdout)     # the map itself is whole
    assert _tree(tmp_path) == before


# ── the Name from store.eml, the pin as the fallback (S8a) ───────────────────

def _eml(folder: Path, text: str | None = None, *, name: str | None = None,
         eol: str = "\n", key: str = "Name") -> None:
    """A store.eml in FOLDER: headers, an empty line, a body."""
    if text is None:
        head = ["Message-ID: <s@x>", "Type: store", f"{key}: {name}" if name is not None else "Title: no name",
                "Subject: a store"]
        text = eol.join([*head, "", "A body.", ""])
    (folder / "store.eml").write_bytes(text.encode())


def _print(generator, tmp_path, path=None):
    r = _run(generator, tmp_path, _fake_atom(tmp_path, _tsv()), "--print", path=path)
    assert r.returncode == 0, r.stderr
    return _rows(r.stdout)


def _named(rows: set[str], name: str) -> list[str]:
    return sorted(x for x in rows if x.startswith(f"{name}@"))


def _pair(name: str, folder: str) -> list[str]:
    return sorted([f"{name}@{HOST}\tagents/{folder}/", f"{name}@{FQDN}\tagents/{folder}/"])


@both_paths
def test_a_store_eml_names_its_folder_with_no_pin(generator, tmp_path, boxes, path):
    _box(boxes / "folder")
    _eml(boxes / "folder", name="alpha")
    rows = _print(generator, tmp_path, path)
    assert _named(rows, "alpha") == _pair("alpha", "folder")


@both_paths
def test_the_store_eml_name_wins_over_the_pin(generator, tmp_path, boxes, path):
    _box(boxes / "folder", pin="beta")
    _eml(boxes / "folder", name="alpha")
    rows = _print(generator, tmp_path, path)
    assert _named(rows, "alpha") == _pair("alpha", "folder")
    assert _named(rows, "beta") == []


@both_paths
def test_a_pin_alone_still_names_its_folder(generator, tmp_path, boxes, path):
    _box(boxes / "folder", pin="beta")
    rows = _print(generator, tmp_path, path)
    assert _named(rows, "beta") == _pair("beta", "folder")


@both_paths
@pytest.mark.parametrize("eol,key", [("\r\n", "Name"), ("\n", "name"), ("\n", "NAME")],
                         ids=["crlf", "lower-case", "upper-case"])
def test_a_crlf_or_lower_case_header_is_read(generator, tmp_path, boxes, path, eol, key):
    _box(boxes / "folder")
    _eml(boxes / "folder", name="  alpha  ", eol=eol, key=key)
    rows = _print(generator, tmp_path, path)
    assert _named(rows, "alpha") == _pair("alpha", "folder")      # trimmed, no CR in the key


@both_paths
def test_a_store_eml_with_no_name_falls_back_to_the_pin(generator, tmp_path, boxes, path):
    _box(boxes / "folder", pin="beta")
    _eml(boxes / "folder")                                         # headers, but no Name
    rows = _print(generator, tmp_path, path)
    assert _named(rows, "beta") == _pair("beta", "folder")


@both_paths
def test_a_name_line_in_the_body_is_not_read(generator, tmp_path, boxes, path):
    _box(boxes / "folder", pin="beta")
    _eml(boxes / "folder", "Type: store\nTitle: x\n\nName: gamma\n")
    rows = _print(generator, tmp_path, path)
    assert _named(rows, "gamma") == []
    assert _named(rows, "beta") == _pair("beta", "folder")
    # CRLF: the empty line is "\r\n", and ends the headers all the same.
    _eml(boxes / "folder", "Type: store\r\n\r\nName: gamma\r\n")
    assert _named(_print(generator, tmp_path, path), "gamma") == []


def test_a_store_eml_in_a_nested_and_an_inside_box_names_them(generator, tmp_path, boxes):
    store = boxes / "somestore"
    store.mkdir()
    (store / ".tm-store").write_text("")
    _box(store / "proj")
    _eml(store / "proj", name="nested-one")
    _box(boxes / "plain" / "child")
    (boxes / "plain" / "child" / ".box").write_text("")
    _eml(boxes / "plain" / "child", name="inner-one")
    rows = _print(generator, tmp_path)
    assert f"nested-one@{HOST}\tagents/somestore/proj/" in rows
    assert f"inner-one@{HOST}\tagents/plain/child/" in rows


def test_a_kept_row_counts_while_a_store_eml_holds_its_name(generator, tmp_path, kept):
    """The kept-row check (realm_ok) reads store.eml as it reads a pin."""
    out = tmp_path / "map" / "vmailbox"
    agents = tmp_path / "root" / "agents"
    # atomkit's folder moves from a pin to a store.eml of the same Name: still counts.
    (agents / "atomkit" / ".store-pin").unlink()
    _eml(agents / "atomkit", name="atomkit")
    # sessionkit's store.eml names it differently over an unchanged pin: no longer counts.
    _eml(agents / "sessionkit-store", name="renamed")
    bad = _fake_atom(tmp_path, "echo 'exec: uv: not found' >&2\nexit 3\n")
    r = _run(generator, tmp_path, bad, "--no-postmap")
    assert r.returncode == 0, r.stderr
    assert _realm(out.read_text()) == ["atomkit@fm.internal\tagents/atomkit/"]
    assert "kept 1 from" in r.stderr and r.stderr.rstrip().endswith(": atomkit")


def test_a_tree_with_pins_only_prints_the_map_it_did_at_base(generator, tmp_path, boxes):
    """Measured at ba219517 on this tree, before the store.eml change."""
    r = _run(generator, tmp_path, _fake_atom(tmp_path, _tsv()), "--print")
    assert r.returncode == 0, r.stderr
    assert r.stdout == (
        f"atomkit@{HOST}\tagents/atomkit/\n"
        f"atomkit@{FQDN}\tagents/atomkit/\n"
        f"plain@{HOST}\tagents/plain/\n"
        f"plain@{FQDN}\tagents/plain/\n"
        f"sessionkit-store@{HOST}\tagents/sessionkit-store/\n"
        f"sessionkit-store@{FQDN}\tagents/sessionkit-store/\n"
        f"sessionkit@{HOST}\tagents/sessionkit-store/\n"
        f"sessionkit@{FQDN}\tagents/sessionkit-store/\n")
