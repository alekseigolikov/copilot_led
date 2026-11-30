import sys
import time

import pytest


@pytest.fixture
def wait_for():
    def wait(predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    return wait


class FakeHid:
    """Stands in for hidapi's module: Digispark boards keyed by path that answer like the firmware.

    style "hidapi" works like cython-hidapi (hid.device(), lists, open errors via error()),
    "hid" like the ctypes-based "hid" package (hid.Device(path=...), bytes)."""

    def __init__(self, style="hidapi"):
        self.boards = {}  # path -> what get_feature_report returns
        self.sent = []  # feature reports written
        self.opened = []  # paths, one per open
        self.handles = 0  # currently open
        self.open_error = ""  # hidapi's message when opening fails
        self.last_error = ""
        if style == "hidapi":
            self.device = lambda: FakeHidHandle(self, list)
        else:
            self.Device = lambda path: FakeHidHandle(self, bytes, path)

    def add_board(self, path, status=bytes([0, 0x43, 0x53, 1, 0, 1, 12, 0, 0])):
        """status: report ID 0, "CS", protocol 1, firmware 0.1, 12 LEDs, effect, brightness."""
        self.boards[path] = status

    def enumerate(self, vid, pid):
        assert (vid, pid) == (0x16C0, 0x05DF)
        ours = {"manufacturer_string": "github.com/alekseigolikov", "product_string": "Copilot Status LED"}
        other = {"path": b"0-other", "manufacturer_string": "obdev.at", "product_string": "Some V-USB device"}
        return [other] + [{"path": path, **ours} for path in self.boards]


class FakeHidHandle:
    def __init__(self, bus, result_type, path=None):
        self.bus, self.result_type, self.path = bus, result_type, None
        if path is not None:
            self.open_path(path)

    def open_path(self, path):
        assert isinstance(path, bytes)
        if self.bus.open_error or path not in self.bus.boards:
            self.bus.last_error = self.bus.open_error or "No such device"
            raise OSError("open failed")
        self.path = path
        self.bus.opened.append(path)
        self.bus.handles += 1

    def error(self):
        return self.bus.last_error

    def send_feature_report(self, data):
        self.bus.sent.append(bytes(data))
        return len(data)

    def get_feature_report(self, report_id, size):
        assert report_id == 0
        return self.result_type(self.bus.boards[self.path][:size])

    def close(self):
        if self.path is not None:
            self.path = None
            self.bus.handles -= 1


@pytest.fixture
def fake_hid(monkeypatch):
    """fake_hid() replaces hidapi with a FakeHid and returns it; fake_hid(None) makes hidapi look uninstalled."""
    def install(style="hidapi"):
        hid = FakeHid(style) if style else None
        for name in ("hid", "hidraw"):  # hidraw: hidapi's Linux backend that the app prefers
            monkeypatch.setitem(sys.modules, name, hid)
        return hid

    return install
