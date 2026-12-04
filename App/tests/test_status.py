import json

import pytest

from copilot_led.status import ERROR_GRACE_SECONDS, Tracker, event_time


class Clock:
    def __init__(self):
        self.now = 1_700_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def tracker(clock):
    return Tracker(clock=clock)


def send(tracker, clock, event, sid="s1", at=0.0, **fields):
    """Hook payload as Copilot CLI sends it; `at` is the event time relative to the clock."""
    payload = {"sessionId": sid, "timestamp": int((clock.now + at) * 1000), "cwd": "/work/proj", **fields}
    return tracker.handle(event, payload)


def sub(tracker, clock, event, agent, parent="s1", at=0.0, **fields):
    """A Copilot CLI subagent's event: under its own id, with the id of the agent that started it."""
    return send(tracker, clock, event, sid=agent, at=at, agentId=agent, agentType="task", parentAgentId=parent,
                **fields)


def states(tracker):
    return {s["id"]: s["state"] for s in tracker.snapshot()["sessions"]}


def test_turn_lifecycle(tracker, clock):
    send(tracker, clock, "sessionStart", source="new")
    assert states(tracker) == {"s1": "idle"}
    send(tracker, clock, "userPromptSubmitted", at=1)
    assert tracker.overall() == "working"
    send(tracker, clock, "preToolUse", at=2, toolName="ask_user")
    assert tracker.overall() == "attention"
    send(tracker, clock, "postToolUse", at=3, toolName="ask_user")
    assert tracker.overall() == "working"
    send(tracker, clock, "notification", at=4, notification_type="permission_prompt", title="Permission needed")
    assert tracker.overall() == "attention"
    send(tracker, clock, "notification", at=5, notification_type="shell_completed")
    assert tracker.overall() == "attention"
    send(tracker, clock, "agentStop", at=6)
    assert tracker.overall() == "done"
    assert tracker.snapshot()["sessions"][0]["cwd"] == "/work/proj"


def test_most_urgent_session_wins(tracker, clock):
    send(tracker, clock, "userPromptSubmitted", sid="a")
    send(tracker, clock, "notification", sid="b", notification_type="elicitation_dialog")
    assert tracker.overall() == "attention"
    send(tracker, clock, "agentStop", sid="b", at=1)
    assert tracker.overall() == "working"


def test_question_waits_for_its_answer(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "preToolUse", at=1, toolName="ask_user")
    send(tracker, clock, "notification", at=2, notification_type="elicitation_dialog")
    # Tool calls made in parallel with the question, and subagents, don't answer it.
    send(tracker, clock, "postToolUse", at=3, toolName="bash")
    send(tracker, clock, "postToolUse", at=4, toolName="ask_user", agentId="sub-1")
    assert tracker.overall() == "attention"
    send(tracker, clock, "postToolUse", at=5, toolName="ask_user")
    assert tracker.overall() == "working"


def test_permission_prompt_waits_for_its_agent(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "notification", at=1, notification_type="permission_prompt")
    send(tracker, clock, "preToolUse", at=2, toolName="bash", agentId="sub-1")
    assert tracker.overall() == "attention"
    send(tracker, clock, "postToolUse", at=3, toolName="bash")
    assert tracker.overall() == "working"
    send(tracker, clock, "notification", at=4, notification_type="permission_prompt", agent_id="sub-1")
    send(tracker, clock, "postToolUse", at=5, toolName="view")
    assert tracker.overall() == "attention"
    send(tracker, clock, "postToolUseFailure", at=6, toolName="bash", agent_id="sub-1")
    assert tracker.overall() == "working"


def test_subagents_belong_to_the_main_agents_session(tracker, clock):
    # Permission prompts come under the main agent's id without saying which agent asked.
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "preToolUse", at=1, toolName="task")
    sub(tracker, clock, "userPromptSubmitted", "a", at=2)
    sub(tracker, clock, "preToolUse", "a", at=3, toolName="task")
    sub(tracker, clock, "userPromptSubmitted", "b", parent="a", at=4)
    send(tracker, clock, "notification", at=5, notification_type="permission_prompt")
    assert states(tracker) == {"s1": "attention"}
    sub(tracker, clock, "postToolUse", "b", parent="a", at=6, toolName="bash")  # the agents above b wait for it
    assert states(tracker) == {"s1": "working"}
    sub(tracker, clock, "agentStop", "b", parent="a", at=7)
    sub(tracker, clock, "postToolUse", "a", at=8, toolName="task")
    sub(tracker, clock, "agentStop", "a", at=9)
    assert states(tracker) == {"s1": "working"}
    send(tracker, clock, "postToolUse", at=10, toolName="task")
    send(tracker, clock, "agentStop", at=11)
    assert states(tracker) == {"s1": "done"}


