"""`pager rule add|remove --seat --for WHO RULE`: another seat's rules.

The maintainer-seat design (v5, piece 2): turning a store's maintainer on
writes five rules into the seat layer of `STORE+maintainer`, a seat that is
not running yet and never the caller's own. So the verb takes `--for WHO`,
"privileged, as `message subscription add --seat --for WHO` is: it writes
WHO's seat layer".

- A privileged seat writes `<seats>/<WHO>/rules`: the file WHO's own pager
  reads (`_seat.resolve` roots a seat at `<seats>/<its address>`).
- Anyone else is refused, exit 2, with who may and the request-by-mail
  route, and nothing is written (design D6: the verb is the only gate).
- `--for` goes with `--seat` alone, and WHO is a seat's address as its
  folder is named: a name the fold would rewrite is refused, never written
  under another seat's folder.

Hermetic: the rig of `test_pager_rule_and_why`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sessionmail import _seat, pager, rules
from test_pager_rule_and_why import (  # noqa: F401  (the rig is a fixture)
    EX_NOTHING,
    EX_OK,
    EX_REFUSED,
    SESSION,
    as_seat,
    pager_cmd,
    rig,
    seat_file,
    snapshot,
)

WHO = "alpha+maintainer"
RULE = "wake atom-type:ask askee:alpha"


def who_file(who: str = WHO) -> Path:
    return _seat.seats_root() / who / rules.RULES_FILE


def everything(rig) -> tuple:
    return snapshot(rig.home), snapshot(rules.locked_path().parent), snapshot(_seat.seats_root())


def test_a_privileged_seat_adds_a_rule_to_another_seats_layer(rig, monkeypatch):
    ivan = as_seat(monkeypatch, "ivan")
    result = pager_cmd("rule", "add", "--seat", "--for", WHO, RULE)
    assert result.exit_code == EX_OK, (result.stdout, result.stderr)
    assert who_file().read_text() == RULE + "\n"
    assert f"added to seat: {who_file()}:1  {RULE}" in result.stdout
    assert not (Path(ivan.root) / rules.RULES_FILE).exists(), "never the caller's own layer"
    assert not seat_file(rig).exists()


def test_the_file_written_is_the_one_that_seats_pager_reads(rig, monkeypatch):
    """What `--for` writes is what WHO's `load_layers` reads, and judges by."""
    as_seat(monkeypatch, "ivan")
    assert pager_cmd("rule", "add", "--seat", "--for", WHO, "ride from:beta@*").exit_code == EX_OK
    who = as_seat(monkeypatch, WHO)
    assert Path(who.root) / rules.RULES_FILE == who_file()
    layers = rules.load_layers(who, SESSION)
    facts = rules.Facts({"x-original-to": SESSION, "from": "beta@hq"})
    verdict = rules.judge(facts, layers, pager.listener_me(who, SESSION))
    assert (verdict.action, verdict.rule, verdict.layer) == ("ride", "ride from:beta@*", "seat")


def test_a_domain_on_who_is_cut_as_a_seats_address_is_folded(rig, monkeypatch):
    as_seat(monkeypatch, "ivan")
    result = pager_cmd("rule", "add", "--seat", "--for", f"{WHO.upper()}@testhost", RULE)
    assert result.exit_code == EX_OK, result.stderr
    assert who_file().read_text() == RULE + "\n"


def test_a_repeat_changes_nothing_and_remove_takes_it_out(rig, monkeypatch):
    as_seat(monkeypatch, "ivan")
    assert pager_cmd("rule", "add", "--seat", "--for", WHO, RULE).exit_code == EX_OK
    again = pager_cmd("rule", "add", "--seat", "--for", WHO, RULE)
    assert again.exit_code == EX_OK and "already holds" in again.stdout
    assert who_file().read_text() == RULE + "\n"
    removed = pager_cmd("rule", "remove", "--seat", "--for", WHO, RULE)
    assert removed.exit_code == EX_OK, removed.stderr
    assert who_file().read_text() == ""
    gone = pager_cmd("rule", "remove", "--seat", "--for", WHO, RULE)
    assert gone.exit_code == EX_NOTHING


@pytest.mark.parametrize("verb", ["add", "remove"])
@pytest.mark.parametrize("caller", ["alpha", "worker", "ivan+x", WHO])
def test_anyone_else_is_refused_and_nothing_is_written(rig, monkeypatch, verb, caller):
    """The exit's third clause. Not even the seat itself: a seat rule
    outlives the session, so it is a privileged seat's to write."""
    who_file().parent.mkdir(parents=True, exist_ok=True)
    who_file().write_text(RULE + "\n", encoding="utf-8")     # something for remove to find
    as_seat(monkeypatch, caller)
    before = everything(rig)
    result = pager_cmd("rule", verb, "--seat", "--for", WHO, RULE)
    assert result.exit_code == EX_REFUSED, (result.stdout, result.stderr)
    assert "--for is for" in result.stderr and f"(you are {caller})" in result.stderr
    assert "message send ivan" in result.stderr, "names the request-by-mail route"
    assert "nothing written" in result.stderr
    assert everything(rig) == before


