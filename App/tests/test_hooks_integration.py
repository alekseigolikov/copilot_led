"""Runs the real hook commands from the Copilot plugin against the app's server."""
import json
import re
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from copilot_status_led import DEFAULT_PORT
from copilot_status_led.server import Handlers, HookServer

HOOKS_FILE = Path(__file__).resolve().parents[2] / "Copilot" / "com.github.copilot" / "hooks" / "hooks.json"
SHELLS = {"bash": ["bash", "-c"], "powershell": ["pwsh", "-NoProfile", "-NonInteractive", "-Command"]}
# A hook payload with secrets, including allowlisted keys nested in objects and inside strings.
PAYLOAD = {
    "sessionId": "s1",
    "timestamp": 1700000000000,
    "toolArgs": {"command": "secret", "cwd": "/secret", "list": [{"sessionId": "secret", "agentId": "x"}, 1, None]},
    "cwd": "C:\\git\\проект \"q\"",
    "toolName": "ask_user",
    "agentId": "agent-1",
    "parentAgentId": "s1",
    "prompt": "secret \"reason\": \"secret\" {[",
    "toolResult": {"resultType": "success", "textResultForLlm": "secret \\ \"cwd\": \"/secret\"} ]"},
    "error": {"message": "secret", "name": "Error"},
    "errorContext": "model_call",
    "recoverable": True,
    "notification_type": "permission_prompt",
    "title": "secret",
    "message": "secret",
    "reason": {"secret": "secret"},
}
FORWARDED = {key: PAYLOAD[key] for key in ("sessionId", "timestamp", "cwd", "toolName", "agentId", "parentAgentId",
                                           "errorContext", "recoverable", "notification_type")}


def hook_entries():
    hooks = json.loads(HOOKS_FILE.read_text(encoding="utf-8"))["hooks"]
    return [(event, entry) for event, entries in hooks.items() for entry in entries]


def run_hook(shell, entry, payload, port):
    # The commands target the app's port; a test server on another port doesn't collide with a running app.
    command, count = re.subn(rf"\b{DEFAULT_PORT}\b", str(port), entry[shell])
    assert count, f"no port {DEFAULT_PORT} to replace in the {shell} command"
    if shutil.which(SHELLS[shell][0]) is None or (shell == "bash" and shutil.which("curl") is None):
        pytest.skip(f"{SHELLS[shell][0]} is not available")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")  # as Copilot sends it: raw UTF-8
    return subprocess.run([*SHELLS[shell], command], input=data, capture_output=True, timeout=entry["timeoutSec"])


@pytest.fixture
def app():
    events = []
    server = HookServer(0, Handlers(lambda e, p: events.append((e, p)), None, dict)).start()
    yield server.port, events
    server.stop()


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("event, entry", hook_entries(), ids=[e for e, _ in hook_entries()])
def test_hook_posts_only_the_fields_the_app_uses(app, shell, event, entry):
    port, received = app
    result = run_hook(shell, entry, PAYLOAD, port)
    # A failing preToolUse hook would deny the tool call, and any output is parsed by Copilot.
    assert (result.returncode, result.stdout) == (0, b"")
    assert received[-1] == (event, FORWARDED)


@pytest.mark.parametrize("shell", SHELLS)
def test_hook_is_silent_when_the_app_is_not_running(shell):
    event, entry = next(item for item in hook_entries() if item[0] == "preToolUse")
    with socket.socket() as closed:  # bound but not listening: connections are refused
        closed.bind(("127.0.0.1", 0))
        result = run_hook(shell, entry, {"sessionId": "s1", "toolName": "ask_user"}, closed.getsockname()[1])
    assert (result.returncode, result.stdout) == (0, b"")