def test_background_subagents_keep_the_session_working(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "preToolUse", at=1, toolName="task")
    send(tracker, clock, "postToolUse", at=1.1, toolName="task")  # in background mode the call returns at once
    send(tracker, clock, "agentStop", at=2)
    sub(tracker, clock, "userPromptSubmitted", "c", at=3)
    assert states(tracker) == {"s1": "working"}
    send(tracker, clock, "notification", at=4, notification_type="permission_prompt")
    assert states(tracker) == {"s1": "attention"}
    sub(tracker, clock, "postToolUse", "c", at=5, toolName="bash")
    sub(tracker, clock, "agentStop", "c", at=6)
    assert states(tracker) == {"s1": "done"}
    send(tracker, clock, "userPromptSubmitted", at=7)  # Copilot CLI resumes the main agent to report
    send(tracker, clock, "agentStop", at=8)
    assert states(tracker) == {"s1": "done"}


def test_each_wait_ends_with_its_own_answer(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "preToolUse", at=1, toolName="ask_user")
    send(tracker, clock, "notification", at=2, notification_type="permission_prompt", agent_id="sub-1")
    send(tracker, clock, "notification", at=3, notification_type="permission_prompt", agent_id="sub-2")
    send(tracker, clock, "postToolUse", at=4, toolName="ask_user")
    send(tracker, clock, "postToolUse", at=5, toolName="bash", agent_id="sub-1")
    assert tracker.overall() == "attention"
    send(tracker, clock, "postToolUse", at=6, toolName="bash", agent_id="sub-2")
    assert tracker.overall() == "working"


def test_late_events_of_one_agent_do_not_hide_anothers(tracker, clock):
    # Each hook runs as a process of its own, so events of different agents may arrive out of order.
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "preToolUse", at=1, toolName="ask_user")
    send(tracker, clock, "postToolUse", at=3, toolName="bash", agent_id="sub-1")
    send(tracker, clock, "postToolUse", at=2, toolName="ask_user")
    assert tracker.overall() == "working"
    send(tracker, clock, "postToolUse", at=5, toolName="bash", agent_id="sub-1")
    send(tracker, clock, "notification", at=4, notification_type="permission_prompt")
    assert tracker.overall() == "attention"
    send(tracker, clock, "postToolUse", at=7, toolName="bash")
    send(tracker, clock, "postToolUse", at=8, toolName="bash", agent_id="sub-1")
    # A prompt that arrives after all the agents that may have asked went on is over already.
    send(tracker, clock, "notification", at=6, notification_type="permission_prompt")
    assert tracker.overall() == "working"