@pytest.mark.parametrize("argv", [
    ["add", "--for", WHO, RULE],                       # no --seat
    ["add", "--locked", "--for", WHO, RULE],           # the locked file has no owner
    ["remove", "--for", WHO, RULE],
])
def test_for_goes_with_seat_alone(rig, monkeypatch, argv):
    as_seat(monkeypatch, "ivan")
    before = everything(rig)
    result = pager_cmd("rule", *argv)
    assert result.exit_code == EX_REFUSED, (argv, result.stdout, result.stderr)
    assert "--for names another SEAT's layer" in result.stderr
    assert everything(rig) == before


@pytest.mark.parametrize("who", ["alpha maintainer", "../ivan", ".hidden", "", "a/b", "al!pha",
                                 "@testhost"])
def test_a_name_that_is_no_seats_address_is_refused(rig, monkeypatch, who):
    """`fold_address` would rewrite each of these (`alpha maintainer` to
    `alpha-maintainer`, another seat's folder), or leave nothing."""
    as_seat(monkeypatch, "ivan")
    before = everything(rig)
    result = pager_cmd("rule", "add", "--seat", "--for", who, RULE)
    assert result.exit_code == EX_REFUSED, (who, result.stdout, result.stderr)
    assert "is not a seat's address" in result.stderr and "nothing written" in result.stderr
    assert everything(rig) == before


def test_a_bad_rule_is_still_refused_for_another_seat(rig, monkeypatch):
    as_seat(monkeypatch, "ivan")
    result = pager_cmd("rule", "add", "--seat", "--for", WHO, "frobnicate from:*")
    assert result.exit_code == EX_REFUSED
    assert "frobnicate from:*; nothing written" in result.stderr, result.stderr
    assert not who_file().exists()


@pytest.mark.parametrize("verb", ["add", "remove"])
def test_the_page_names_the_flag(verb):
    page = pager_cmd("rule", verb, "--help").stdout
    assert f"Usage: pager rule {verb} RULE [--seat [--for WHO] | --locked]" in page
    assert "--for WHO" in page and "WHO's seat layer" in page


# `pager rule list --seat --for WHO`: the read beside add and remove, behind
# the same gate: no seat reads another seat's rules.

def test_a_privileged_seat_lists_another_seats_layer(rig, monkeypatch):
    who_file().parent.mkdir(parents=True, exist_ok=True)
    who_file().write_text(RULE + "\nfrobnicate from:*\n", encoding="utf-8")
    as_seat(monkeypatch, "ivan")
    result = pager_cmd("rule", "list", "--seat", "--for", WHO)
    assert result.exit_code == EX_OK, (result.stdout, result.stderr)
    assert f"seat  {who_file()}" in result.stdout
    assert f"    1  {RULE}" in result.stdout
    assert "frobnicate" not in result.stdout.split("bad (skipped)")[0], "a bad line is not a rule"
    assert f"bad (skipped)  {who_file()}:2" in result.stdout, "WHO's own bad line is named"


def test_listing_a_seat_with_no_rules_file_says_so(rig, monkeypatch):
    who_file().parent.mkdir(parents=True, exist_ok=True)
    as_seat(monkeypatch, "ivan")
    result = pager_cmd("rule", "list", "--seat", "--for", WHO)
    assert result.exit_code == EX_OK, result.stderr
    assert f"seat  {who_file()} - no file" in result.stdout


def test_list_reads_what_add_wrote(rig, monkeypatch):
    as_seat(monkeypatch, "ivan")
    assert pager_cmd("rule", "add", "--seat", "--for", WHO, RULE).exit_code == EX_OK
    result = pager_cmd("rule", "list", "--seat", "--for", WHO)
    assert f"    1  {RULE}" in result.stdout, result.stdout


@pytest.mark.parametrize("caller", ["alpha", "worker", "ivan+x", WHO])
def test_anyone_else_is_refused_the_read_and_shown_nothing(rig, monkeypatch, caller):
    who_file().parent.mkdir(parents=True, exist_ok=True)
    who_file().write_text(RULE + "\n", encoding="utf-8")
    as_seat(monkeypatch, caller)
    before = everything(rig)
    result = pager_cmd("rule", "list", "--seat", "--for", WHO)
    assert result.exit_code == EX_REFUSED, (result.stdout, result.stderr)
    assert result.stdout == "" and RULE not in result.stderr, "not one rule shown"
    assert f"--for is for" in result.stderr and f"(you are {caller})" in result.stderr
    assert f"it reads the rules of another seat ({WHO}); nothing shown" in result.stderr
    assert "message send ivan" in result.stderr, "names the request-by-mail route"
    assert everything(rig) == before


@pytest.mark.parametrize("argv, words", [
    (["--for", WHO], "--for names another SEAT's layer"),
    (["--locked", "--for", WHO], "--for names another SEAT's layer"),
    (["--all", "--for", WHO], "--for names one seat's layer and --all every layer"),
    (["--seat", "--for", "../ivan"], "is not a seat's address"),
])
def test_list_for_refuses_in_its_own_words(rig, monkeypatch, argv, words):
    as_seat(monkeypatch, "ivan")
    result = pager_cmd("rule", "list", *argv)
    assert result.exit_code == EX_REFUSED, (argv, result.stdout, result.stderr)
    assert words in result.stderr and "nothing shown" in result.stderr, result.stderr
    assert "nothing written" not in result.stderr
    assert result.stdout == ""


def test_the_list_page_names_the_flag():
    page = pager_cmd("rule", "list", "--help").stdout
    assert "Usage: pager rule list [--seat [--for WHO] | --locked | --all]" in page
    assert "WHO's seat layer" in page and "privileged" in page
