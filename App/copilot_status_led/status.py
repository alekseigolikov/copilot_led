"""Per-session Copilot state, driven by hook events."""
from __future__ import annotations

import collections
import datetime as _dt
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from .looks import LABELS, PRIORITY, STATES

log = logging.getLogger(__name__)

ASK_TOOLS = {"ask_user", "askuserquestion"}
ATTENTION_NOTIFICATIONS = {
    "permission_prompt": "Copilot needs your permission",
    "elicitation_dialog": "Copilot needs your input",
    "elicitation_url_dialog": "Copilot needs your input",
}
ERROR_CONTEXTS = {
    "model_call": "Model error",
    "tool_execution": "Tool error",
    "system": "System error",
    "user_input": "Input error",
}
# The only hook payload fields the app reads (camelCase and VS Code formats). The plugin's hooks send
# nothing else; anything else (prompts, tool arguments and results, messages) is dropped on arrival.
PAYLOAD_FIELDS = frozenset({
    "hook_event_name", "hookEventName", "sessionId", "session_id", "timestamp", "cwd", "toolName", "tool_name",
    "agentId", "agent_id", "notification_type", "notificationType", "reason", "recoverable", "errorContext",
    "error_context",
})
TOOL_EVENTS = ("pretooluse", "posttooluse", "posttoolusefailure")
DEFAULT_SESSION = "default"
MANUAL_SESSION = "manual"
DEFAULT_TTL_MINUTES = {"done": 20, "error": 30, "working": 60, "attention": 720, "session": 720}
# Copilot CLI marks both auto-retried and turn-ending model errors "recoverable", and a turn-ending
# error is followed by no other event. So a recoverable error turns red only if nothing follows it
# for this long (a slower retry shows red until its next event).
ERROR_GRACE_SECONDS = 30.0


def normalize_event(name: Any) -> str:
    """"sessionStart", "SessionStart" and "session-start" all become "sessionstart"."""
    return re.sub(r"[^a-z]", "", str(name or "").lower())


def event_time(value: Any, fallback: float) -> float:
    """Hook timestamps are epoch milliseconds (Copilot CLI) or ISO-8601 strings (VS Code, Claude)."""
    if isinstance(value, bool):
        return fallback
    if isinstance(value, (int, float)):
        seconds = value / 1000.0 if value > 1e11 else float(value)
        return seconds if seconds > 0 else fallback
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            parsed = _dt.datetime.fromisoformat(text)
        except ValueError:
            return fallback
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_dt.timezone.utc)
        return parsed.timestamp()
    return fallback


def minimal_payload(payload: Any) -> dict:
    """The scalar PAYLOAD_FIELDS of a hook payload."""
    if not isinstance(payload, dict):
        return {}
    return {key: value for key, value in payload.items()
            if key in PAYLOAD_FIELDS and isinstance(value, (str, int, float, bool))}


def _text(value: Any, limit: int = 200) -> str:
    return " ".join(str(value or "").split())[:limit]


def _tool(payload: dict) -> str:
    return _text(payload.get("toolName") or payload.get("tool_name"), 60)


def _agent(payload: dict) -> str:
    """The subagent an event comes from; "" for the main agent."""
    return _text(payload.get("agentId") or payload.get("agent_id"), 100)


@dataclass
class Session:
    id: str
    state: str = "idle"
    cwd: str = ""
    detail: str = ""
    seen: float = 0.0  # clock time of the last event; TTLs count from here
    changed: float = 0.0  # clock time of the last state change
    last_ts: float = 0.0  # event timestamp of the last applied event; older events are stale
    ended: bool = False
    pending_error: str | None = None  # recoverable error waiting for ERROR_GRACE_SECONDS
    pending_since: float = 0.0
    # What the attention state waits for: an answer to ask_user, or (False) a permission/input prompt.
    attention_ask: bool = False
    attention_agent: str = ""  # the (sub)agent that asked; "" for the main agent