def test_only_the_main_agents_errors_turn_red(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    sub(tracker, clock, "userPromptSubmitted", "a", at=1)
    # Copilot CLI sends nothing more for a subagent after its error; the agent that started it goes on.
    sub(tracker, clock, "errorOccurred", "a", at=2, recoverable=True, errorContext="model_call")
    send(tracker, clock, "preToolUse", at=3, toolName="ask_user")
    sub(tracker, clock, "userPromptSubmitted", "b", at=4)
    sub(tracker, clock, "errorOccurred", "b", at=5, recoverable=False, errorContext="tool_execution")
    clock.now += ERROR_GRACE_SECONDS
    tracker.expire()
    assert states(tracker) == {"s1": "attention"}
    send(tracker, clock, "postToolUse", at=6, toolName="ask_user")
    send(tracker, clock, "agentStop", at=7)
    assert states(tracker) == {"s1": "done"}
    send(tracker, clock, "userPromptSubmitted", at=8)
    send(tracker, clock, "errorOccurred", at=9, recoverable=True, errorContext="model_call")
    sub(tracker, clock, "userPromptSubmitted", "c", at=10)
    clock.now += ERROR_GRACE_SECONDS
    tracker.expire()
    assert states(tracker) == {"s1": "error"}


def test_your_next_prompt_ends_what_was_cancelled(tracker, clock):
    # Copilot CLI sends no event when you cancel (Esc) a permission prompt; the subagent that asked just stops.
    for sid, mode in (("sync", "sync"), ("bg", "background")):
        send(tracker, clock, "userPromptSubmitted", sid=sid)
        send(tracker, clock, "preToolUse", sid=sid, at=1, toolName="task")
        if mode == "background":
            send(tracker, clock, "postToolUse", sid=sid, at=1.1, toolName="task")
            send(tracker, clock, "agentStop", sid=sid, at=1.2)
        sub(tracker, clock, "userPromptSubmitted", f"{sid}-a", parent=sid, at=2)
        send(tracker, clock, "notification", sid=sid, at=3, notification_type="permission_prompt")
    assert states(tracker) == {"sync": "attention", "bg": "attention"}
    for sid in ("sync", "bg"):
        send(tracker, clock, "userPromptSubmitted", sid=sid, at=10)
        send(tracker, clock, "agentStop", sid=sid, at=11)
    assert states(tracker) == {"sync": "done", "bg": "done"}
    # A turn that ends while the main agent waits for a subagent was cancelled with the subagent.
    send(tracker, clock, "userPromptSubmitted", sid="stop")
    send(tracker, clock, "preToolUse", sid="stop", at=1, toolName="task")
    sub(tracker, clock, "userPromptSubmitted", "stop-a", parent="stop", at=2)
    send(tracker, clock, "agentStop", sid="stop", at=3)
    assert states(tracker)["stop"] == "done"


def test_subagents_without_a_parent_id_leave_no_session_behind(tracker, clock):
    # From a plugin that doesn't send parentAgentId: a subagent's events can't be told apart from a main agent's.
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "userPromptSubmitted", sid="a", at=1, agentId="a")
    assert states(tracker) == {"s1": "working", "a": "working"}
    send(tracker, clock, "errorOccurred", sid="a", at=2, agentId="a", recoverable=False, errorContext="model_call")
    send(tracker, clock, "postToolUse", sid="a", at=1.5, agentId="a", toolName="bash")
    assert states(tracker) == {"s1": "working"}


def test_late_events_do_not_override_newer_state(tracker, clock):
    send(tracker, clock, "agentStop", at=10)
    send(tracker, clock, "postToolUse", at=5, toolName="bash")
    assert tracker.overall() == "done"


def test_errors(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "errorOccurred", at=1, recoverable=False, errorContext="model_call",
         error={"message": "model failed", "name": "Error"})
    assert tracker.overall() == "error"
    assert tracker.snapshot()["sessions"][0]["detail"] == "Model error"


def test_keeps_no_text_from_hook_payloads(tracker, clock):
    secret = "secret text"
    send(tracker, clock, "userPromptSubmitted", prompt=secret)
    send(tracker, clock, "preToolUse", at=1, toolName="bash", toolArgs={"command": secret})
    send(tracker, clock, "notification", at=2, notification_type="permission_prompt", title=secret, message=secret)
    assert tracker.snapshot()["sessions"][0]["detail"] == "Copilot needs your permission"
    send(tracker, clock, "errorOccurred", at=3, recoverable=False, errorContext="tool_execution",
         error={"message": secret, "name": "Error", "stack": secret})
    snapshot = tracker.snapshot()
    assert snapshot["sessions"][0]["detail"] == "Tool error"
    assert secret not in json.dumps(snapshot)


def test_recoverable_error_turns_red_only_if_nothing_follows(tracker, clock):
    # Copilot CLI reports both an auto-retried 503 and a turn-ending 400 as recoverable.
    send(tracker, clock, "userPromptSubmitted", sid="retried")
    send(tracker, clock, "userPromptSubmitted", sid="failed")
    send(tracker, clock, "errorOccurred", sid="retried", at=1, recoverable=True, error={"message": "overloaded"})
    send(tracker, clock, "errorOccurred", sid="failed", at=1, recoverable=True, errorContext="model_call",
         error={"message": "bad request"})
    assert states(tracker) == {"retried": "working", "failed": "working"}
    clock.now += 2
    send(tracker, clock, "agentStop", sid="retried")
    clock.now += ERROR_GRACE_SECONDS
    tracker.expire()
    assert states(tracker) == {"retried": "done", "failed": "error"}
    assert tracker.snapshot()["sessions"][0]["detail"] == "Model error"


