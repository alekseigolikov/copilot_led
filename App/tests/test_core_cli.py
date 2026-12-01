import json

import pytest

from copilot_status_led import cli, config
from copilot_status_led.core import Core
from copilot_status_led.looks import OFF


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"brightness": 50, "transport": "http", "hosts": []}))
    return path


def make_core(config_file, **overrides):
    return Core({**config.load(config_file), **overrides}, config_file, overrides)


def test_display_state(config_file):
    core = make_core(config_file, port=0)
    core.on_hook("userPromptSubmitted", {"sessionId": "a"})
    assert core.target()["seg"][0]["fx"] == 47 and core.target()["bri"] == 50
    core.set_paused(True)
    assert core.target() == OFF
    core.preview("error")
    assert core.display_state() == "error"


def test_reload_keeps_command_line_options(config_file):
    core = make_core(config_file, port=0, hosts=["127.0.0.1:9"])
    config_file.write_text(json.dumps({"brightness": 80, "port": 1234, "hosts": ["other"]}))
    core.reload_config()
    assert (core.settings["brightness"], core.settings["port"], core.settings["hosts"]) == (80, 0, ["127.0.0.1:9"])


def test_reload_keeps_settings_if_the_file_is_broken(config_file):
    core = make_core(config_file, port=0)
    config_file.write_text('{"brightness": 80,')  # e.g. saved in the middle of an edit
    core.reload_config()
    assert core.settings["brightness"] == 50


def test_cli_talks_to_the_running_app(config_file, capsys):
    core = make_core(config_file, port=0)
    core.start()
    args = ["--config", str(config_file), "--port", str(core.server.port)]
    try:
        assert cli.main([*args, "state", "attention"]) == 0
        assert capsys.readouterr().out.strip() == "Copilot: Needs you"
        assert cli.main([*args, "status"]) == 0
        assert json.loads(capsys.readouterr().out)["state"] == "attention"
    finally:
        core.stop()
    assert cli.main([*args, "status"]) == 1


def test_ports_lists_hid_boards(config_file, fake_hid, monkeypatch, capsys):
    monkeypatch.setattr("copilot_status_led.wled.list_serial_ports", lambda: [])
    fake_hid().add_board(b"/dev/hidraw3")
    assert cli.main(["--config", str(config_file), "ports"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "No serial ports found", "/dev/hidraw3\tHID\tCopilot Status LED"]
    fake_hid(None)
    assert cli.main(["--config", str(config_file), "ports"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "USB HID needs the hidapi package: pipx inject copilot-status-led hidapi, or pip install hidapi")
    monkeypatch.setattr("sys.platform", "win32")
    fake_hid()
    assert cli.main(["--config", str(config_file), "ports"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Plugged in but not listed? Windows: remove the DigiUSB driver, see App/README.md")
