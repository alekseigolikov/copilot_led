import ipaddress
import json
import os
import select
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from copilot_led import wled
from copilot_led.looks import OFF, wled_state
from copilot_led.wled import (HID_DRIVER_HINT, DeviceError, DeviceWorker, HidTransport, HttpTransport,
                                     NotWledError, SerialTransport, hid_report, list_hid_devices)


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


@pytest.fixture
def serial_boards(monkeypatch):
    """Fakes probing serial ports: set answers[port] to "wled", "silent" (another board) or "busy".

    Returns (answers, probed), probed listing the ports in the order they were probed."""
    answers, probed = {}, []

    def connect(self, boot_wait=6.0):
        probed.append(self.port)
        if answers[self.port] == "silent":
            raise NotWledError(f"{self.port}: no answer from WLED")
        if answers[self.port] == "busy":
            raise DeviceError(f"{self.port}: Access is denied")
        return self.description

    monkeypatch.setattr(SerialTransport, "connect", connect)
    return answers, probed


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
    worker = DeviceWorker(lambda: {"on": True}, {"transport": "auto", "hosts": []},
                          list_ports_fn=lambda: ports, list_hid_fn=lambda: [])
    worker.start()
    try:
        assert wait_for(lambda: serial_wled.states[-1:] == [{"on": True}])
        assert worker.status["transport"] == "serial"
    finally:
        worker.stop()
    assert wait_for(lambda: serial_wled.states[-1] == OFF)


@pytest.mark.parametrize("local, on_ap", [(None, False), ("10.20.30.40", False), ("4.3.2.7", True)])
def test_wled_ap_is_probed_only_from_its_wifi(monkeypatch, local, on_ap):
    # 4.3.2.1 is a public address: from an office network the probe would go out to the internet.
    probed = []

    def connect(self):
        probed.append(self.host)
        raise DeviceError(f"{self.host}: timed out")

    monkeypatch.setattr(HttpTransport, "connect", connect)
    monkeypatch.setattr(wled, "_local_address", lambda address: local)
    worker = DeviceWorker(lambda: OFF, {"transport": "http",
                                        "hosts": ["copilot-led.local", "4.3.2.1", "http://4.3.2.1:80/", "[::1]:80"]})
    worker._discover()
    assert probed == (["copilot-led.local", "4.3.2.1", "4.3.2.1:80", "[::1]:80"] if on_ap
                      else ["copilot-led.local", "[::1]:80"])
    assert ("4.3.2.1: skipped, not connected to the WLED-AP Wi-Fi" in worker.status["error"]) != on_ap


@pytest.mark.parametrize("then", ["update", "quit"])
def test_wled_ap_is_left_alone_after_leaving_its_wifi(monkeypatch, http_wled, wait_for, then):
    # 127.0.0.0/24 stands in for WLED-AP's 4.3.2.0/24: from another Wi-Fi, 4.3.2.1 is on the internet.
    local, target = "127.0.0.9", {"on": True}
    monkeypatch.setattr(wled, "WLED_AP_NETWORK", ipaddress.ip_network("127.0.0.0/24"))
    monkeypatch.setattr(wled, "_local_address", lambda address: local)
    worker = DeviceWorker(lambda: target, {"transport": "http", "hosts": [http_wled.host]})
    worker.start()
    try:
        assert wait_for(lambda: http_wled.states == [{"on": True}])
        local = "10.20.30.40"  # e.g. the laptop joined the office Wi-Fi
        if then == "update":
            target = {"on": True, "bri": 5}
            worker.wake()
            assert wait_for(lambda: "not connected to the WLED-AP Wi-Fi" in worker.status["error"])
            assert not worker.status["connected"]
    finally:
        worker.stop()  # turns the ring off if still connected
    assert http_wled.states == [{"on": True}]


def test_only_ports_without_wled_are_not_probed_again(serial_boards):
    answers, probed = serial_boards
    answers.update({"/dev/ttyUSB0": "silent", "/dev/ttyUSB1": "busy", "/dev/ttyUSB2": "wled"})
    ports = [{"device": name, "chip": "CH340"} for name in answers]
    worker = DeviceWorker(lambda: OFF, {"transport": "serial"}, list_ports_fn=lambda: ports)
    worker._discover()
    assert probed == list(answers) and worker.status["transport"] == "serial"
    worker._disconnect("/dev/ttyUSB2: WLED stopped answering")
    answers["/dev/ttyUSB2"] = "silent"  # rebooting, or another board got the port's name
    probed.clear()
    for _ in range(wled.LAST_SERIAL_PROBES + 1):
        worker._discover()
    # WLED's last port gets a few probes; the busy one is always retried.
    assert probed == ["/dev/ttyUSB1", "/dev/ttyUSB2"] * wled.LAST_SERIAL_PROBES + ["/dev/ttyUSB1"]


