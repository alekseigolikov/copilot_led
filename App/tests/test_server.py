import http.client
import json
import select
import socket
import time
import tracemalloc

import pytest

from copilot_led.server import Handlers, HookServer

CHUNKED = b"POST /hook/agentStop HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n\r\n"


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


def test_chunk_sizes_may_be_zero_padded(app):
    body = b'{"sessionId": "s3"}'
    with socket.create_connection(("127.0.0.1", app["port"]), timeout=5) as sock:
        sock.sendall(b"POST /hook/sessionStart HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n\r\n"
                     + b"%010x\r\n" % len(body) + body + b"\r\n0000000000\r\n\r\n")
        assert sock.recv(1024).startswith(b"HTTP/1.1 200 ")
    assert app["hooks"] == [("sessionStart", {"sessionId": "s3"})]


def test_many_tiny_chunks_take_little_memory(app):
    payload = {"sessionId": "s3", "pad": "x" * 40_000}
    text = json.dumps(payload).encode()
    chunks = b"".join(b"2\r\n" + text[i:i + 2].ljust(2) + b"\r\n" for i in range(0, len(text), 2))
    tracemalloc.start()
    try:
        with socket.create_connection(("127.0.0.1", app["port"]), timeout=5) as sock:
            sock.sendall(CHUNKED + chunks + b"0\r\nX-Trailer: 1\r\n\r\n")
            assert sock.recv(1024).startswith(b"HTTP/1.1 200 ")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert app["hooks"] == [("agentStop", payload)]
    assert peak < 1_000_000  # a bytes object per chunk took 2.5 MB


@pytest.mark.parametrize("chunks", [b"6\r\n{}    \r\n6\r\n      \r\n0\r\n\r\n",
                                    b"2\r\n{}\r\n0\r\n" + b"X-Trailer: 1\r\n" * 100 + b"\r\n"],
                         ids=["body", "trailers"])
def test_chunked_body_over_the_limits_is_rejected(app, monkeypatch, chunks):
    monkeypatch.setattr("copilot_led.server.MAX_BODY", 10)
    with socket.create_connection(("127.0.0.1", app["port"]), timeout=5) as sock:
        sock.sendall(CHUNKED + chunks)
        assert sock.recv(1024).startswith(b"HTTP/1.1 200 ")
    assert app["hooks"] == []


@pytest.mark.parametrize("rest", [b"X-Slow: ", b"Content-Length: 99\r\n\r\n"], ids=["headers", "body"])
def test_slow_request_is_cut_off(app, monkeypatch, rest):
    monkeypatch.setattr("copilot_led.server.REQUEST_TIMEOUT", 0.3)
    with socket.create_connection(("127.0.0.1", app["port"]), timeout=5) as sock:
        sock.sendall(b"POST /hook/agentStop HTTP/1.1\r\nHost: 127.0.0.1\r\n" + rest)
        start = time.monotonic()
        try:  # a byte every 50 ms until the server answers or closes the connection
            while time.monotonic() - start < 3 and not select.select([sock], [], [], 0.05)[0]:
                sock.sendall(b"x")
        except ConnectionError:
            pass
        assert time.monotonic() - start < 1.5
    assert app["hooks"] == []


def test_connections_over_the_limit_are_closed_at_once(monkeypatch, wait_for):
    def posts():
        try:
            return request(hook_server.port, "POST", "/hook/agentStop", b"{}")[0] == 200
        except ConnectionError:
            return False

    monkeypatch.setattr("copilot_led.server.MAX_CONNECTIONS", 2)
    hook_server = HookServer(0, Handlers(lambda e, p: None, None, dict)).start()
    try:
        idle = [socket.create_connection(("127.0.0.1", hook_server.port), timeout=5) for _ in range(2)]
        with socket.create_connection(("127.0.0.1", hook_server.port), timeout=5) as extra:
            assert extra.recv(1) == b""
        for sock in idle:
            sock.close()
        assert wait_for(posts)  # the slots are free again
    finally:
        hook_server.stop()


@pytest.mark.parametrize("body", [b"{nope", b"[" * 100_000])  # the second one is too deep for the parser
def test_bad_json_still_returns_200(app, body):
    status, _ = request(app["port"], "POST", "/hook/agentStop", body)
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
