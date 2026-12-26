"""Linger's setting: one key, default from the template, read at every layer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sessionmail import _layer, _seat, _settings

ROOT = Path(__file__).resolve().parents[1]
SESSION = "11111111-2222-3333-4444-555555555555"
SEAT = "proj+task.worker"


def write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


def host(data) -> Path:
    if isinstance(data, dict):
        data = {"version": 1, "hooks": False, **data}
    return write(_settings.path(), data)


def seat_layer(data, name: str = "mail.json") -> Path:
    return write(_layer.settings_dir(SEAT) / name, data)


def session_layer(data, name: str = "mail.json") -> Path:
    return write(_layer.session_settings_dir(SESSION) / name, data)


@pytest.fixture(autouse=True)
def rig(monkeypatch, tmp_path):
    monkeypatch.setenv("SESSIONMAIL_HOME", str(tmp_path / "sessionmail"))
    monkeypatch.setenv("TM_AGENT_ADDRESS", SEAT)
    monkeypatch.delenv("CLAUDE_CODE_AGENT", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)


def read():
    return _seat.linger(_seat.resolve(), SESSION)


def test_linger_setting_default_is_the_templates():
    r = read()
    assert r.seconds == 30
    assert "default" in r.source and "template" in r.source
    assert r.ignored == ()


def test_linger_setting_host_alone():
    host({"linger": 12})
    r = read()
    assert r.seconds == 12 and "mail.json" in r.source


def test_linger_setting_session_beats_seat_beats_host():
    host({"linger": 10})
    assert read().seconds == 10
    seat_layer({"linger": 20})
    assert read().seconds == 20
    session_layer({"linger": 40})
    r = read()
    assert r.seconds == 40
    assert "40" in r.source


def test_linger_setting_session_dropin():
    host({"linger": 10})
    session_layer({"linger": 45}, "mail.d/50-x.json")
    r = read()
    assert r.seconds == 45 and "50-x.json" in r.source


def test_linger_setting_zero_is_a_value():
    host({"linger": 10})
    session_layer({"linger": 0})
    r = read()
    assert r.seconds == 0 and r.ignored == ()


@pytest.mark.parametrize("bad", [True, "30", -1, 3601, 2.5])
def test_linger_setting_invalid_session_value_is_ignored_and_said(bad):
    seat_layer({"linger": 7})
    session_layer({"linger": bad})
    r = read()
    assert r.seconds == 7
    assert len(r.ignored) == 1
    assert json.dumps(bad) in r.ignored[0] and "mail.json" in r.ignored[0]


def test_linger_setting_bad_seat_file_is_skipped_and_said():
    host({"linger": 9})
    seat_layer("{not json")
    r = read()
    assert r.seconds == 9
    assert any("seat" in i and "skipped" in i for i in r.ignored)


def test_linger_setting_schema_declares_it():
    schema = json.loads((ROOT / "src/sessionmail/mail.schema.json").read_text())
    p = schema["properties"]["linger"]
    assert (p["type"], p["minimum"], p["maximum"]) == ("integer", 0, 3600)
    d = p["description"]
    for words in ("whole seconds", "0 turns it off", "most specific wins", "no variable"):
        assert words in d


def test_linger_setting_template_holds_30():
    assert json.loads(_settings.template())["linger"] == 30
    assert _settings.template_value("linger") == 30
    assert _settings.template_value("nope") is None


def test_linger_setting_fresh_body_holds_no_linger():
    body = json.loads(_settings.fresh_body())
    assert "linger" not in body
    assert body["version"] == 1


def test_linger_setting_install_puts_it_in_the_installed_template():
    _settings.install(make=True)
    got = json.loads((_settings.path().parent / _settings.INSTALLED_TEMPLATE).read_text())
    assert got["linger"] == 30
