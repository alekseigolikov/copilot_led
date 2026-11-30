import json
import os
import select
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from copilot_status_led.looks import OFF
from copilot_status_led.wled import DeviceError, DeviceWorker, HttpTransport, SerialTransport


class _WledHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/json/info" and self.server.is_wled:
            self._reply(200, {"ver": "0.16.0", "name": "Ring"})
        else:
            self._reply(404, {})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.states.append(json.loads(body))
        self._reply(200, {"success": True})


@pytest.fixture
def http_wled():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _WledHandler)
    server.states, server.is_wled = [], True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.host = f"127.0.0.1:{server.server_address[1]}"
    yield server
    server.shutdown()
    server.server_close()


class SerialWled(threading.Thread):
    """A pseudo-terminal that answers like WLED: "v" -> version line, JSON objects -> recorded."""

    def __init__(self):
        super().__init__(daemon=True)
        import pty
        import tty

        self.master, self._slave = pty.openpty()
        tty.setraw(self._slave)
        self.path = os.ttyname(self._slave)
        self.states = []
        self._halt = threading.Event()

    def run(self):
        buffer = b""
        while not self._halt.is_set():
            if not select.select([self.master], [], [], 0.05)[0]:
                continue
            buffer += os.read(self.master, 1024)
            while buffer:
                if buffer.startswith(b"v"):
                    os.write(self.master, b"WLED 2508020\r\n")
                    buffer = buffer[1:]
                elif buffer.startswith(b"{"):
                    if b"\n" not in buffer:
                        break
                    line, buffer = buffer.split(b"\n", 1)
                    self.states.append(json.loads(line))
                else:
                    buffer = buffer[1:]

    def close(self):
        self._halt.set()
        self.join(2)
        os.close(self.master)
        os.close(self._slave)


@pytest.fixture
def serial_wled():
    if sys.platform == "win32":
        pytest.skip("needs a pseudo-terminal")
    device = SerialWled()
    device.start()
    yield device
    device.close()


def test_http_transport(http_wled):
    transport = HttpTransport(f"http://{http_wled.host}/")
    assert transport.connect() == f"Ring 0.16.0 at {http_wled.host} (Wi-Fi)"
    transport.send({"on": True, "bri": 10})
    assert http_wled.states == [{"on": True, "bri": 10}]


def test_http_transport_rejects_other_servers(http_wled):
    http_wled.is_wled = False
    with pytest.raises(DeviceError):
        HttpTransport(http_wled.host).connect()


def test_serial_transport(serial_wled, wait_for):
    transport = SerialTransport(serial_wled.path)
    assert transport.connect(boot_wait=2) == f"WLED 2508020 on {serial_wled.path} (USB)"
    transport.send({"on": True, "seg": [{"fx": 47}]})
    transport.ping()
    transport.close()
    assert wait_for(lambda: serial_wled.states == [{"on": True, "seg": [{"fx": 47}]}])


def test_worker_follows_target_over_wifi(http_wled, wait_for):
    target = {"on": True, "bri": 1}
    worker = DeviceWorker(lambda: target, {"transport": "http", "hosts": ["127.0.0.1:9", http_wled.host]})
    worker.start()
    try:
        assert wait_for(lambda: http_wled.states[-1:] == [{"on": True, "bri": 1}])
        assert worker.status["connected"] and worker.status["web_url"] == f"http://{http_wled.host}/"
        target = {"on": True, "bri": 2}
        worker.wake()
        assert wait_for(lambda: http_wled.states[-1:] == [{"on": True, "bri": 2}])
    finally:
        worker.stop()
    assert http_wled.states[-1] == OFF


def test_worker_finds_usb_device(serial_wled, wait_for):
    ports = [{"device": "/dev/not-wled", "chip": ""}, {"device": serial_wled.path, "chip": "CH340"}]
    worker = DeviceWorker(lambda: {"on": True}, {"transport": "auto", "hosts": []}, list_ports_fn=lambda: ports)
    worker.start()
    try:
        assert wait_for(lambda: serial_wled.states[-1:] == [{"on": True}])
        assert worker.status["transport"] == "serial"
    finally:
        worker.stop()
    assert wait_for(lambda: serial_wled.states[-1] == OFF)