def transition(name: str, payload: dict) -> tuple[str, str] | None:
    """Map a normalized hook event to (state, detail), ("start", ""), ("end", reason),
    ("pending-error", detail) or None."""
    if name == "sessionstart":
        return "start", ""
    if name in ("userpromptsubmitted", "userpromptsubmit"):
        return "working", ""
    if name in TOOL_EVENTS:
        tool = _tool(payload)
        if name == "pretooluse" and tool.lower() in ASK_TOOLS:
            return "attention", "Copilot is asking you a question"
        return "working", tool
    if name == "notification":
        kind = _text(payload.get("notification_type") or payload.get("notificationType"), 60)
        if kind in ATTENTION_NOTIFICATIONS:
            return "attention", ATTENTION_NOTIFICATIONS[kind]
        return None
    if name in ("agentstop", "stop"):
        return "done", ""
    if name == "erroroccurred":
        detail = ERROR_CONTEXTS.get(payload.get("errorContext") or payload.get("error_context"), "Error")
        return ("pending-error" if payload.get("recoverable") is True else "error"), detail
    if name == "sessionend":
        return "end", _text(payload.get("reason"), 40)
    return None


class Tracker:
    """Thread-safe store of Copilot sessions; the overall state is the most urgent session state."""

    def __init__(self, ttl_minutes: dict | None = None, clock: Callable[[], float] = time.time):
        self._lock = threading.RLock()
        self._clock = clock
        self._sessions: dict[str, Session] = {}
        # Ended sessions: id -> (end event timestamp, clock time). Blocks late events from reviving them.
        self._tombstones: dict[str, tuple[float, float]] = {}
        self._events: collections.deque = collections.deque(maxlen=50)
        self._listeners: list[Callable[[], None]] = []
        self._ttl: dict[str, float] = {}
        self.set_ttl(ttl_minutes)

    def set_ttl(self, ttl_minutes: dict | None) -> None:
        merged = {**DEFAULT_TTL_MINUTES, **(ttl_minutes or {})}
        with self._lock:
            self._ttl = {key: float(minutes) * 60.0 for key, minutes in merged.items()}

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001 - a broken listener must not break event handling
                log.exception("Status listener failed")

    def _signature(self) -> tuple:
        return tuple(sorted((s.id, s.state, s.ended) for s in self._sessions.values()))

    # Events ---------------------------------------------------------------------------------

    def handle(self, event: str | None, payload: Any) -> bool:
        """Apply a hook event. Returns True if any session state changed."""
        payload = minimal_payload(payload)
        raw_name = event or payload.get("hook_event_name") or payload.get("hookEventName") or ""
        name = normalize_event(raw_name)
        sid = _text(payload.get("sessionId") or payload.get("session_id"), 100) or DEFAULT_SESSION
        now = self._clock()
        ts = event_time(payload.get("timestamp"), now)
        with self._lock:
            before = self._signature()
            result = self._apply(name, sid, ts, now, payload)
            self._events.append({"time": now, "session": sid, "event": str(raw_name), "result": result})
            changed = self._signature() != before
        if changed:
            self._notify()
        return changed

    def _apply(self, name: str, sid: str, ts: float, now: float, payload: dict) -> str:
        action = transition(name, payload)
        if action is None:
            return "ignored"
        kind, detail = action
        session = self._sessions.get(sid)
        if session is not None and (ts < session.last_ts or (session.ended and ts <= session.last_ts)):
            return "stale"
        tomb = self._tombstones.get(sid)
        if session is None and tomb is not None and ts <= tomb[0]:
            return "stale"

        if kind == "end":
            self._tombstones[sid] = (ts, now)
            if session is None:
                if detail not in ("error", "timeout"):
                    return "ended"
                # E.g. the app was restarted during the session: a failed end still shows.
                cwd = payload.get("cwd")
                session = self._sessions[sid] = Session(id=sid, changed=now, cwd=cwd if isinstance(cwd, str) else "")
            session.pending_error = None
            if detail in ("error", "timeout"):
                self._set(session, "error", f"Session ended: {detail}", now)
            elif detail == "complete":
                self._set(session, "done", session.detail if session.state == "done" else "", now)
            else:
                del self._sessions[sid]
                return "removed"
            session.ended = True
            session.seen, session.last_ts = now, ts
            return session.state

        if session is None or session.ended:
            session = Session(id=sid, changed=now)
            self._sessions[sid] = session
            self._tombstones.pop(sid, None)
        result = None
        if kind == "pending-error":
            # Retries don't restart the grace period: an error that keeps repeating turns red.
            if session.pending_error is None:
                session.pending_since = now
            session.pending_error = detail
            result = "error-pending"
        else:
            session.pending_error = None
            if kind == "start":
                pass
            elif self._keeps_attention(session, name, kind, payload):
                result = "attention-kept"
            else:
                self._set(session, kind, detail, now)
                if kind == "attention" and (name == "pretooluse" or not session.attention_ask):
                    session.attention_ask, session.attention_agent = name == "pretooluse", _agent(payload)
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd:
            session.cwd = cwd
        session.seen, session.last_ts = now, max(ts, session.last_ts)
        return result or session.state

    @staticmethod
    def _keeps_attention(session: Session, name: str, kind: str, payload: dict) -> bool:
        """Whether a tool event comes from a parallel tool call or a subagent rather than the user's answer."""
        if session.state != "attention" or name not in TOOL_EVENTS or kind == "attention":
            return False
        if _agent(payload) != session.attention_agent:
            return True
        if not session.attention_ask:
            return False  # the next tool event of the agent that needed a permission or input
        return name == "pretooluse" or _tool(payload).lower() not in ASK_TOOLS

    @staticmethod
    def _set(session: Session, state: str, detail: str, now: float) -> None:
        if session.state != state:
            session.changed = now
        session.state, session.detail = state, detail
        if state != "attention":
            session.attention_ask, session.attention_agent = False, ""

    # Manual control and housekeeping -----------------------------------------------------------

    def set_state(self, state: str, session: str | None = None) -> bool:
        """Force a state ("clear" removes the session, or all sessions if none is given)."""
        if state != "clear" and state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        now = self._clock()
        with self._lock:
            before = self._signature()
            if state == "clear":
                if session:
                    self._sessions.pop(session, None)
                else:
                    self._sessions.clear()
            else:
                sid = session or MANUAL_SESSION
                current = self._sessions.get(sid)
                if current is None or current.ended:
                    current = Session(id=sid, changed=now)
                    self._sessions[sid] = current
                self._set(current, state, "set manually", now)
                current.pending_error = None
                current.seen, current.last_ts = now, max(now, current.last_ts)
            self._events.append({"time": now, "session": session or "*", "event": f"manual:{state}",
                                 "result": state})
            changed = self._signature() != before
        if changed:
            self._notify()
        return changed

    def expire(self) -> bool:
        """Drop states that got no events for longer than their TTL. Returns True if anything changed."""
        now = self._clock()
        with self._lock:
            before = self._signature()
            session_ttl = self._ttl["session"]
            for sid, session in list(self._sessions.items()):
                if session.pending_error is not None and now - session.pending_since >= ERROR_GRACE_SECONDS:
                    self._set(session, "error", session.pending_error, now)
                    session.pending_error = None
                quiet = now - session.seen
                if quiet > session_ttl:
                    del self._sessions[sid]
                elif session.state != "idle" and quiet > self._ttl.get(session.state, session_ttl):
                    if session.ended:
                        del self._sessions[sid]
                    else:
                        self._set(session, "idle", "", now)
            for sid, (_, ended_at) in list(self._tombstones.items()):
                if now - ended_at > session_ttl:
                    del self._tombstones[sid]
            changed = self._signature() != before
        if changed:
            self._notify()
        return changed

    # Queries ------------------------------------------------------------------------------------

    def overall(self) -> str:
        with self._lock:
            return max((s.state for s in self._sessions.values()), key=PRIORITY.__getitem__, default="idle")

    def snapshot(self) -> dict:
        now = self._clock()
        with self._lock:
            sessions = sorted(self._sessions.values(), key=lambda s: (-PRIORITY[s.state], -s.seen))
            overall = self.overall()
            return {
                "state": overall,
                "label": LABELS[overall],
                "sessions": [
                    {
                        "id": s.id,
                        "state": s.state,
                        "label": LABELS[s.state],
                        "cwd": s.cwd,
                        "detail": s.detail,
                        "ended": s.ended,
                        "state_age": round(now - s.changed, 1),
                        "last_event_age": round(now - s.seen, 1),
                    }
                    for s in sessions
                ],
                "events": [
                    {**e, "age": round(now - e["time"], 1)} for e in reversed(self._events)
                ],
            }
