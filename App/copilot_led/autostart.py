"""Start the app at login: LaunchAgent (macOS), HKCU Run key (Windows), XDG autostart (Linux)."""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "io.github.alekseigolikov.copilot-led"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "CopilotLED"
# The entries of the app's earlier name, copilot-status-led: removed when autostart is turned on or off.
LEGACY_LABEL = "io.github.alekseigolikov.copilot-status-led"
LEGACY_RUN_VALUE = "CopilotStatusLED"


def command(executable: str | None = None, platform: str = sys.platform) -> list[str]:
    exe = executable or sys.executable
    if platform == "win32" and Path(exe).name.lower() == "python.exe":
        # pythonw.exe has no console window.
        pythonw = Path(exe).with_name("pythonw.exe")
        if pythonw.exists():
            exe = str(pythonw)
    return [exe, "-m", "copilot_led"]


def _file(platform: str, home: Path | None, legacy: bool = False) -> Path:
    if platform == "darwin":
        label = LEGACY_LABEL if legacy else LABEL
        return (home or Path.home()) / "Library" / "LaunchAgents" / f"{label}.plist"
    config_home = home / ".config" if home else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config_home / "autostart" / ("copilot-status-led.desktop" if legacy else "copilot-led.desktop")


def _desktop_quote(arg: str) -> str:
    if not any(c in arg for c in ' \t"\'\\`$;&|<>()*?#~'):
        return arg
    escaped = "".join("\\" + c if c in '"`$\\' else c for c in arg)
    return f'"{escaped}"'


def launch_agent(cmd: list[str]) -> bytes:
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": cmd,
        "RunAtLoad": True,
        "ProcessType": "Interactive",
        "LimitLoadToSessionType": "Aqua",
    })


def desktop_entry(cmd: list[str]) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Copilot Status LED\n"
        f"Exec={' '.join(_desktop_quote(c) for c in cmd)}\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def is_enabled(platform: str = sys.platform, home: Path | None = None) -> bool:
    if platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, RUN_VALUE)
            return True
        except OSError:
            return False
    return _file(platform, home).exists()


def enable(platform: str = sys.platform, home: Path | None = None, executable: str | None = None) -> None:
    cmd = command(executable, platform)
    if platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
    else:
        path = _file(platform, home)
        path.parent.mkdir(parents=True, exist_ok=True)
        if platform == "darwin":
            path.write_bytes(launch_agent(cmd))
        else:
            path.write_text(desktop_entry(cmd), encoding="utf-8")
    _remove(platform, home, legacy=True)


def disable(platform: str = sys.platform, home: Path | None = None) -> None:
    for legacy in (False, True):
        _remove(platform, home, legacy)


def _remove(platform: str, home: Path | None, legacy: bool) -> None:
    if platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, LEGACY_RUN_VALUE if legacy else RUN_VALUE)
        except FileNotFoundError:
            pass
        return
    try:
        _file(platform, home, legacy).unlink()
    except FileNotFoundError:
        pass
