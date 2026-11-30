"""Menu bar (macOS) / system tray (Windows, Linux) icon, using pystray."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable

from . import autostart, config
from .core import Core
from .icons import ring_icon
from .looks import LABELS, color_of

log = logging.getLogger(__name__)

TEST_STATES = ("working", "attention", "error", "done", "off")


def open_path(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-t", str(path)])  # noqa: S603, S607
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607


def _hide_dock_icon() -> None:
    """Menu bar only on macOS (no Dock icon). Must run before the NSApplication is created."""
    try:
        from AppKit import NSBundle  # type: ignore[import-not-found]

        info = NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["LSUIElement"] = "1"
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


class Tray:
    def __init__(self, core: Core):
        self.core = core
        self._icon: Any = None
        self._pystray: Any = None
        self._signature: tuple | None = None
        self._quit = threading.Event()

    def run(self) -> bool:
        """Show the icon and block until Quit. Returns False if there is no tray (no GUI session)."""
        if sys.platform == "darwin":
            _hide_dock_icon()
        try:
            import pystray

            self._pystray = pystray
            self._icon = pystray.Icon("copilot-status-led", icon=self._image(), title=self._title(),
                                      menu=self._menu())
        except Exception as e:  # noqa: BLE001 - e.g. no display on Linux
            log.warning("System tray is not available (%s); running without an icon", e)
            return False
        self._icon.run(setup=self._setup)
        self._quit.set()
        return True

    def _setup(self, icon: Any) -> None:
        icon.visible = True
        threading.Thread(target=self._refresh_loop, name="tray-refresh", daemon=True).start()

    # Live updates ------------------------------------------------------------------------------

    def _current_signature(self) -> tuple:
        snapshot = self.core.tracker.snapshot()
        device = self.core.worker.status
        return (
            self.core.display_state(),
            self.core.paused,
            device["connected"],
            device["description"],
            device["web_url"],
            device.get("hint"),
            tuple((s["id"], s["state"], s["cwd"]) for s in snapshot["sessions"]),
        )

    def _refresh_loop(self) -> None:
        while not self._quit.wait(0.5):
            try:
                signature = self._current_signature()
                if signature != self._signature:
                    self._signature = signature
                    self._on_ui_thread(self._refresh)
            except Exception:  # noqa: BLE001 - keep refreshing
                log.exception("Tray refresh failed")

    def _on_ui_thread(self, fn: Callable[[], None]) -> None:
        if sys.platform == "darwin":
            from PyObjCTools import AppHelper  # type: ignore[import-not-found]

            AppHelper.callAfter(fn)
        else:
            fn()

    def _refresh(self) -> None:
        self._icon.icon = self._image()
        self._icon.title = self._title()
        self._icon.update_menu()

    def _image(self) -> Any:
        state = self.core.display_state()
        color = None if self.core.paused else color_of(state, self.core.settings.get("looks"))
        return ring_icon(color, self.core.worker.status["connected"])

    def _title(self) -> str:
        title = f"Copilot: {LABELS.get(self.core.display_state(), '?')}"
        if self.core.paused:
            title += " (paused)"
        device = self.core.worker.status
        if not device["connected"]:
            title += " - LED not connected" + (f" ({device['hint']})" if device.get("hint") else "")
        return title[:127]  # Windows tooltips hold at most 127 characters

    # Menu --------------------------------------------------------------------------------------

    def _menu(self) -> Any:
        item, menu = self._pystray.MenuItem, self._pystray.Menu
        core = self.core
        return menu(
            item(lambda _: f"Copilot: {LABELS.get(core.display_state(), '?')}", None, enabled=False),
            item(lambda _: self._device_text(), None, enabled=False),
            item("Sessions", menu(self._session_items)),
            item("Test colors", menu(*[item(LABELS[s], self._preview_action(s)) for s in TEST_STATES])),
            menu.SEPARATOR,
            item("Pause", self._toggle_pause, checked=lambda _: core.paused),
            item("Reconnect LED", self._reconnect),
            item("Open WLED page", self._open_wled, visible=lambda _: bool(core.worker.status["web_url"])),
            item("Open status page", self._open_status),
            item("Open settings file", self._open_settings),
            item("Start at login", self._toggle_autostart, checked=lambda _: autostart.is_enabled()),
            menu.SEPARATOR,
            item("Quit", self._quit_app),
        )

    def _device_text(self) -> str:
        device = self.core.worker.status
        if device["connected"]:
            return f"LED: {device['description']}"
        if device.get("hint"):
            return f"LED: not connected ({device['hint']})"
        return "LED: not connected" + (" (searching...)" if not device["error"] else "")

    def _session_items(self) -> list:
        item = self._pystray.MenuItem
        items = [
            item(f"{s['label']} - {self._session_name(s)}", None, enabled=False)
            for s in self.core.tracker.snapshot()["sessions"]
        ] or [item("No sessions", None, enabled=False)]
        items += [self._pystray.Menu.SEPARATOR, item("Clear all", self._clear_sessions)]
        return items

    @staticmethod
    def _session_name(session: dict) -> str:
        if session["cwd"]:
            return Path(session["cwd"]).name or session["cwd"]
        return session["id"][:8]

    # Actions (pystray passes (icon, item) only to callables that accept them) -----------------

    def _preview_action(self, state: str) -> Callable[[], None]:
        def action() -> None:
            self.core.preview(state)

        return action

    def _clear_sessions(self) -> None:
        self.core.set_state("clear")

    def _toggle_pause(self) -> None:
        self.core.set_paused(not self.core.paused)

    def _reconnect(self) -> None:
        self.core.reconnect()

    def _open_wled(self) -> None:
        url = self.core.worker.status["web_url"]
        if url:
            webbrowser.open(url)

    def _open_status(self) -> None:
        webbrowser.open(f"http://127.0.0.1:{self.core.settings['port']}/")

    def _open_settings(self) -> None:
        try:
            open_path(config.ensure_file(self.core.config_file))
        except OSError:
            log.exception("Cannot open the settings file")

    def _toggle_autostart(self) -> None:
        try:
            if autostart.is_enabled():
                autostart.disable()
            else:
                autostart.enable()
        except OSError:
            log.exception("Cannot change the start-at-login setting")
        self._icon.update_menu()

    def _quit_app(self) -> None:
        self._quit.set()
        self._icon.stop()