def test_last_wled_port_is_forgotten_when_it_disappears(serial_boards):
    answers, probed = serial_boards
    answers["COM3"] = "wled"
    ports = [{"device": "COM3", "chip": "CH340"}]
    worker = DeviceWorker(lambda: OFF, {"transport": "serial"}, list_ports_fn=lambda: ports)
    worker._discover()
    worker._disconnect("COM3: WLED stopped answering")
    ports.clear()  # unplugged
    worker._discover()
    ports.append({"device": "COM3", "chip": "CP210x"})  # another board got the name
    answers["COM3"] = "silent"
    probed.clear()
    worker._discover()
    worker._discover()
    assert probed == ["COM3"]


def test_missed_probes_start_over_when_wled_answers_or_on_reconnect(serial_boards):
    answers, probed = serial_boards
    worker = DeviceWorker(lambda: OFF, {"transport": "serial"},
                          list_ports_fn=lambda: [{"device": "COM3", "chip": "CH340"}])
    tries = wled.LAST_SERIAL_PROBES

    def probes(answer, rounds=1):
        answers["COM3"] = answer
        probed.clear()
        for _ in range(rounds):
            worker._disconnect("")
            worker._discover()
        return len(probed)

    assert probes("wled") == 1
    assert probes("silent", tries - 1) == tries - 1  # rebooting
    assert probes("wled") == 1 and worker.status["connected"]
    assert probes("silent", tries + 1) == tries
    probed.clear()
    worker.reconnect()  # e.g. "Reconnect LED"
    worker._step()
    for _ in range(tries):
        worker._discover()
    assert len(probed) == tries


def test_reconnecting_turns_the_old_device_off(http_wled):
    # E.g. another WLED in the settings: the old ring would keep showing the last state.
    worker = DeviceWorker(lambda: {"on": True}, {"transport": "http", "hosts": [http_wled.host]})
    worker._step()
    worker.update_settings({"transport": "http", "hosts": []})
    worker._step()
    assert http_wled.states == [{"on": True}, OFF] and not worker.status["connected"]


def test_busy_wled_gets_the_state_again():
    class BusyPort:
        def __init__(self):
            self.reply, self.written = b"", []

        def reset_input_buffer(self):
            self.reply = b""

        def write(self, data):
            self.written.append(data)
            if len(self.written) <= 2:  # busy twice, then takes the state
                self.reply = b'{"error":9}'

        def flush(self):
            pass

        def read(self, size):
            time.sleep(0.01)
            reply, self.reply = self.reply, b""
            return reply

        def close(self):
            pass

    transport = SerialTransport("COM3")
    transport._serial = port = BusyPort()
    worker = DeviceWorker(lambda: {"on": True}, {"transport": "serial"})
    worker._attach(transport)
    for _ in range(3):
        worker._step()
    assert port.written == [b'{"on":true}\n'] * 3 and worker.status["connected"]


@pytest.mark.parametrize("state, report", [
    ("working", [1, 4, 0, 80, 255, 120, 160, 0]),  # spinner
    ("attention", [1, 3, 255, 100, 0, 120, 200, 0]),  # breathe
    ("error", [1, 2, 255, 0, 0, 120, 200, 0]),  # blink
    ("done", [1, 1, 0, 255, 40, 120, 128, 0]),  # solid
    ("idle", [1, 1, 20, 20, 40, 10, 128, 0]),
    ("off", [1, 0, 0, 0, 0, 0, 0, 0]),
])
def test_hid_report_for_every_look(state, report):
    assert list(hid_report(wled_state(state, {"brightness": 120, "idle": "dim"}))) == report


def test_hid_report_for_custom_looks():
    working = wled_state("working", {"looks": {"working": {"fx": 9, "color": [1, 2, 3]}}})
    assert list(hid_report(working)) == [1, 1, 1, 2, 3, 120, 160, 0]  # effects the board lacks: solid
    assert list(hid_report({**working, "bri": 0})) == [1, 0, 0, 0, 0, 0, 0, 0]


@pytest.mark.parametrize("style, status, description", [
    # Report ID first, so "CS" at index 1, as hidapi returns it.
    ("hidapi", bytes([0, 0x43, 0x53, 1, 0, 1, 12, 0, 0]), "USB HID (fw 0.1, 12 LEDs)"),
    ("hid", bytes([0x43, 0x53, 1, 1, 2, 8, 0, 0]), "USB HID (fw 1.2, 8 LEDs)"),
])
def test_hid_transport(fake_hid, style, status, description):
    hid = fake_hid(style)
    hid.add_board(b"dev1", status)
    transport = HidTransport(b"dev1")
    assert transport.connect() == description
    transport.send(wled_state("error", {}))
    transport.ping()
    assert hid.sent == [bytes([0, 1, 2, 255, 0, 0, 120, 200, 0])]
    assert (len(hid.opened), hid.handles) == (3, 0)  # opened and closed for each operation
    hid.boards.clear()
    with pytest.raises(DeviceError, match="dev1"):
        transport.send(OFF)


