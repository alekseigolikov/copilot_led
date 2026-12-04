"""Local HTTP endpoint for Copilot hooks: http://127.0.0.1:<port>/hook/<event>."""
from __future__ import annotations

import html
import io
import json
import logging
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from . import __version__
from .looks import LABELS

log = logging.getLogger(__name__)

# Whole hook payloads from other clients are mostly well under 1 MiB. Parsing JSON can take ~25 times
# the body size (e.g. a body of empty lists), so this also caps the memory one request costs.
MAX_BODY = 8 * 1024 * 1024
MAX_CONNECTIONS = 32  # each one takes a thread
REQUEST_TIMEOUT = 10.0  # to receive a whole request, counted from when the server starts waiting for it
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


class Handlers:
    """Callbacks the server needs from the app."""

    def __init__(
        self,
        on_hook: Callable[[str, Any], None],
        set_state: Callable[[str, "str | None"], None],
        status: Callable[[], dict],
    ):
        self.on_hook = on_hook
        self.set_state = set_state
        self.status = status


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind the same port, so a second copy of the
    # app would silently share it. Without it, binding fails and we report "already running".
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, address: tuple[str, int], handlers: Handlers):
        self.handlers = handlers
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(address, _Handler)

    def process_request(self, request: Any, client_address: Any) -> None:
        # Close new connections at once while all slots are taken, rather than queue them up.
        if not self._slots.acquire(blocking=False):
            log.warning("Too many connections, closing the one from %s", client_address)
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Hook clients are short-lived processes that may drop the connection abruptly.
        error = sys.exc_info()[1]
        if isinstance(error, (ConnectionError, TimeoutError)):
            log.debug("Connection from %s dropped: %s", client_address, error)
        else:
            log.exception("Error handling a request from %s", client_address)


class _BodyError(Exception):
    pass


class _RequestReader(io.RawIOBase):
    """A connection's input: reads fail once the deadline for the current request has passed."""

    def __init__(self, sock: socket.socket, timeout: float):
        self._sock, self._timeout = sock, timeout
        self.deadline = 0.0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("request not received in time")
        self._sock.settimeout(min(remaining, self._timeout))
        try:
            return self._sock.recv_into(buffer)
        finally:
            self._sock.settimeout(self._timeout)


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    server_version = f"copilot-led/{__version__}"
    protocol_version = "HTTP/1.1"
    timeout = 15  # per socket operation; a whole request has REQUEST_TIMEOUT

    def setup(self) -> None:
        super().setup()
        self.rfile.close()
        self._reader = _RequestReader(self.connection, self.timeout)
        self.rfile = io.BufferedReader(self._reader)

    def handle_one_request(self) -> None:
        # Per-read socket timeouts alone would let a client that sends a byte now and then hold the thread.
        self._reader.deadline = time.monotonic() + REQUEST_TIMEOUT
        super().handle_one_request()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        log.debug("%s - %s", self.address_string(), format % args)

    # Helpers -----------------------------------------------------------------------------------

    def _send(self, code: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, data: Any) -> None:
        self._send(code, json.dumps(data).encode("utf-8"))

    def _allowed(self) -> bool:
        """Only local, non-browser clients: blocks web pages and DNS-rebinding attacks."""
        if self.headers.get("Origin") is not None:
            return False
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return True
        if host.startswith("["):
            name = host.split("]", 1)[0] + "]"
        else:
            name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        return name in LOCAL_HOSTS

    def _read_body(self) -> bytes:
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            body = bytearray()
            while True:
                size_line = self.rfile.readline(1024)
                if not size_line:
                    raise _BodyError("truncated chunked body")
                # int(..., 16) would also take "-1", "0x10" or "1_0"; a negative size reads until EOF.
                # Any number of digits (zero padding is allowed): a huge size fails the MAX_BODY check.
                size_text = size_line.split(b";")[0].strip()
                if not re.fullmatch(rb"[0-9A-Fa-f]+", size_text):
                    raise _BodyError("invalid chunk size")
                size = int(size_text, 16)
                if size == 0:
                    for _ in range(32):  # trailer fields are ignored: allow a few short lines
                        if self.rfile.readline(1024) in (b"\r\n", b"\n", b""):
                            return bytes(body)
                    raise _BodyError("too many trailer lines")
                if len(body) + size > MAX_BODY:
                    raise _BodyError("body too large")
                chunk = self.rfile.read(size)
                self.rfile.readline(1024)
                if len(chunk) < size:
                    raise _BodyError("truncated chunked body")
                body += chunk
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise _BodyError("body too large")
        body = self.rfile.read(length) if length > 0 else b""
        if len(body) < length:
            raise _BodyError("truncated body")
        return body

    def _payload(self) -> tuple[bool, Any]:
        """(ok, parsed JSON). An empty body is an empty object."""
        try:
            body = self._read_body()
        except (_BodyError, ValueError, OSError) as e:
            log.debug("Bad request body: %s", e)
            self.close_connection = True
            return False, None
        if not body.strip():
            return True, {}
        try:
            return True, json.loads(body.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError, RecursionError) as e:  # RecursionError: nested too deeply
            log.debug("Invalid JSON body: %s", e)
            return False, None

    # Routes ------------------------------------------------------------------------------------

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        if not self._allowed():
            self.close_connection = True
            self._json(403, {"error": "forbidden"})
            return
        path = urlsplit(self.path).path.rstrip("/")
        if path == "/hook" or path.startswith("/hook/"):
            ok, payload = self._payload()
            if ok:
                event = unquote(path[len("/hook/"):]) if path.startswith("/hook/") else ""
                try:
                    self.server.handlers.on_hook(event, payload)
                except Exception:  # noqa: BLE001 - hooks must always get a 200
                    log.exception("Failed to handle hook event %r", event)
            # Always succeed: the hook must never disturb Copilot.
            self._json(200, {})
        elif path == "/state":
            ok, payload = self._payload()
            if not ok or not isinstance(payload, dict):
                self._json(400, {"error": "expected a JSON object"})
                return
            state, session = payload.get("state"), payload.get("session")
            try:
                self.server.handlers.set_state(str(state), str(session) if session else None)
            except ValueError as e:
                self._json(400, {"error": str(e)})
                return
            self._json(200, self.server.handlers.status())
        else:
            self._payload()
            self._json(404, {"error": "not found"})

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if not self._allowed():
            self.close_connection = True
            self._json(403, {"error": "forbidden"})
            return
        path = urlsplit(self.path).path
        if path == "/status":
            self._json(200, self.server.handlers.status())
        elif path in ("/", "/index.html"):
            self._send(200, render_page(self.server.handlers.status()).encode("utf-8"),
                       "text/html; charset=utf-8")
        else:
            self._json(404, {"error": "not found"})

    do_HEAD = do_GET


