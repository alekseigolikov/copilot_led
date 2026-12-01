import codecs
import json

from copilot_status_led import config
from copilot_status_led.looks import OFF, color_of, wled_state


def test_settings_file_errors_fall_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{ not json")
    assert config.load(path) == config.DEFAULTS
    path.write_text(json.dumps({"port": "8787", "transport": "bluetooth", "hosts": ["", " 10.0.0.5 "],
                                "brightness": 40, "ttl_minutes": {"done": -1}}))
    settings = config.load(path)
    assert settings["port"] == 8787
    assert settings["transport"] == "auto"
    assert settings["hosts"] == ["10.0.0.5"]
    assert settings["brightness"] == 40
    assert settings["ttl_minutes"]["done"] == 20


def test_settings_file_may_start_with_a_byte_order_mark(tmp_path):
    # As Windows PowerShell 5.1 writes it: Set-Content -Encoding UTF8, and > or Out-File (UTF-16LE).
    path = tmp_path / "config.json"
    text = json.dumps({"brightness": 40})
    for data in (codecs.BOM_UTF8 + text.encode("utf-8"), codecs.BOM_UTF16_LE + text.encode("utf-16-le")):
        path.write_bytes(data)
        assert config.load(path, strict=True)["brightness"] == 40


def test_looks_can_be_customized():
    settings = {"brightness": 90, "looks": {"done": {"color": "#00FFFF"}}}
    state = wled_state("done", settings)
    assert state["bri"] == 90
    assert state["seg"][0]["col"][0] == [0, 255, 255]
    assert color_of("done", settings["looks"]) == (0, 255, 255)


def test_invalid_look_falls_back_to_default():
    state = wled_state("error", {"looks": {"error": {"color": "red", "fx": "x"}}})
    assert state["seg"][0]["col"][0] == [255, 0, 0]


def test_idle_is_off_unless_dimmed():
    assert wled_state("idle", {"idle": "off"}) == OFF
    assert wled_state("off", {"idle": "dim"}) == OFF
    assert wled_state("idle", {"idle": "dim"})["bri"] == 10