@pytest.mark.parametrize("status, message", [
    (b"\x00XY\x01\x00\x01\x0c\x00\x00", "unexpected status report 00 58 59"),
    (b"\x00CS\x02\x00\x01\x0c\x00\x00", "firmware protocol 2 is not supported"),
])
def test_hid_transport_rejects_other_firmware(fake_hid, status, message):
    fake_hid().add_board(b"dev1", status)
    with pytest.raises(DeviceError, match=message):
        HidTransport(b"dev1").connect()


def test_hid_permission_error_explains_the_udev_rule(fake_hid, monkeypatch, wait_for):
    monkeypatch.setattr(sys, "platform", "linux")
    hid = fake_hid()
    hid.add_board(b"/dev/hidraw7")
    hid.open_error = "Failed to open a device with path '/dev/hidraw7': Permission denied"
    worker = DeviceWorker(lambda: OFF, {"transport": "hid"})
    worker.start()
    try:
        assert wait_for(lambda: worker.status["hint"] == "no USB permission: install the udev rule")
        assert "Install the udev rule Device/Digispark/99-copilot-led.rules" in worker.status["error"]
    finally:
        worker.stop()


INSTALL_HIDAPI = "pipx inject copilot-led hidapi, or pip install hidapi"


@pytest.mark.parametrize("mode, style, platform, hosts, error, hint", [
    # only another V-USB device is plugged in
    ("hid", "hidapi", "linux", [], "no USB HID board (Digispark or Beetle) found", ""),
    ("hid", "hidapi", "win32", [], "no USB HID board (Digispark or Beetle) found", HID_DRIVER_HINT),
    ("hid", None, "linux", [], f"USB HID needs the hidapi package: {INSTALL_HIDAPI}",
     f"install hidapi: {INSTALL_HIDAPI}"),
    ("auto", None, "linux", [], "no LED device found", ""),  # WLED users don't need hidapi
    ("auto", "hidapi", "win32", [], "no LED device found", HID_DRIVER_HINT),
    ("auto", "hidapi", "win32", ["127.0.0.1:9"], "127.0.0.1:9: ", ""),  # a WLED user's ring is off
])
def test_without_a_hid_board(fake_hid, monkeypatch, wait_for, mode, style, platform, hosts, error, hint):
    monkeypatch.setattr(wled, "sys", SimpleNamespace(platform=platform))  # not sys itself: ssl would load Windows certs
    fake_hid(style)
    worker = DeviceWorker(lambda: OFF, {"transport": mode, "hosts": hosts}, list_ports_fn=lambda: [])
    worker.start()
    try:
        assert wait_for(lambda: worker.status["error"].startswith(error) and worker.status["hint"] == hint)
        assert not worker.status["connected"]
    finally:
        worker.stop()


def test_auto_mode_prefers_a_hid_board(fake_hid, http_wled, wait_for):
    hid = fake_hid()
    hid.add_board(b"dev2")
    hid.add_board(b"dev1")
    assert [d["name"] for d in list_hid_devices()] == ["dev1", "dev2"]
    worker = DeviceWorker(lambda: wled_state("working", {}), {"transport": "auto", "hosts": [http_wled.host]},
                          list_ports_fn=lambda: [])
    worker.start()
    try:
        assert wait_for(lambda: hid.sent[-1:] == [bytes([0, 1, 4, 0, 80, 255, 120, 160, 0])])
        assert worker.status["transport"] == "hid"
        assert worker.status["description"] == "USB HID (fw 0.1, 12 LEDs)"
    finally:
        worker.stop()
    assert hid.sent[-1] == bytes([0, 1, 0, 0, 0, 0, 0, 0, 0])
    assert set(hid.opened) == {b"dev1"} and http_wled.states == []


@pytest.mark.parametrize("style", ["hidapi", None])
def test_auto_mode_falls_back_without_a_hid_board(fake_hid, http_wled, wait_for, style):
    fake_hid(style)
    worker = DeviceWorker(lambda: {"on": True}, {"transport": "auto", "hosts": [http_wled.host]},
                          list_ports_fn=lambda: [])
    worker.start()
    try:
        assert wait_for(lambda: http_wled.states[-1:] == [{"on": True}])
        assert worker.status["transport"] == "http"
    finally:
        worker.stop()
