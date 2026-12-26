"""_flatten walks notmuch's show forest with no recursion, at any depth."""

from __future__ import annotations

import json
import sys

from fakes import write_fake
from sessionmail import _notmuch
from sessionmail._notmuch import _flatten


def ids(nodes):
    return [n["id"] for n in nodes]


def chain(n):
    """notmuch's own form: [[msg, [[msg, [ ... ]]]]], built iteratively."""
    node = []
    for i in reversed(range(n)):
        node = [[{"id": f"m{i}"}, node]]
    return node


def test_a_chain_5000_deep_flattens_in_chain_order():
    assert ids(_flatten(chain(5000))) == [f"m{i}" for i in range(5000)]


def test_a_branching_forest_is_depth_first_in_sibling_order():
    a = [{"id": "a"}, [[{"id": "b"}, [[{"id": "d"}, []]]], [{"id": "c"}, []]]]
    assert ids(_flatten([a])) == ["a", "b", "d", "c"]


def test_two_threads_keep_thread_order():
    t1 = [{"id": "a"}, [[{"id": "b"}, []]]]
    t2 = [{"id": "c"}, []]
    assert ids(_flatten([[t1], [t2]])) == ["a", "b", "c"]


def test_none_and_idless_dicts_are_skipped_and_replies_beside_them_walked():
    assert ids(_flatten([[[None, [[{"id": "x"}, []]]]]])) == ["x"]
    assert ids(_flatten([{"no": "id"}, "text", None, {"id": "y"}])) == ["y"]


def test_a_dict_carrying_replies_is_followed():
    assert ids(_flatten({"id": "a", "replies": [{"id": "b"}]})) == ["a", "b"]


FAKE = """#!{python}
import os, sys
sys.stdout.write(open(os.environ["FAKE_OUT"]).read())
"""


def test_search_on_a_thread_2000_deep_returns_its_rows(tmp_path, monkeypatch):
    home = tmp_path / "home"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    root = tmp_path / "mail"
    root.mkdir()
    profile = home / ".config" / "notmuch" / "sessionkit" / "config"
    profile.parent.mkdir(parents=True)
    profile.write_text(f"[database]\npath={root}\n")
    out = tmp_path / "out.json"
    out.write_text(json.dumps(chain(2000)))
    write_fake(bin_dir / "notmuch", FAKE.format(python=sys.executable))
    env = {"PATH": str(bin_dir), "HOME": str(home), "TMPDIR": str(tmp_path),
           "FAKE_OUT": str(out)}
    rows = _notmuch.search("id:m0", env)
    assert len(rows) == 2000
