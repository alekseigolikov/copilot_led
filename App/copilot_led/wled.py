"""Talking to the LED device: WLED's JSON API over Wi-Fi (HTTP) or USB serial, or our USB HID board (Digispark or Beetle)."""
from __future__ import annotations

import contextlib
import http.client
import importlib
import ipaddress
import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
from typing import Any, Callable

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover - pyserial is a dependency, but Wi-Fi works without it
    serial = None
    list_ports = None

from .looks import OFF

log = logging.getLogger(__name__)

# USB-UART bridges used on ESP8266/ESP32 boards. Only these ports are probed automatically.
USB_UART_CHIPS = {0x1A86: "CH340", 0x10C4: "CP210x", 0x0403: "FTDI", 0x067B: "PL2303", 0x303A: "Espressif"}
RESEND_SECONDS = 30.0
RETRY_SECONDS = 10.0
# Probes without an answer before the port WLED was last attached on is rejected like any other port.
LAST_SERIAL_PROBES = 3

# USB HID board (Device/Digispark, Device/Beetle). V-USB's shared VID/PID, so the strings identify our firmware.
HID_VID, HID_PID = 0x16C0, 0x05DF
HID_MANUFACTURER = "github.com/alekseigolikov"
HID_PRODUCT = "Copilot Status LED"
HID_PROTOCOL = 1
HID_SET_LOOK = 0x01
# WLED effect id -> board effect (0 off, 1 solid, 2 blink, 3 breathe, 4 spinner). Other effects show solid.
HID_EFFECTS = {0: 1, 1: 2, 2: 3, 47: 4}
UDEV_RULE = "Device/Digispark/99-copilot-led.rules"
# Digistump's Windows driver package binds DigiUSB.inf (libusb-win32) to this VID/PID, hiding the board from hidapi.
HID_DRIVER_HINT = "Windows: remove the DigiUSB driver, see App/README.md"
# WLED's own access point (WLED-AP) is 4.3.2.1: a public internet address, so it is only used from that Wi-Fi.
WLED_AP_NETWORK = ipaddress.ip_network("4.3.2.0/24")