def render_page(status: dict) -> str:
    e = html.escape
    device = status.get("device") or {}
    rows = "".join(
        f"<tr><td>{e(s['label'])}</td><td>{e(s['cwd'] or s['id'])}</td><td>{e(s['detail'])}</td>"
        f"<td>{int(s['state_age'])} s</td></tr>"
        for s in status.get("sessions", [])
    ) or '<tr><td colspan="4">No sessions</td></tr>'
    events = "".join(
        f"<tr><td>{int(ev['age'])} s ago</td><td>{e(ev['event'])}</td><td>{e(ev['result'])}</td>"
        f"<td>{e(ev['session'][:12])}</td></tr>"
        for ev in status.get("events", [])[:20]
    )
    display = status.get("display", status.get("state", "idle"))
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta http-equiv="refresh" content="2">
<title>Copilot Status LED</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2em;color:#222}}
table{{border-collapse:collapse;margin-bottom:1.5em}}
td,th{{border:1px solid #ccc;padding:4px 10px;text-align:left}}
.state{{font-size:1.6em;font-weight:600}}
</style></head><body>
<div class="state">Copilot: {e(LABELS.get(display, display))}</div>
<p>Device: {e(device.get('description') or 'not connected')}
{('(' + e(device['error']) + ')') if device.get('error') else ''}</p>
<h3>Sessions</h3>
<table><tr><th>State</th><th>Folder</th><th>Detail</th><th>For</th></tr>{rows}</table>
<h3>Recent events</h3>
<table><tr><th>When</th><th>Event</th><th>Result</th><th>Session</th></tr>{events}</table>
<p><small>copilot-led {e(__version__)}</small></p>
</body></html>"""


class HookServer:
    def __init__(self, port: int, handlers: Handlers, host: str = "127.0.0.1"):
        # Raises OSError if the port is taken (usually: the app is already running).
        self._httpd = _Server((host, port), handlers)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="hook-server", daemon=True)

    def start(self) -> "HookServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