def test_short_error_ttl_still_shows_a_delayed_error(clock):
    tracker = Tracker(ttl_minutes={"error": 0.25}, clock=clock)
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "errorOccurred", recoverable=True, error={"message": "bad request"})
    clock.now += ERROR_GRACE_SECONDS
    tracker.expire()
    assert tracker.overall() == "error"
    clock.now += 16
    tracker.expire()
    assert tracker.overall() == "idle"


def test_repeated_recoverable_errors_do_not_extend_grace(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    send(tracker, clock, "errorOccurred", at=1, recoverable=True, error={"message": "retry 1"})
    clock.now += ERROR_GRACE_SECONDS - 1
    send(tracker, clock, "errorOccurred", at=1, recoverable=True, error={"message": "retry 2"})
    tracker.expire()
    assert tracker.overall() == "working"
    clock.now += 1
    tracker.expire()
    assert tracker.overall() == "error"


def test_session_end_reasons(tracker, clock):
    for sid in ("done", "quit", "failed"):
        send(tracker, clock, "userPromptSubmitted", sid=sid)
    send(tracker, clock, "sessionEnd", sid="done", at=1, reason="complete")
    send(tracker, clock, "sessionEnd", sid="quit", at=1, reason="user_exit")
    send(tracker, clock, "sessionEnd", sid="failed", at=1, reason="error")
    assert states(tracker) == {"done": "done", "failed": "error"}
    # Hooks still in flight when the session ended are ignored...
    send(tracker, clock, "postToolUse", sid="quit", at=0.5)
    send(tracker, clock, "postToolUse", sid="done", at=1)
    assert states(tracker) == {"done": "done", "failed": "error"}
    # ...but a resumed session comes back.
    send(tracker, clock, "sessionStart", sid="quit", at=2, source="resume")
    send(tracker, clock, "userPromptSubmitted", sid="quit", at=3)
    assert states(tracker)["quit"] == "working"


def test_failed_end_shows_after_an_app_restart(tracker, clock):
    send(tracker, clock, "sessionEnd", sid="failed", reason="timeout")
    send(tracker, clock, "sessionEnd", sid="quit", reason="user_exit")
    assert states(tracker) == {"failed": "error"}
    assert tracker.snapshot()["sessions"][0]["detail"] == "Session ended: timeout"


def test_states_expire(tracker, clock):
    send(tracker, clock, "agentStop", sid="a")
    send(tracker, clock, "userPromptSubmitted", sid="b")
    send(tracker, clock, "sessionEnd", sid="b", reason="complete")
    assert states(tracker) == {"a": "done", "b": "done"}
    clock.now += 21 * 60
    assert tracker.expire()
    assert states(tracker) == {"a": "idle"}
    clock.now += 12 * 60 * 60
    tracker.expire()
    assert states(tracker) == {}


def test_vscode_and_claude_style_payloads(tracker):
    tracker.handle("", {"hook_event_name": "UserPromptSubmit", "session_id": "x",
                        "timestamp": "2024-05-01T10:00:00.000Z"})
    assert states(tracker) == {"x": "working"}
    tracker.handle("Stop", {"session_id": "x", "timestamp": "2024-05-01T10:00:05Z"})
    assert states(tracker) == {"x": "done"}


def test_manual_state_and_clear(tracker, clock):
    send(tracker, clock, "userPromptSubmitted")
    tracker.set_state("error")
    assert states(tracker) == {"s1": "working", "manual": "error"}
    tracker.set_state("clear")
    assert tracker.overall() == "idle"
    with pytest.raises(ValueError):
        tracker.set_state("purple")


@pytest.mark.parametrize("value, expected", [
    (1_700_000_000_123, 1_700_000_000.123),
    (1_700_000_000, 1_700_000_000.0),
    ("2023-11-14T22:13:20Z", 1_700_000_000.0),
    ("not a date", 42.0),
    (None, 42.0),
    (True, 42.0),
])
def test_event_time(value, expected):
    assert event_time(value, 42.0) == pytest.approx(expected)