class DeviceError(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        # Short advice for the tray, e.g. "pip install hidapi".
        self.hint = hint


class NotWledError(DeviceError):
    """The serial port opened, but nothing answered like WLED."""


class DeviceBusy(DeviceError):
    """The device didn't take the state this time; send it again soon."""


def _compact(state: dict) -> bytes:
    return json.dumps(state, separators=(",", ":")).encode("ascii")


class HttpTransport:
    kind = "http"

    def __init__(self, host: str, timeout: float = 2.0):
        host = host.strip().rstrip("/")
        self.host = host.split("://", 1)[1] if "://" in host else host
        self.timeout = timeout
        self.description = f"WLED at {self.host}"
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def web_url(self) -> str:
        return f"http://{self.host}/"

    @property
    def address(self) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        """The host as an IP address (without port), or None for a host name."""
        name = self.host.split("/", 1)[0]
        if name.startswith("["):
            name = name[1:].partition("]")[0]
        elif name.count(":") == 1:
            name = name.partition(":")[0]
        try:
            return ipaddress.ip_address(name)
        except ValueError:
            return None

    def off_wled_ap(self) -> bool:
        """True if the host is on WLED-AP's network but this computer isn't connected to that Wi-Fi."""
        address = self.address
        if address is None or address not in WLED_AP_NETWORK:
            return False
        local = _local_address(str(address))
        return local is None or ipaddress.ip_address(local) not in WLED_AP_NETWORK

    def _request(self, path: str, data: bytes | None = None) -> bytes:
        # Checked every time: once this computer joins another Wi-Fi, 4.3.2.1 is reached over the internet.
        if self.off_wled_ap():
            raise DeviceError(f"{self.host}: not connected to the WLED-AP Wi-Fi")
        headers = {"Content-Type": "application/json"} if data is not None else {}
        request = urllib.request.Request(f"http://{self.host}{path}", data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.read()
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise DeviceError(f"{self.host}: {e}") from e

    def connect(self) -> str:
        try:
            info = json.loads(self._request("/json/info"))
        except ValueError as e:
            raise DeviceError(f"{self.host}: not a WLED device") from e
        if not isinstance(info, dict) or "ver" not in info:
            raise DeviceError(f"{self.host}: not a WLED device")
        self.description = f"{info.get('name') or 'WLED'} {info['ver']} at {self.host} (Wi-Fi)"
        return self.description

    def send(self, state: dict) -> None:
        self._request("/json/state", _compact(state))

    def ping(self) -> None:
        pass

    def close(self) -> None:
        pass


def _local_address(address: str) -> str | None:
    """The local IP address the OS would use to reach `address` (a UDP "connect" sends nothing)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((address, 80))
            return sock.getsockname()[0]
    except (OSError, ValueError):
        return None


class SerialTransport:
    """WLED reads JSON API objects from its serial port (115200 baud) and answers "v" with its version."""

    kind = "serial"
    web_url = None

    def __init__(self, port: str, baudrate: int = 115200):
        self.port = port
        self.baudrate = baudrate
        self.description = f"WLED on {port}"
        self._serial: Any = None

    def connect(self, boot_wait: float = 6.0) -> str:
        if serial is None:
            raise DeviceError("pyserial is not installed")
        port = serial.Serial()
        port.port, port.baudrate, port.timeout, port.write_timeout = self.port, self.baudrate, 0.05, 2
        # On ESP8266 dev boards DTR/RTS drive the reset and boot pins; keep both released.
        port.dtr = False
        port.rts = False
        try:
            port.open()
        except (OSError, serial.SerialException) as e:
            raise DeviceError(f"{self.port}: {e}") from e
        self._serial = port
        try:
            # Opening the port can reboot the board, so keep asking for a few seconds.
            version = self._probe(boot_wait)
        except DeviceError:
            self.close()
            raise
        if version is None:
            self.close()
            raise NotWledError(f"{self.port}: no answer from WLED")
        self.description = f"{version} on {self.port} (USB)"
        return self.description

    def _probe(self, wait: float) -> str | None:
        deadline = time.monotonic() + wait
        buffer, next_write = b"", 0.0
        try:
            self._serial.reset_input_buffer()
            while time.monotonic() < deadline:
                if time.monotonic() >= next_write:
                    self._serial.write(b"v")
                    next_write = time.monotonic() + 0.5
                buffer += self._serial.read(256)
                *lines, buffer = buffer.split(b"\n")
                for line in lines:
                    text = line.decode("ascii", "replace").strip()
                    if text.startswith("WLED "):
                        return text
                buffer = buffer[-512:]
        except (OSError, serial.SerialException) as e:
            raise DeviceError(f"{self.port}: {e}") from e
        return None

    def _read_for(self, seconds: float) -> bytes:
        data, deadline = b"", time.monotonic() + seconds
        while time.monotonic() < deadline:
            data += self._serial.read(256)
        return data

    def send(self, state: dict) -> None:
        # WLED discards one byte after each JSON object, so the newline is required.
        data = _compact(state) + b"\n"
        for _ in range(2):
            try:
                self._serial.reset_input_buffer()
                self._serial.write(data)
                self._serial.flush()
                reply = self._read_for(0.15)
            except (OSError, serial.SerialException) as e:
                raise DeviceError(f"{self.port}: {e}") from e
            if b'{"error"' not in reply:
                return
            time.sleep(0.1)
        raise DeviceBusy(f"WLED on {self.port} reported a busy JSON buffer")

    def ping(self) -> None:
        if self._probe(1.5) is None:
            raise DeviceError(f"{self.port}: WLED stopped answering")

    def close(self) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:  # noqa: BLE001 - closing a vanished port may fail; nothing to do
                pass
            self._serial = None


def list_serial_ports() -> list[dict]:
    if list_ports is None:
        return []
    return [
        {
            "device": p.device,
            "description": p.description or "",
            "vid": p.vid,
            "pid": p.pid,
            "chip": USB_UART_CHIPS.get(p.vid or -1, ""),
        }
        for p in sorted(list_ports.comports(), key=lambda p: p.device)
    ]


def hid_report(state: dict) -> bytes:
    """The board's 8-byte "set look" feature report for a WLED JSON state."""
    seg = state.get("seg")
    if isinstance(seg, list):
        seg = seg[0] if seg else {}
    if not isinstance(seg, dict):
        seg = {}
    brightness = _byte(state.get("bri"), 128)
    if not state.get("on", True) or not seg.get("on", True) or brightness == 0:
        return bytes([HID_SET_LOOK, 0, 0, 0, 0, 0, 0, 0])
    colors = seg.get("col")
    color = colors[0] if isinstance(colors, list) and colors else None
    if not isinstance(color, (list, tuple)) or len(color) < 3:
        color = [255, 255, 255]
    r, g, b = (_byte(c, 0) for c in color[:3])
    effect = HID_EFFECTS.get(seg.get("fx", 0), 1)
    return bytes([HID_SET_LOOK, effect, r, g, b, brightness, _byte(seg.get("sx"), 128), 0])


def _byte(value: Any, default: int) -> int:
    try:
        return max(0, min(255, int(value)))
    except (TypeError, ValueError):
        return default


def _parse_hid_status(data: bytes) -> dict | None:
    """Status report: "CS", protocol, firmware major, minor, LED count, effect, brightness.

    Depending on the OS, hidapi returns the report-ID byte first or not, so "CS" is at index 0 or 1."""
    for start in (0, 1):
        report = data[start:start + 8]
        if report[:2] == b"CS" and len(report) >= 6:
            return {"protocol": report[2], "firmware": f"{report[3]}.{report[4]}", "leds": report[5]}
    return None


def _load_hid() -> Any:
    """hidapi's module, or None if it isn't installed.

    On Linux its hidraw backend is preferred: it reads device names without extra permissions and keeps
    the kernel driver attached (the "hid" module there uses libusb)."""
    for name in ("hidraw", "hid") if sys.platform.startswith("linux") else ("hid",):
        try:
            module = importlib.import_module(name)
        except (ImportError, OSError):
            continue
        if hasattr(module, "enumerate"):
            return module
    return None


def _require_hid() -> Any:
    hid = _load_hid()
    if hid is None:
        install = "pipx inject copilot-led hidapi, or pip install hidapi"
        raise DeviceError(f"USB HID needs the hidapi package: {install}", hint=f"install hidapi: {install}")
    return hid


def _hid_path_name(path: Any) -> str:
    return path.decode("utf-8", "replace") if isinstance(path, bytes) else str(path)


def list_hid_devices() -> list[dict]:
    """Connected boards with our firmware, sorted by path. Raises DeviceError if hidapi is missing."""
    hid = _require_hid()
    try:
        found = hid.enumerate(HID_VID, HID_PID)
    except Exception as e:  # noqa: BLE001 - e.g. libusb fails to initialize
        raise DeviceError(f"USB HID: {e}") from e
    paths = {
        d["path"] for d in found
        if (d.get("manufacturer_string") or "").strip() == HID_MANUFACTURER
        and (d.get("product_string") or "").strip() == HID_PRODUCT
    }
    return [{"path": path, "name": _hid_path_name(path)} for path in sorted(paths)]


def _hid_error_text(device: Any) -> str:
    """hidapi's own message, e.g. "Failed to open a device with path '/dev/hidraw3': Permission denied"."""
    try:
        text = device.error()
    except Exception:  # noqa: BLE001 - not every binding has it
        return ""
    # The libusb backend has no messages ("not implemented"); "Success" means no error was recorded.
    return "" if not isinstance(text, str) or text == "Success" or "not implemented" in text else text


def _open_hid(hid: Any, path: bytes) -> Any:
    if not hasattr(hid, "device"):
        return hid.Device(path=path)  # the "hid" package (ctypes) has the same methods
    device = hid.device()  # the "hidapi" package (cython-hidapi)
    try:
        device.open_path(path)
    except Exception as e:  # noqa: BLE001 - its "open failed" doesn't say why; hidapi's message does
        raise OSError(_hid_error_text(device) or str(e)) from e
    return device


class HidTransport:
    """USB HID board (Digispark or Beetle): renders the effects itself from a "set look" feature report.

    The device is opened for each operation, so unplugging it, plugging it back in and the Digispark's
    bootloader (which shows up as another device for ~5 s after plug-in) need no special handling."""

    kind = "hid"
    web_url = None

    def __init__(self, path: bytes):
        self.path = path
        self.name = _hid_path_name(path)
        self.description = "USB HID"

    def connect(self) -> str:
        status = self._status()
        self.description = f"USB HID (fw {status['firmware']}, {status['leds']} LEDs)"
        return self.description

    def send(self, state: dict) -> None:
        # hidapi expects the report ID first; 0 = the board has no report IDs (not transmitted).
        report = bytes([0]) + hid_report(state)

        def write(device: Any) -> None:
            result = device.send_feature_report(report)
            if isinstance(result, int) and result < 0:  # cython-hidapi returns -1 instead of raising
                raise OSError("write failed")

        self._call(write)

    def ping(self) -> None:
        self._status()

    def close(self) -> None:
        pass

    def _status(self) -> dict:
        data = self._call(lambda device: bytes(device.get_feature_report(0, 9)))
        status = _parse_hid_status(data)
        if status is None:
            raise DeviceError(f"USB HID {self.name}: unexpected status report {data.hex(' ') or '(empty)'}")
        if status["protocol"] != HID_PROTOCOL:
            raise DeviceError(f"USB HID {self.name}: firmware protocol {status['protocol']} is not supported "
                              f"(expected {HID_PROTOCOL}); update the app or the firmware")
        return status

    def _call(self, action: Callable[[Any], Any]) -> Any:
        hid = _require_hid()
        device = None
        try:
            device = _open_hid(hid, self.path)
            return action(device)
        except Exception as e:  # noqa: BLE001 - hidapi bindings raise OSError, ValueError or their own errors
            text = (_hid_error_text(device) if device is not None else "") or str(e) or type(e).__name__
            raise self._error(text) from e
        finally:
            if device is not None:
                with contextlib.suppress(Exception):
                    device.close()

    def _error(self, text: str) -> DeviceError:
        if sys.platform.startswith("linux") and self._permission_denied(text):
            return DeviceError(f"USB HID {self.name}: permission denied. Install the udev rule {UDEV_RULE} "
                               "(see Device/Digispark/README.md) and plug the board in again",
                               hint="no USB permission: install the udev rule")
        return DeviceError(f"USB HID {self.name}: {text}")

    def _permission_denied(self, text: str) -> bool:
        if "permission denied" in text.lower():
            return True
        path = os.fsencode(self.path)
        return path.startswith(b"/dev/") and os.path.exists(path) and not os.access(path, os.R_OK | os.W_OK)


class DeviceWorker(threading.Thread):
    """Keeps the LED ring in sync with get_target(), (re)connecting as needed."""

    def __init__(self, get_target: Callable[[], dict], settings: dict,
                 on_change: Callable[[], None] | None = None,
                 list_ports_fn: Callable[[], list] = list_serial_ports,
                 list_hid_fn: Callable[[], list] = list_hid_devices):
        super().__init__(name="wled-device", daemon=True)
        self.settings = settings
        self._get_target = get_target
        self._on_change = on_change
        self._list_ports = list_ports_fn
        self._list_hid = list_hid_fn
        self._wake = threading.Event()
        self._quit = False
        self._reconnect = False
        self._transport: Any = None
        self._last_sent: dict | None = None
        self._last_sent_at = 0.0
        self._next_discovery = 0.0
        # Ports that didn't answer like WLED. Not probed again (opening a port can reset other boards)
        # until they are unplugged or the user asks to reconnect. Busy ports are retried.
        self._rejected: set[str] = set()
        # The serial port WLED was last attached on gets a few probes before it is rejected: a rebooting WLED
        # may miss one. Forgotten when the port disappears, as another board may get its name.
        self._last_serial = ""
        self._last_serial_misses = 0
        self._hid_skipped = ""
        self._status_lock = threading.Lock()
        self._status = {"connected": False, "description": "", "error": "", "hint": "", "transport": "",
                        "web_url": None}

    @property
    def status(self) -> dict:
        with self._status_lock:
            return dict(self._status)

    def _set_status(self, **values: Any) -> None:
        with self._status_lock:
            changed = any(self._status.get(k) != v for k, v in values.items())
            self._status.update(values)
        if changed and self._on_change:
            self._on_change()

    def wake(self) -> None:
        self._wake.set()

    def reconnect(self) -> None:
        self._reconnect = True
        self.wake()

    def update_settings(self, settings: dict) -> None:
        keys = ("transport", "serial_port", "hosts")
        connection_changed = any(self.settings.get(k) != settings.get(k) for k in keys)
        self.settings = settings
        if connection_changed:
            self.reconnect()
        else:
            self._last_sent = None
            self.wake()

    def stop(self, timeout: float = 5.0) -> None:
        self._quit = True
        self.wake()
        if self.is_alive():
            self.join(timeout)

    def run(self) -> None:
        while not self._quit:
            self._wake.clear()
            try:
                self._step()
            except Exception:  # noqa: BLE001 - keep the worker alive whatever happens
                log.exception("Device worker error")
            self._wake.wait(1.0)
        self._turn_off()
        if self._transport is not None:
            self._transport.close()

    def _step(self) -> None:
        if self._reconnect:
            self._reconnect = False
            self._rejected.clear()
            self._last_serial_misses = 0
            # The new settings may point to another device; the old one would keep showing the last state.
            self._turn_off()
            self._disconnect("")
            self._next_discovery = 0.0
        if self._transport is None:
            if time.monotonic() < self._next_discovery:
                return
            self._discover()
            if self._transport is None:
                self._next_discovery = time.monotonic() + RETRY_SECONDS
                return
        target = self._get_target()
        now = time.monotonic()
        periodic = now - self._last_sent_at >= RESEND_SECONDS
        if target == self._last_sent and not periodic:
            return
        try:
            if periodic:
                self._transport.ping()
            self._transport.send(target)
        except DeviceBusy as e:
            log.debug("%s; sending again", e)
            return
        except DeviceError as e:
            log.warning("Lost the LED device: %s", e)
            self._disconnect(str(e), e.hint)
            self._next_discovery = time.monotonic() + 2.0
            return
        self._last_sent, self._last_sent_at = target, now

    def _discover(self) -> None:
        mode = self.settings.get("transport", "auto")
        errors: list[str] = []
        hints: list[str] = []
        no_hid_board = False
        if mode in ("auto", "hid"):
            # Checked first: cheap, and the board is identified by its USB strings without probing.
            try:
                devices = self._list_hid()
                no_hid_board = not devices
            except DeviceError as e:
                devices = []
                if mode == "hid":
                    errors.append(str(e))
                    hints.append(e.hint)
                elif str(e) != self._hid_skipped:
                    # Optional in auto mode (e.g. hidapi missing): WLED users don't need it.
                    log.debug("Skipping USB HID: %s", e)
                self._hid_skipped = str(e)
            if mode == "hid" and not devices and not errors:
                errors.append("no USB HID board (Digispark or Beetle) found")
            for device in devices:
                transport = HidTransport(device["path"])
                try:
                    transport.connect()
                except DeviceError as e:
                    errors.append(str(e))
                    hints.append(e.hint)
                    continue
                self._attach(transport)
                return
        if mode in ("auto", "serial"):
            fixed = (self.settings.get("serial_port") or "").strip()
            if fixed:
                ports = [fixed]
            else:
                found = [p for p in self._list_ports() if p.get("chip")]
                present = {p["device"] for p in found}
                self._rejected &= present
                if self._last_serial not in present:
                    self._last_serial, self._last_serial_misses = "", 0
                ports = [d for d in sorted(present) if d not in self._rejected]
                if mode == "serial" and not ports:
                    errors.append("no USB serial WLED device found")
            for port in ports:
                transport = SerialTransport(port)
                try:
                    transport.connect()
                except NotWledError as e:
                    errors.append(str(e))
                    if not fixed and not self._keep_probing(port):
                        self._rejected.add(port)
                    continue
                except DeviceError as e:
                    errors.append(str(e))  # busy (e.g. a serial monitor) or gone: try again later
                    continue
                self._attach(transport)
                return
        if mode in ("auto", "http"):
            for host in self.settings.get("hosts") or []:
                transport = HttpTransport(host)
                if transport.off_wled_ap():
                    errors.append(f"{transport.host}: skipped, not connected to the WLED-AP Wi-Fi")
                    continue
                try:
                    transport.connect()
                except DeviceError as e:
                    errors.append(str(e))
                    continue
                self._attach(transport)
                return
        # Digistump's Windows driver hides the board from hidapi. In auto mode only worth a hint when there
        # was nothing else to try.
        if no_hid_board and sys.platform == "win32" and (mode == "hid" or not errors):
            hints.append(HID_DRIVER_HINT)
        error = "; ".join(errors[-3:]) or "no LED device found"
        if self.status["error"] != error:
            log.info("LED device not found: %s", error)
        self._set_status(connected=False, description="", error=error, hint=next(filter(None, hints), ""),
                         transport="", web_url=None)

    def _keep_probing(self, port: str) -> bool:
        """After a probe without WLED's answer: True for WLED's last port until it has missed a few."""
        if port != self._last_serial:
            return False
        self._last_serial_misses += 1
        return self._last_serial_misses < LAST_SERIAL_PROBES

    def _attach(self, transport: Any) -> None:
        log.info("Connected to %s", transport.description)
        self._transport = transport
        if transport.kind == "serial":
            self._last_serial, self._last_serial_misses = transport.port, 0
        self._last_sent, self._last_sent_at = None, time.monotonic()
        self._set_status(connected=True, description=transport.description, error="", hint="",
                         transport=transport.kind, web_url=transport.web_url)

    def _turn_off(self) -> None:
        """Best effort: the device may be gone. HTTP gives up after its 2 s timeout."""
        if self._transport is not None:
            with contextlib.suppress(DeviceError):
                self._transport.send(OFF)

    def _disconnect(self, error: str, hint: str = "") -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        self._last_sent = None
        self._set_status(connected=False, description="", error=error, hint=hint, transport="", web_url=None)
