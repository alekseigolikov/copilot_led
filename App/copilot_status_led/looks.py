"""What the LED ring shows for each state, as WLED JSON API state objects."""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

# Most urgent first: with several sessions the ring shows the most urgent state.
STATES = ("attention", "error", "working", "done", "idle")
PRIORITY = {state: rank for rank, state in enumerate(reversed(STATES))}

LABELS = {
    "attention": "Needs you",
    "error": "Error",
    "working": "Working",
    "done": "Done",
    "idle": "Idle",
    "off": "Off",
}

# WLED effect ids: 0 Solid, 1 Blink, 2 Breathe, 47 Loading (a spinning comet).
# sx = effect speed, ix = intensity; both 0-255.
DEFAULT_LOOKS: dict[str, dict[str, Any]] = {
    "working": {"color": "#0050FF", "fx": 47, "sx": 160, "ix": 16},
    "attention": {"color": "#FF6400", "fx": 2, "sx": 200, "ix": 128},
    "error": {"color": "#FF0000", "fx": 1, "sx": 200, "ix": 128},
    "done": {"color": "#00FF28", "fx": 0, "sx": 128, "ix": 128},
    # Only used when the "idle" setting is "dim"; otherwise idle turns the ring off.
    "idle": {"color": "#141428", "fx": 0, "sx": 128, "ix": 128, "bri": 10},
}

OFF: dict[str, Any] = {"on": False, "transition": 5}


def parse_color(value: Any) -> list[int]:
    """Accept "#RRGGBB" or [r, g, b]."""
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if len(text) == 6:
            return [int(text[i:i + 2], 16) for i in (0, 2, 4)]
    elif isinstance(value, (list, tuple)) and len(value) >= 3:
        return [max(0, min(255, int(c))) for c in value[:3]]
    raise ValueError(f"bad color {value!r}")


def look(state: str, overrides: dict | None = None) -> dict[str, Any]:
    base = DEFAULT_LOOKS.get(state, DEFAULT_LOOKS["working"])
    custom = (overrides or {}).get(state)
    return {**base, **custom} if isinstance(custom, dict) else dict(base)


def color_of(state: str, overrides: dict | None = None) -> tuple[int, int, int] | None:
    """Color for the tray icon; None for idle/off."""
    if state not in PRIORITY or state == "idle":
        return None
    try:
        r, g, b = parse_color(look(state, overrides)["color"])
    except (KeyError, TypeError, ValueError):
        r, g, b = parse_color(DEFAULT_LOOKS[state]["color"])
    return r, g, b


def _segment_state(lk: dict[str, Any], brightness: Any) -> dict[str, Any]:
    return {
        "on": True,
        "bri": max(1, min(255, int(lk.get("bri", brightness)))),
        "transition": 5,
        "seg": [{
            "id": 0,
            "on": True,
            "fx": int(lk["fx"]),
            "sx": int(lk["sx"]),
            "ix": int(lk["ix"]),
            # Palette 0 makes effects use the segment colors below.
            "pal": 0,
            "col": [parse_color(lk["color"]), [0, 0, 0], [0, 0, 0]],
        }],
    }


def wled_state(state: str, settings: dict) -> dict[str, Any]:
    """WLED /json/state body for a display state ("off" turns the ring off)."""
    if state == "off" or (state == "idle" and settings.get("idle", "off") != "dim"):
        return dict(OFF)
    brightness = settings.get("brightness", 120)
    try:
        return _segment_state(look(state, settings.get("looks")), brightness)
    except (KeyError, TypeError, ValueError) as e:
        log.warning("Invalid look for %r in settings (%s); using the default", state, e)
        return _segment_state(look(state), brightness)
