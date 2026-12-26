"""A box inside a box: `message setup --box NAME --inside BOX`.

The maintainer-seat design (v5, piece 2): a seat's own store is a maildir in
its project's folder, so it travels with the project and one `find` under
the project reaches it. Three readers have to agree on what such a folder
is, and each is pinned here over one hermetic tree:

- **the map** (`postfix/vmailbox-gen`, `inside_rows`): a folder directly
  inside a seat's or a project's box that holds `.box` and the whole triad
  gets `NAME@host` and `NAME@fqdn`, one level only; a subscription to its
  bare name resolves, also three names below the boxes folder, where the
  generator's `find` does not read;
- **the box list** (`_boxes.walk`): the same folders, kind `inside`, named
  `<parent>/<name>` and addressed by the bare name;
- **setup** (`_setup.inside_step`): makes the maildir and the mark, is DONE
  only with both, and refuses a plan that would put two rows on one key.

Fixtures are `alpha` and `beta` on `testhost` (convention 9).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import ACCOUNT_DEFAULT
from sessionmail import _boxes, _setup, _subscription
from test_message_setup import (  # noqa: F401  (the rig is fixtures)
    env,
    hooks,
    mailroot,
    setup,
    snapshot,
    state,
)
from test_postfix_vmailbox_gen import (  # noqa: F401  (the rig is a fixture)
    FQDN,
    HOST,
    _maildir,
    _rows,
    _run,
    _valias,
    generator,
    needs_jq,
)

SESSION_BOX = "0000aaaa-1111-2222-3333-444455556666"


def _inside(parent: Path, name: str, *, mark: bool = True) -> Path:
    box = parent / name
    _maildir(box)
    if mark:
        (box / ".box").write_text(f"name: {name}\n")
    return box


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """`root/agents`: a seat's box and a project's, each with a box inside,
    and every folder that must NOT become one."""
    agents = tmp_path / "root" / "agents"
    _maildir(agents / "alpha")
    _inside(agents / "alpha", "alpha-notes")
    _inside(agents / "alpha", "unmarked", mark=False)       # a maildir, no mark
    (agents / "alpha" / "half").mkdir()                     # the mark, no maildir
    (agents / "alpha" / "half" / ".box").write_text("")
    (agents / "alpha" / "half" / "new").mkdir()
    no_tmp = _inside(agents / "alpha", "no-tmp")            # new/ and cur/, no tmp/
    (no_tmp / "tmp").rmdir()
    _inside(agents / "alpha", ".hidden")                    # hidden
    _inside(agents / "alpha", "new")                        # the maildir's own leaf
    _inside(agents / "alpha" / "alpha-notes", "deeper")     # two levels down
    store = agents / "tmstore"
    store.mkdir()
    (store / ".tm-store").write_text("")
    _maildir(store / "beta")
    _inside(store / "beta", "beta-notes")
    _maildir(agents / SESSION_BOX)
    _inside(agents / SESSION_BOX, "in-a-session")           # never looked for
    return tmp_path / "root"


def _map(generator: Path, tmp_path: Path, root: Path, *args: str) -> str:
    done = _run(generator, tmp_path, "--print", "--no-postmap", "--host", HOST,
                "--root", str(root), *args)
    assert done.returncode == 0, done.stderr
    return done.stdout


# ── the map ──────────────────────────────────────────────────────────────────

def test_the_map_routes_a_box_inside_a_box_by_its_own_name(generator, tmp_path, tree):
    rows = _rows(_map(generator, tmp_path, tree))
    assert rows[f"alpha-notes@{HOST}"] == "agents/alpha/alpha-notes/"
    assert rows[f"alpha-notes@{FQDN}"] == "agents/alpha/alpha-notes/"
    assert rows[f"beta-notes@{HOST}"] == "agents/tmstore/beta/beta-notes/"
    assert rows[f"beta-notes@{FQDN}"] == "agents/tmstore/beta/beta-notes/"
    # the parents keep their rows
    assert rows[f"alpha@{HOST}"] == "agents/alpha/"
    assert rows[f"beta@{HOST}"] == "agents/tmstore/beta/"


@pytest.mark.parametrize("name", ["unmarked", "half", "no-tmp", ".hidden", "hidden", "new",
                                  "deeper", "in-a-session"])
def test_the_map_takes_no_other_folder_inside_a_box(generator, tmp_path, tree, name):
    """No mark, no whole triad (the mark alone, or no tmp/), a hidden name,
    the maildir's own leaf, a second level, a session's box: none is a box
    inside a box."""
    assert f"\n{name}@" not in "\n" + _map(generator, tmp_path, tree)


def test_the_whole_map_over_the_tree_is_pinned(generator, tmp_path, tree):
    assert _map(generator, tmp_path, tree, "--no-fqdn") == (
        f"{SESSION_BOX}@{HOST}\tagents/{SESSION_BOX}/\n"
        f"alpha-notes@{HOST}\tagents/alpha/alpha-notes/\n"
        f"alpha@{HOST}\tagents/alpha/\n"
        f"beta-notes@{HOST}\tagents/tmstore/beta/beta-notes/\n"
        f"beta@{HOST}\tagents/tmstore/beta/\n"
    )


def test_a_tree_with_no_mark_maps_as_it_always_did(generator, tmp_path, tree):
    """The mark is the whole switch: take every `.box` away and the map is
    the flat and nested rows alone."""
    for mark in tree.rglob(".box"):
        mark.unlink()
    assert _map(generator, tmp_path, tree, "--no-fqdn") == (
        f"{SESSION_BOX}@{HOST}\tagents/{SESSION_BOX}/\n"
        f"alpha@{HOST}\tagents/alpha/\n"
        f"beta@{HOST}\tagents/tmstore/beta/\n"
    )


@needs_jq
def test_a_subscription_to_a_box_inside_a_box_resolves_at_either_depth(
    generator, tmp_path, tree
):
    """`sub_resolve` keeps a row only when its maildir is known. Under a
    seat's box the find reads it (three levels); under a project's it is one
    deeper, and the row itself is the proof: the walk tested its triad."""
    done = _valias(
        generator, tmp_path,
        [{"session_id": "s1", "agent": "eve"}], {}, ["s1"],
        subs={"sessions/s1/subscriptions/alpha-notes": "",
              "sessions/s1/subscriptions/beta-notes": "",
              "sessions/s1/subscriptions/unmarked": ""})
    assert done.returncode == 0, done.stderr
    rows = _rows(done.stdout)
    assert rows[f"alpha-notes@{HOST}"] == f"alpha-notes@{HOST}, s1@{HOST}"
    assert rows[f"beta-notes@{HOST}"] == f"beta-notes@{HOST}, s1@{HOST}"
    assert not any(k.startswith("unmarked") for k in rows)
    assert "skipped 1 subscription file(s)" in done.stderr


# ── the box list ─────────────────────────────────────────────────────────────

def test_walk_lists_a_box_inside_a_box_after_its_parent(tree):
    found = [(b.kind, b.name, b.address) for b in _boxes.walk(tree / "agents")]
    assert found == [
        ("session", SESSION_BOX, SESSION_BOX),
        ("seat", "alpha", "alpha"),
        ("inside", "alpha/alpha-notes", "alpha-notes"),
        ("project", "tmstore/beta", "beta"),
        ("inside", "tmstore/beta/beta-notes", "beta-notes"),
    ]
    assert "inside" in _boxes.KINDS


def test_walk_and_the_map_name_the_same_boxes_inside(generator, tmp_path, tree):
    """One rule, two walkers: every `inside` box is a map row, and every map
    row that is not a flat or nested one is an `inside` box."""
    rows = _rows(_map(generator, tmp_path, tree, "--no-fqdn"))
    listed = {f"{b.address}@{HOST}": f"agents/{b.name}/"
              for b in _boxes.walk(tree / "agents") if b.kind == "inside"}
    parents = {f"{SESSION_BOX}@{HOST}", f"alpha@{HOST}", f"beta@{HOST}"}
    assert listed == {k: v for k, v in rows.items() if k not in parents}
    assert len(listed) == 2


def test_a_subscription_routes_to_a_box_inside_by_its_bare_name_alone(tree):
    """`sub_address` takes `a/b` only as a project of a marked store, so the
    listing routes `alpha-notes` and never `alpha/alpha-notes`."""
    boxes = _boxes.walk(tree / "agents")
    entries = tuple(_subscription.Entry("seat", "ivan", box, tree / box)
                    for box in ("alpha-notes", "beta-notes", "alpha/alpha-notes", "tmstore/beta"))
    routed = {r.entry.box: r.box.name for r in
              _boxes.routed(boxes, _subscription.Scan(entries, ()))}
    assert routed == {"alpha-notes": "alpha/alpha-notes",
                      "beta-notes": "tmstore/beta/beta-notes",
                      "tmstore/beta": "tmstore/beta"}


def test_the_row_names_its_kind(tree):
    box = next(b for b in _boxes.walk(tree / "agents") if b.name == "alpha/alpha-notes")
    assert _boxes.row(box) == "inside  alpha/alpha-notes"


# ── setup ────────────────────────────────────────────────────────────────────

@pytest.fixture
def host(env, mailroot):
    """A set-up host with the box `alpha` and a project `tmstore/beta`."""
    rc, out, err = setup(env, "--box", "alpha")
    assert rc == _setup.EX_OK, out + err
    boxes = mailroot / "stores"
    (boxes / "tmstore").mkdir()
    (boxes / "tmstore" / ".tm-store").write_text("")
    _maildir(boxes / "tmstore" / "beta")
    return boxes


def test_dry_run_prints_the_plan_and_writes_nothing(env, host, tmp_path):
    before = snapshot(host)
    rc, out, err = setup(env, "--box", "alpha-notes", "--inside", "alpha", "--dry-run")
    assert rc == _setup.EX_REMAINS, out + err
    assert state(out, "box:alpha-notes") == "TODO", out
    box = host / "alpha" / "alpha-notes"
    assert f"make {box}/{{cur,new,tmp}} (0700) and {box}/.box" in out
    assert "dry run: nothing applied" in out
    assert snapshot(host) == before and not box.exists()


def test_a_run_makes_the_maildir_and_the_mark_inside_the_parent(env, host):
    rc, out, err = setup(env, "--box", "alpha-notes", "--inside", "alpha")
    assert rc == _setup.EX_OK, out + err
    box = host / "alpha" / "alpha-notes"
    for sub in ("cur", "new", "tmp"):
        assert (box / sub).is_dir()
    assert box.stat().st_mode & 0o777 == 0o700
    assert (box / ".box").read_text() == "name: alpha-notes\ninside: alpha\n"
    assert (box / ".box").stat().st_mode & 0o777 == 0o600
    assert not (host / "alpha-notes").exists(), "never a flat box too"
    assert f"made {box}, a box inside alpha" in out
    kinds = {b.name: b.kind for b in _boxes.walk(host)}
    assert kinds["alpha/alpha-notes"] == "inside"


def test_a_box_inside_a_project_names_its_store_in_the_mark(env, host):
    rc, out, err = setup(env, "--box", "beta-notes", "--inside", "tmstore/beta")
    assert rc == _setup.EX_OK, out + err
    box = host / "tmstore" / "beta" / "beta-notes"
    assert (box / "new").is_dir()
    assert (box / ".box").read_text() == "name: beta-notes\ninside: tmstore/beta\n"


def test_the_map_routes_what_setup_made(env, host, generator, tmp_path, mailroot):
    """The exit's second clause, on a scratch tree: after the real setup the
    generator prints the route."""
    assert setup(env, "--box", "alpha-notes", "--inside", "alpha")[0] == _setup.EX_OK
    rows = _rows(_map(generator, tmp_path, mailroot, "--no-fqdn"))
    assert rows[f"alpha-notes@{HOST}"] == "stores/alpha/alpha-notes/"


def test_a_second_run_is_all_done_and_writes_nothing(env, host):
    assert setup(env, "--box", "alpha-notes", "--inside", "alpha")[0] == _setup.EX_OK
    before = snapshot(host)
    rc, out, err = setup(env, "--box", "alpha-notes", "--inside", "alpha")
    assert rc == _setup.EX_OK, out + err
    assert state(out, "box:alpha-notes") == "DONE", out
    assert "applying:" not in out
    assert snapshot(host) == before


@pytest.mark.parametrize("missing", ["mark", "maildir"])
def test_a_half_made_box_is_todo_and_a_run_finishes_it(env, host, missing):
    """DONE only with `new/` and the mark BOTH there."""
    box = host / "alpha" / "alpha-notes"
    if missing == "mark":
        _maildir(box)
    else:
        box.mkdir()
        (box / ".box").write_text("name: alpha-notes\ninside: alpha\n")
    rc, out, _ = setup(env, "--box", "alpha-notes", "--inside", "alpha", "--dry-run")
    assert state(out, "box:alpha-notes") == "TODO", out
    rc, out, err = setup(env, "--box", "alpha-notes", "--inside", "alpha")
    assert rc == _setup.EX_OK, out + err
    assert (box / "new").is_dir()
    assert (box / ".box").read_text() == "name: alpha-notes\ninside: alpha\n"


def test_the_operators_box_is_still_made_flat(env, host):
    rc, out, _ = setup(env, "--box", "alpha-notes", "--inside", "alpha")
    assert state(out, f"box:{ACCOUNT_DEFAULT}") == "DONE", out
    assert not (host / "alpha" / ACCOUNT_DEFAULT).exists()


def _refused(env, host, *argv) -> str:
    before = snapshot(host)
    rc, out, err = setup(env, *argv)
    assert rc == _setup.EX_USAGE, (argv, out, err)
    assert out == "" and "REFUSED" in err and "Nothing was applied" in err
    assert snapshot(host) == before, argv
    return err


def test_inside_with_no_box_is_refused(env, host):
    assert "no --box" in _refused(env, host, "--inside", "alpha")


def test_a_parent_that_is_no_box_is_refused(env, host):
    err = _refused(env, host, "--box", "x-notes", "--inside", "nosuchbox-zzq")
    assert "--inside 'nosuchbox-zzq'" in err and "no such box" in err


def test_a_parent_outside_the_boxes_folder_is_refused(env, host, tmp_path):
    stray = tmp_path / "elsewhere"
    _maildir(stray)
    err = _refused(env, host, "--box", "x-notes", "--inside", str(stray))
    assert "not under the boxes folder" in err


def test_a_session_box_is_no_parent(env, host):
    _maildir(host / SESSION_BOX)
    err = _refused(env, host, "--box", "x-notes", "--inside", SESSION_BOX)
    assert "a session's box" in err


def test_a_store_folder_is_no_parent(env, host):
    _maildir(host / "tmstore")
    err = _refused(env, host, "--box", "x-notes", "--inside", "tmstore")
    assert "a store folder" in err and ".tm-store" in err


def test_a_box_inside_a_box_is_no_parent(env, host):
    assert setup(env, "--box", "alpha-notes", "--inside", "alpha")[0] == _setup.EX_OK
    err = _refused(env, host, "--box", "deeper", "--inside", "alpha/alpha-notes")
    assert "itself a box inside a box" in err and "one level only" in err


def test_an_unmarked_maildir_in_a_box_is_no_parent(env, host):
    _maildir(host / "alpha" / "stray")
    err = _refused(env, host, "--box", "deeper", "--inside", "alpha/stray")
    assert "not a seat's box" in err


@pytest.mark.parametrize("leaf", ["new", "cur", "tmp"])
def test_a_maildirs_own_folder_is_no_name(env, host, leaf):
    assert "a maildir's own folder" in _refused(env, host, "--box", leaf, "--inside", "alpha")


def test_a_name_a_flat_folder_holds_is_refused(env, host):
    """A flat folder of that name has a row whether it is a maildir or not
    (the generator maps every folder), and `x-` sorts before `x/`."""
    (host / "alpha-notes").mkdir()
    err = _refused(env, host, "--box", "alpha-notes", "--inside", "alpha")
    assert "two rows on one key" in err and str(host / "alpha-notes") in err


def test_a_name_a_project_holds_is_refused(env, host):
    err = _refused(env, host, "--box", "beta", "--inside", "alpha")
    assert "two rows on one key" in err and str(host / "tmstore" / "beta") in err


def test_a_name_another_box_inside_holds_is_refused(env, host):
    assert setup(env, "--box", "notes", "--inside", "alpha")[0] == _setup.EX_OK
    err = _refused(env, host, "--box", "notes", "--inside", "tmstore/beta")
    assert "two rows on one key" in err and str(host / "alpha" / "notes") in err


def test_the_operators_name_is_refused_inside(env, host):
    err = _refused(env, host, "--box", ACCOUNT_DEFAULT, "--inside", "alpha")
    assert "the operator's box" in err


def test_the_refusal_check_can_fail(env, host):
    """`_refused` is not a helper that passes whatever it is handed: a plan
    that is NOT refused fails it."""
    with pytest.raises(AssertionError):
        _refused(env, host, "--box", "alpha-notes", "--inside", "alpha", "--dry-run")


def test_the_page_names_the_flag():
    from click.testing import CliRunner
    from sessionmail.message import cli
    page = CliRunner().invoke(cli, ["setup", "--help"], prog_name="message").stdout
    assert "--inside BOX" in page and "a box inside a box" in page
