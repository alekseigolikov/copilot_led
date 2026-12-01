"""Wires the hook server, the session tracker and the LED device together."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from . import __version__, config
from .looks import STATES, wled_state
from .server import Handlers, HookServer
from .status import Tracker
from .wled import DeviceWorker

log = logging.getLogger(__name__)


class Core:
    def __init__(self, settings: dict, config_file: Path | None = None, overrides: dict | None = None):
        """settings: loaded settings with overrides (command line options) already applied."""
        self.settings = settings
        self.config_file = config_file
        self.overrides = dict(overrides or {})
        self.tracker = Tracker(settings.get("ttl_minutes"))
        self.worker = DeviceWorker(self.target, settings)
        self.tracker.add_listener(self.worker.wake)
        self.server: HookServer | None = None
        self.paused = False
        self._preview: tuple[str, float] | None = None
        # The settings file's mtime when last read (None: no file) and whether that read worked.
        self._read_mtime: float | None = None
        self._read_ok = True
        self._quit = threading.Event()
        self._housekeeping = threading.Thread(target=self._housekeep, name="housekeeping", daemon=True)

    # What to show ------------------------------------------------------------------------------

    def display_state(self) -> str:
        preview = self._preview
        if preview and time.monotonic() < preview[1]:
            return preview[0]
        if self.paused:
            return "off"
        return self.tracker.overall()

    def target(self) -> dict:
        return wled_state(self.display_state(), self.settings)

    # Inputs ------------------------------------------------------------------------------------

    def on_hook(self, event: str, payload: object) -> None:
        self.tracker.handle(event, payload)

    def set_state(self, state: str, session: str | None = None) -> None:
        self.tracker.set_state(state, session)

    def preview(self, state: str, seconds: float = 5.0) -> None:
        """Show a state on the ring for a few seconds (tray "Test colors")."""
        if state not in STATES and state != "off":
            raise ValueError(f"unknown state {state!r}")
        self._preview = (state, time.monotonic() + seconds)
        self.worker.wake()
        timer = threading.Timer(seconds + 0.1, self.worker.wake)
        timer.daemon = True
        timer.start()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self.worker.wake()

    def reconnect(self) -> None:
        self.worker.reconnect()

    def reload_config(self, quiet: bool = False) -> bool:
        """Re-read the settings file (done automatically when the file changes). If it is missing or broken,
        keeps the current settings and returns False; `quiet` skips the warning (for retries)."""
        try:
            loaded = config.load(self.config_file, strict=True)
        except config.ConfigError as e:
            if not quiet:
                log.warning("Keeping the current settings: %s", e)
            return False
        settings = {**loaded, **self.overrides}
        # The port is only read at startup; keep the one we are listening on.
        settings["port"] = self.settings["port"]
        if settings != self.settings:
            self.settings = settings
            self.tracker.set_ttl(settings.get("ttl_minutes"))
            self.worker.update_settings(settings)
            log.info("Settings reloaded")
        return True

    def status(self) -> dict:
        snapshot = self.tracker.snapshot()
        snapshot.update({
            "display": self.display_state(),
            "paused": self.paused,
            "device": self.worker.status,
            "version": __version__,
        })
        return snapshot

    # Lifecycle ---------------------------------------------------------------------------------

    def start(self) -> None:
        """Raises OSError if the hook port is already taken."""
        self.server = HookServer(self.settings["port"], Handlers(self.on_hook, self.set_state, self.status))
        self.server.start()
        self.worker.start()
        self._housekeeping.start()
        log.info("Listening on http://127.0.0.1:%d/", self.server.port)

    def stop(self) -> None:
        self._quit.set()
        if self.server is not None:
            self.server.stop()
        self.worker.stop()

    def _housekeep(self) -> None:
        while not self._quit.wait(1.0):
            try:
                self.tracker.expire()
                self._check_config()
            except Exception:  # noqa: BLE001 - keep housekeeping alive
                log.exception("Housekeeping failed")

    def _check_config(self) -> None:
        """Reload the settings file when it changes; retry a failed read every tick (logged once per mtime).
        The first check reads an existing file again, as the app loads the settings before it sets up logging:
        a broken file gets logged and a failed read retried."""
        mtime = self._config_mtime()
        if mtime == self._read_mtime and self._read_ok:
            return
        retry = mtime == self._read_mtime
        self._read_mtime, self._read_ok = mtime, True  # so a bug in reloading isn't retried every tick
        self._read_ok = self.reload_config(quiet=retry)

    def _config_mtime(self) -> float | None:
        try:
            return (self.config_file or config.config_path()).stat().st_mtime
        except OSError:
            return None
