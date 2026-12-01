"""Settings: JSON file in the per-user config directory, merged over defaults."""
from __future__ import annotations

import copy
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from . import APP_NAME, DEFAULT_PORT

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "port": DEFAULT_PORT,
    # auto: a USB HID board (Digispark, Beetle) if one is plugged in, else a WLED board on USB serial,
    # else Wi-Fi (hosts below). Or exactly one of "hid", "serial", "http".
    "transport": "auto",
    # e.g. "COM5" or "/dev/cu.usbserial-1410"; empty = autodetect.
    "serial_port": "",
    # Wi-Fi addresses tried in order. 4.3.2.1 is WLED's own access point.
    "hosts": ["copilot-led.local", "4.3.2.1"],
    "brightness": 120,
    # "off" turns the ring off when nothing is going on, "dim" keeps a faint glow.
    "idle": "off",
    # How long a state is kept without new events before falling back to idle.
    "ttl_minutes": {"done": 20, "error": 30, "working": 60, "attention": 720, "session": 720},
    # Per-state overrides, e.g. {"done": {"color": "#00FFFF"}}. See looks.py.
    "looks": {},
}

TRANSPORTS = ("auto", "http", "serial", "hid")
# The app's earlier name: its settings folder is moved to the new one on first use, its variable still works.
LEGACY_NAME = "copilot-status-led"


def _base_dir() -> Path:
    """The per-user folder that holds the settings folder."""
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")


def config_dir() -> Path:
    override = os.environ.get("COPILOT_LED_HOME") or os.environ.get("COPILOT_STATUS_LED_HOME")
    if override:
        return Path(override)
    path, legacy = _base_dir() / APP_NAME, _base_dir() / LEGACY_NAME
    if not path.exists() and legacy.is_dir():
        try:
            legacy.rename(path)
        except OSError:
            return legacy  # e.g. the old version still runs and keeps its log open (Windows): next time
    return path


def config_path() -> Path:
    return config_dir() / "config.json"


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _valid_type(value: Any, default: Any) -> bool:
    if isinstance(default, int):
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, type(default))


def _sanitize(cfg: dict) -> dict:
    """Replace invalid values with defaults so a typo in the file can't crash the app."""
    for key, default in DEFAULTS.items():
        if not _valid_type(cfg.get(key), default):
            log.warning("Setting %r has invalid value %r; using the default", key, cfg.get(key))
            cfg[key] = copy.deepcopy(default)
    if not 0 < cfg["port"] < 65536:
        cfg["port"] = DEFAULT_PORT
    if cfg["transport"] not in TRANSPORTS:
        log.warning("Unknown transport %r; using auto", cfg["transport"])
        cfg["transport"] = "auto"
    if cfg["idle"] not in ("off", "dim"):
        cfg["idle"] = "off"
    cfg["hosts"] = [h.strip() for h in cfg["hosts"] if isinstance(h, str) and h.strip()]
    for key, minutes in list(cfg["ttl_minutes"].items()):
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0:
            cfg["ttl_minutes"][key] = DEFAULTS["ttl_minutes"].get(key, 60)
    return cfg


class ConfigError(ValueError):
    """The settings file is missing or can't be read or parsed."""


def load(path: Path | None = None, strict: bool = False) -> dict:
    """The settings file merged over the defaults: just the defaults without the file, and a broken file
    is ignored with a warning. `strict` raises ConfigError for both (a reload keeps the running settings)."""
    path = path or config_path()
    try:
        # From bytes, json picks UTF-8, UTF-16 or UTF-32 by the byte order mark that Notepad and Windows
        # PowerShell 5.1 write (Set-Content -Encoding UTF8: UTF-8 with BOM; > and Out-File: UTF-16).
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("top level must be an object")
    except (OSError, ValueError) as e:
        reason = e.strerror if isinstance(e, OSError) and e.strerror else e
        if strict:
            raise ConfigError(f"{path}: {reason}") from e
        if not isinstance(e, FileNotFoundError):
            log.warning("Ignoring settings file %s: %s", path, reason)
        data = {}
    return _sanitize(deep_merge(DEFAULTS, data))


def ensure_file(path: Path | None = None) -> Path:
    """Create the settings file with defaults (for "Open settings") if it doesn't exist."""
    path = path or config_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
    return path
