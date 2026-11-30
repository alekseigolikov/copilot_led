"""Tray menu logic, using pystray's dummy backend (no GUI needed)."""
import json

import pytest

from copilot_status_led import config
from copilot_status_led.core import Core


class FakeIcon:
    def __init__(self):
        self.icon, self.title, self.menu_updates, self.stopped = None, "", 0, False

    def update_menu(self):
        self.menu_updates += 1

    def stop(self):
        self.stopped = True


@pytest.fixture
def tray(tmp_path, monkeypatch):
    monkeypatch.setenv("PYSTRAY_BACKEND", "dummy")
    pystray = pytest.importorskip("pystray")
    from copilot_status_led.tray import Tray

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"transport": "http", "hosts": []}))
    tray = Tray(Core({**config.load(path), "port": 0}, path))
    tray._pystray, tray._icon = pystray, FakeIcon()
    return tray


def visible_texts(menu, indent=""):
    texts = []
    for item in menu:
        texts.append(indent + item.text)
        if item.submenu:
            texts += visible_texts(item.submenu, indent + "  ")
    return texts


def find(menu, text):
    return next(item for item in menu if item.text == text)


def test_menu_shows_sessions_and_actions_work(tray):
    core = tray.core
    core.on_hook("userPromptSubmitted", {"sessionId": "abc", "cwd": "/home/me/project"})
    menu = tray._menu()
    texts = visible_texts(menu)
    assert texts[:2] == ["Copilot: Working", "LED: not connected (searching...)"]
    assert "  Working - project" in texts
    assert "Open WLED page" not in texts

    find(find(menu, "Test colors").submenu, "Error")(tray._icon)
    assert core.display_state() == "error"
    find(menu, "Pause")(tray._icon)
    assert core.paused and find(menu, "Pause").checked
    find(find(menu, "Sessions").submenu, "Clear all")(tray._icon)
    assert core.tracker.overall() == "idle"
    find(menu, "Quit")(tray._icon)
    assert tray._icon.stopped


def test_refresh_updates_icon_and_title(tray):
    tray.core.set_state("attention")
    tray._refresh()
    assert tray._icon.title == "Copilot: Needs you - LED not connected"
    assert tray._icon.icon.size == (64, 64)
    assert tray._icon.menu_updates == 1


def test_shows_why_the_led_is_not_connected(tray):
    tray.core.worker._set_status(error="Digispark HID /dev/hidraw3: permission denied. Install the udev rule ...",
                                 hint="no USB permission: install the udev rule")
    tray._refresh()
    assert tray._icon.title == "Copilot: Idle - LED not connected (no USB permission: install the udev rule)"
    assert visible_texts(tray._menu())[1] == "LED: not connected (no USB permission: install the udev rule)"
