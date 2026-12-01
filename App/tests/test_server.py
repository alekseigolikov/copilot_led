import http.client
import json
import socket

import pytest

from copilot_status_led.server import Handlers, HookServer


@pytest.fixture
def app():
    calls = {"hooks": [], "states": []}

    def set_state(state, session):
        if state not in ("working", "clear"):
            raise ValueError(f"unknown state {state!r}")
        calls["states"].append((state, session))

    server = HookServer(0, Handlers(lambda e, p: calls["hooks"].append((e, p)), set_state,
                                    lambda: {"state": "idle", "sessions": [], "events": []}))
    server.start()
    calls["port"] = server.port
    yield calls
    server.stop()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response.status, data


def test_hook_events_are_delivered(app):
    status, body = request(app["port"], "POST", "/hook/agentStop", b'{"sessionId": "s1"}',
                           {"Content-Type": "application/json"})
    assert (status, json.loads(body)) == (200, {})
    assert app["hooks"] == [("agentStop", {"sessionId": "s1"})]


def test_chunked_body(app):
    conn = http.client.HTTPConnection("127.0.0.1", app["port"], timeout=5)
    conn.request("POST", "/hook/sessionStart", body=iter([b'{"sessionId":', b' "s2"}']),
                 encode_chunked=True)
    assert conn.getresponse().status == 200
    conn.close()
    assert app["hooks"] == [("sessionStart", {"sessionId": "s2"})]


def test_invalid_chunk_size_is_rejected_at_once(app):
    with socket.create_connection(("127.0.0.1", app["port"]), timeout=5) as sock:
        sock.sendall(b"POST /hook/agentStop HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n\r\n"
                     b"-1\r\n{}\r\n")
        assert sock.recv(1024).startswith(b"HTTP/1.1 200 ")  # before the client closes its side
    assert app["hooks"] == []


def test_bad_json_still_returns_200(app):
    status, _ = request(app["port"], "POST", "/hook/agentStop", b"{nope")
    assert status == 200
    assert app["hooks"] == []


@pytest.mark.parametrize("headers", [{"Origin": "https://example.com"}, {"Host": "evil.example:8787"}])
def test_browsers_and_rebinding_are_rejected(app, headers):
    status, _ = request(app["port"], "POST", "/hook/agentStop", b"{}", headers)
    assert status == 403
    assert app["hooks"] == []


def test_state_and_status(app):
    status, body = request(app["port"], "POST", "/state", b'{"state": "working"}')
    assert status == 200 and json.loads(body)["state"] == "idle"
    assert app["states"] == [("working", None)]
    status, _ = request(app["port"], "POST", "/state", b'{"state": "purple"}')
    assert status == 400
    status, body = request(app["port"], "GET", "/status")
    assert status == 200 and "sessions" in json.loads(body)
    status, body = request(app["port"], "GET", "/")
    assert status == 200 and b"Copilot: Idle" in body
