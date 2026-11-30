"""Talking to the WLED board: JSON API over Wi-Fi (HTTP) or the same JSON over USB serial."""
from __future__ import annotations

import http.client
import json
import logging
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


class DeviceError(Exception):
    pass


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

    def _request(self, path: str, data: bytes | None = None) -> bytes:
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
            raise DeviceError(f"{self.port}: no answer from WLED")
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
        log.warning("WLED on %s reported a busy JSON buffer; will resend later", self.port)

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


class DeviceWorker(threading.Thread):
    """Keeps the LED ring in sync with get_target(), (re)connecting as needed."""

    def __init__(self, get_target: Callable[[], dict], settings: dict,
                 on_change: Callable[[], None] | None = None,
                 list_ports_fn: Callable[[], list] = list_serial_ports):
        super().__init__(name="wled-device", daemon=True)
        self.settings = settings
        self._get_target = get_target
        self._on_change = on_change
        self._list_ports = list_ports_fn
        self._wake = threading.Event()
        self._quit = False
        self._reconnect = False
        self._transport: Any = None
        self._last_sent: dict | None = None
        self._last_sent_at = 0.0
        self._next_discovery = 0.0
        # Ports that didn't answer like WLED. Not probed again (opening a port can reset other boards)
        # until they are unplugged or the user asks to reconnect.
        self._rejected: set[str] = set()
        self._status_lock = threading.Lock()
        self._status = {"connected": False, "description": "", "error": "", "transport": "", "web_url": None}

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
        if self._transport is not None:
            try:
                self._transport.send(OFF)
            except DeviceError:
                pass
            self._transport.close()

    def _step(self) -> None:
        if self._reconnect:
            self._reconnect = False
            self._rejected.clear()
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
        except DeviceError as e:
            log.warning("Lost the LED device: %s", e)
            self._disconnect(str(e))
            self._next_discovery = time.monotonic() + 2.0
            return
        self._last_sent, self._last_sent_at = target, now

    def _discover(self) -> None:
        mode = self.settings.get("transport", "auto")
        errors: list[str] = []
        if mode in ("auto", "serial"):
            fixed = (self.settings.get("serial_port") or "").strip()
            if fixed:
                ports = [fixed]
            else:
                found = [p for p in self._list_ports() if p.get("chip")]
                present = {p["device"] for p in found}
                self._rejected &= present
                ports = [d for d in sorted(present) if d not in self._rejected]
                if mode == "serial" and not ports:
                    errors.append("no USB serial WLED device found")
            for port in ports:
                transport = SerialTransport(port)
                try:
                    transport.connect()
                except DeviceError as e:
                    errors.append(str(e))
                    if not fixed:
                        self._rejected.add(port)
                    continue
                self._attach(transport)
                return
        if mode in ("auto", "http"):
            for host in self.settings.get("hosts") or []:
                transport = HttpTransport(host)
                try:
                    transport.connect()
                except DeviceError as e:
                    errors.append(str(e))
                    continue
                self._attach(transport)
                return
        error = "; ".join(errors[-3:]) or "no WLED device found"
        if self.status["error"] != error:
            log.info("WLED not found: %s", error)
        self._set_status(connected=False, description="", error=error, transport="", web_url=None)

    def _attach(self, transport: Any) -> None:
        log.info("Connected to %s", transport.description)
        self._transport = transport
        self._last_sent, self._last_sent_at = None, time.monotonic()
        self._set_status(connected=True, description=transport.description, error="",
                         transport=transport.kind, web_url=transport.web_url)

    def _disconnect(self, error: str) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        self._last_sent = None
        self._set_status(connected=False, description="", error=error, transport="", web_url=None)
