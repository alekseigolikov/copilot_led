"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import signal
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import APP_NAME, __version__, config

log = logging.getLogger("copilot_status_led")

STATE_CHOICES = ("working", "attention", "error", "done", "idle", "clear")


def _setup_logging(verbose: bool, log_dir: Path) -> None:
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    if sys.stderr is not None:  # None under pythonw.exe
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        root.addHandler(stream)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        pass


def _api(port: int, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=3) as response:
        return json.loads(response.read())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Shows GitHub Copilot status on an LED ring (WLED or a USB HID board: Digispark or Beetle). "
                    "Without a command, runs the app.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=Path, help=f"settings file (default: {config.config_path()})")
    parser.add_argument("--port", type=int, help="local port for Copilot hooks (default: 8787)")
    parser.add_argument("--transport", choices=config.TRANSPORTS,
                        help="how to reach the LED device: hid = Digispark or Beetle (USB HID), serial = WLED on USB, "
                             "http = WLED on Wi-Fi, auto = the first one found in that order (default)")
    parser.add_argument("--serial-port", help="USB serial port, e.g. COM5 or /dev/cu.usbserial-1410")
    parser.add_argument("--host", action="append", dest="hosts", metavar="HOST",
                        help="WLED address on Wi-Fi (repeatable)")
    parser.add_argument("--no-tray", action="store_true", help="run without the tray icon")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("run", help="run the app (default)")
    state = commands.add_parser("state", help="set a state by hand in the running app (for testing)")
    state.add_argument("state", choices=STATE_CHOICES)
    state.add_argument("--session", help="session id (default: a 'manual' session)")
    commands.add_parser("status", help="print the running app's status")
    commands.add_parser("ports", help="list serial ports and USB HID boards (Digispark, Beetle)")
    auto = commands.add_parser("autostart", help="start the app at login")
    auto.add_argument("action", choices=("on", "off", "status"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config_file = args.config or config.config_path()
    overrides = {
        key: value
        for key, value in (("port", args.port), ("transport", args.transport),
                           ("serial_port", args.serial_port), ("hosts", args.hosts))
        if value is not None
    }
    settings = {**config.load(config_file), **overrides}
    command = args.command or "run"

    if command in ("state", "status"):
        try:
            if command == "state":
                result = _api(settings["port"], "/state", {"state": args.state, "session": args.session})
                print(f"Copilot: {result['label']}")
            else:
                print(json.dumps(_api(settings["port"], "/status"), indent=2))
        except urllib.error.HTTPError as e:
            print(f"Error: {e.read().decode('utf-8', 'replace')}", file=sys.stderr)
            return 1
        except OSError as e:
            print(f"The app is not running on port {settings['port']} ({e})", file=sys.stderr)
            return 1
        return 0

    if command == "ports":
        from .wled import HID_DRIVER_HINT, HID_PRODUCT, DeviceError, list_hid_devices, list_serial_ports

        ports = list_serial_ports()
        for port in ports:
            chip = port["chip"] or "-"
            print(f"{port['device']}\t{chip}\t{port['description']}")
        if not ports:
            print("No serial ports found")
        try:
            devices = list_hid_devices()
        except DeviceError as e:
            print(e)
        else:
            for device in devices:
                print(f"{device['name']}\tHID\t{HID_PRODUCT}")
            if not devices:
                print("No USB HID boards (Digispark, Beetle) found")
                if sys.platform == "win32":
                    print(f"Plugged in but not listed? {HID_DRIVER_HINT}")
        return 0

    if command == "autostart":
        from . import autostart

        if args.action == "on":
            autostart.enable()
        elif args.action == "off":
            autostart.disable()
        print("Start at login: " + ("on" if autostart.is_enabled() else "off"))
        return 0

    return run(settings, config_file, overrides, args.verbose, tray=not args.no_tray)


def run(settings: dict, config_file: Path, overrides: dict, verbose: bool, tray: bool = True) -> int:
    _setup_logging(verbose, config_file.parent)
    from .core import Core

    core = Core(settings, config_file, overrides)
    try:
        core.start()
    except OSError as e:
        log.error("Cannot listen on 127.0.0.1:%d (%s). Is the app already running?", settings["port"], e)
        return 1
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        shown = False
        if tray:
            from .tray import Tray

            shown = Tray(core).run()
        if not shown:
            log.info("Running without a tray icon; press Ctrl+C to stop")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        core.stop()
    return 0
