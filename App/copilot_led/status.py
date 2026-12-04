"""Per-session Copilot state, driven by hook events."""
from __future__ import annotations

import collections
import datetime as _dt
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .looks import LABELS, PRIORITY, STATES

log = logging.getLogger(__name__)

ASK_TOOLS = {"ask_user", "askuserquestion"}
# Tools that run a subagent. While a call is in flight, the agent that made it waits for the subagent
# (in background mode Copilot CLI's task tool returns at once).
SUBAGENT_TOOLS = {"task"}
PROMPT_EVENTS = ("userpromptsubmitted", "userpromptsubmit")
STOP_EVENTS = ("agentstop", "stop")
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
    "agentId", "agent_id", "parentAgentId", "parent_agent_id", "notification_type", "notificationType", "reason",
    "recoverable", "errorContext", "error_context",
})
TOOL_EVENTS = ("pretooluse", "posttooluse", "posttoolusefailure")
MAX_AGENT_DEPTH = 32  # subagents of subagents followed up to their main agent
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


def _parent(payload: dict) -> str:
    """The agent that started the subagent an event comes from (Copilot CLI)."""
    return _text(payload.get("parentAgentId") or payload.get("parent_agent_id"), 100)


@dataclass
class Agent:
    """A session's main agent (key "") or one of its subagents."""
    running: bool = False  # subagents only; the main agent's state is Session.main
    last_ts: float = 0.0  # event timestamp of its last applied event; its older events are stale
    # Subagent calls in flight: while above 0 the agent waits for a subagent. It dips below 0 when a call's end
    # arrives before its start, and starts over with each turn.
    tasks: int = 0
    inline: bool = False  # its events carry the main agent's session id (VS Code, Claude)


@dataclass
class Wait:
    """Something waits for you since `ts`: an answer to a question (`ask`), or a permission or input prompt."""
    ts: float
    detail: str
    # The agents that may be the one waiting; each drops out with its next event. None: any event ends the wait.
    agents: set[str] | None
    ask: bool = False


@dataclass
class Session:
    """A main agent and its subagents."""
    id: str
    state: str = "idle"  # shown state, derived from main, agents and waits
    cwd: str = ""
    detail: str = ""
    seen: float = 0.0  # clock time of the last event; TTLs count from here
    changed: float = 0.0  # clock time of the last state change
    last_ts: float = 0.0  # event timestamp of the newest applied event; an ended session ignores older ones
    ended: bool = False
    main: str = "idle"  # the main agent's state: idle, working, done or error
    main_detail: str = ""
    tool: str = ""  # the last tool any agent used
    pending_error: str | None = None  # the main agent's recoverable error waiting for ERROR_GRACE_SECONDS
    pending_since: float = 0.0
    agents: dict[str, Agent] = field(default_factory=dict)
    waits: list[Wait] = field(default_factory=list)


def transition(name: str, payload: dict) -> tuple[str, str] | None:
    """Map a normalized hook event to (state, detail), ("start", ""), ("end", reason),
    ("pending-error", detail) or None."""
    if name == "sessionstart":
        return "start", ""
    if name in PROMPT_EVENTS:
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
    if name in STOP_EVENTS:
        return "done", ""
    if name == "erroroccurred":
        detail = ERROR_CONTEXTS.get(payload.get("errorContext") or payload.get("error_context"), "Error")
        return ("pending-error" if payload.get("recoverable") is True else "error"), detail
    if name == "sessionend":
        return "end", _text(payload.get("reason"), 40)
    return None


class Tracker:
    """Thread-safe store of Copilot sessions; the overall state is the most urgent session state.

    A session is a main agent with its subagents. Copilot CLI sends a subagent's events under the subagent's
    own id, with the id of the agent that started it (parentAgentId); VS Code and Claude under the main agent's
    session id, with the subagent's id (agent_id).
    """

    def __init__(self, ttl_minutes: dict | None = None, clock: Callable[[], float] = time.time):
        self._lock = threading.RLock()
        self._clock = clock
        self._sessions: dict[str, Session] = {}
        # Ended sessions: id -> (end event timestamp, clock time). Blocks late events from reviving them.
        self._tombstones: dict[str, tuple[float, float]] = {}
        # Subagent id -> the agent that started it: another subagent, or a main agent (its session id).
        self._parents: dict[str, str] = {}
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
            root, agent, result = self._apply(name, sid, ts, now, payload)
            self._events.append({"time": now, "session": root, "agent": agent, "event": str(raw_name),
                                 "result": result})
            changed = self._signature() != before
        if changed:
            self._notify()
        return changed

    def _apply(self, name: str, sid: str, ts: float, now: float, payload: dict) -> tuple[str, str, str]:
        """Apply an event; returns its session, its agent in the session and what it did."""
        action = transition(name, payload)
        if action is None:
            return sid, "", "ignored"
        kind, detail = action
        root, agent, inline = self._route(sid, payload)
        session = self._sessions.get(root)
        # Copilot CLI's notifications don't say which agent waits: the main agent or any of its subagents.
        anonymous = name == "notification" and not agent
        if session is not None:
            known = session.agents.get(agent)
            if (session.ended and ts <= session.last_ts) or (
                    not session.ended and not anonymous and known is not None and ts < known.last_ts):
                return root, agent, "stale"
        tomb = self._tombstones.get(root)
        if session is None and tomb is not None and ts <= tomb[0]:
            return root, agent, "stale"
        if kind == "end" and not agent:
            return root, agent, self._end(session, root, ts, now, detail, payload)

        if session is None or session.ended:
            session = Session(id=root, changed=now)
            self._sessions[root] = session
            self._tombstones.pop(root, None)
        result = None
        if anonymous:
            wait = self._anonymous_wait(session, ts, detail)
            if wait is None:
                return root, agent, "stale"  # all the agents that may have asked have moved on
            session.waits.append(wait)
        else:
            result = self._agent_event(session, agent, inline, name, kind, detail, ts, now, payload)
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd:
            session.cwd = cwd
        session.seen, session.last_ts = now, max(ts, session.last_ts)
        self._refresh(session, now)
        if session.agents and "" not in session.agents and session.main == "idle" and not session.waits and not any(
                a.running for a in session.agents.values()):
            # Only subagents were seen (e.g. from a plugin that doesn't send parentAgentId) and they all stopped.
            del self._sessions[root]
            self._tombstones[root] = (session.last_ts, now)
            return root, agent, "removed"
        return root, agent, result or session.state

    def _route(self, sid: str, payload: dict) -> tuple[str, str, bool]:
        """The session of an event (its main agent's id), the agent within the session ("" for the main agent),
        and whether the agent's events carry the session's id."""
        agent, parent = _agent(payload), _parent(payload)
        inline = bool(agent) and agent != sid
        if inline and not parent:
            parent = sid
        if agent and parent and parent != agent:
            self._parents[agent] = parent
        node = agent or sid
        root = self._root(node)
        # A subagent whose parent is unknown (a plugin that doesn't send parentAgentId) gets a session of its own.
        return root, (node if node != root else agent), inline

    def _root(self, agent: str) -> str:
        for _ in range(MAX_AGENT_DEPTH):
            parent = self._parents.get(agent)
            if parent is None:
                break
            agent = parent
        return agent

    def _end(self, session: Session | None, sid: str, ts: float, now: float, reason: str, payload: dict) -> str:
        """The main agent's session ended: done, failed or gone, whatever its agents were doing."""
        self._tombstones[sid] = (ts, now)
        failed = reason in ("error", "timeout")
        if session is None:
            if not failed:
                return "ended"
            # E.g. the app was restarted during the session: a failed end still shows.
            cwd = payload.get("cwd")
            session = Session(id=sid, changed=now, cwd=cwd if isinstance(cwd, str) else "")
            self._sessions[sid] = session
        if not failed and reason != "complete":
            del self._sessions[sid]
            return "removed"
        self._reset(session)
        if failed:
            session.main, session.main_detail = "error", f"Session ended: {reason}"
        else:
            session.main, session.main_detail = "done", session.main_detail if session.main == "done" else ""
        session.ended = True
        session.seen, session.last_ts = now, max(ts, session.last_ts)
        self._refresh(session, now)
        return session.state

    def _agent_event(self, session: Session, key: str, inline: bool, name: str, kind: str, detail: str,
                     ts: float, now: float, payload: dict) -> str | None:
        """Apply an event of the main agent (key "") or a subagent."""
        agent = session.agents.setdefault(key, Agent(inline=inline))
        tool = _tool(payload)
        prompt = name in PROMPT_EVENTS
        if prompt and not key:
            self._new_prompt(session, agent)
        self._moved_on(session, key, ts, name, tool)
        if name in TOOL_EVENTS:
            session.tool = tool or session.tool
            if tool.lower() in SUBAGENT_TOOLS:
                agent.tasks += 1 if name == "pretooluse" else -1
        if kind == "attention":  # a question, or a prompt that names its agent; the agent itself runs on
            session.waits.append(Wait(ts, detail, {key}, ask=name == "pretooluse"))
            kind = "working"
        agent.last_ts = max(agent.last_ts, ts)
        if key:
            if kind in ("done", "error", "pending-error", "end"):
                # A subagent's error is for the agent that started it to handle (Copilot CLI sends nothing more
                # for that subagent, and the main agent goes on): it never turns the session red.
                agent.running, agent.tasks = False, 0
            elif kind != "start":
                agent.running = True
                if prompt:
                    agent.tasks = 0
            return None
        if kind == "pending-error":
            # Retries don't restart the grace period: an error that keeps repeating turns red.
            if session.pending_error is None:
                session.pending_since = now
            session.pending_error = detail
            return "error-pending"
        session.pending_error = None
        if kind == "start":
            return None
        if prompt:
            session.tool = ""
        if kind in ("done", "error"):
            # VS Code and Claude subagents end with the main agent's turn. A turn that ends while the main agent
            # waits for a subagent was cancelled, and so were its subagents.
            cancelled = agent.tasks > 0
            for other in session.agents.values():
                if other.inline or other is agent or cancelled:
                    other.running, other.tasks = False, 0
        session.main, session.main_detail = kind, detail if kind == "error" else ""
        return None

    @staticmethod
    def _new_prompt(session: Session, main: Agent) -> None:
        """Your new prompt: what waited for you was answered or cancelled, and so were the subagents that waited.
        Copilot CLI sends no event when you cancel (Esc) a prompt or a turn, and the subagents it cancels stop
        silently. If the last turn ended inside a subagent call, all subagents count as stopped until their next
        event."""
        waited = set().union(*(wait.agents or set() for wait in session.waits))
        for key, agent in session.agents.items():
            if key and (key in waited or main.tasks > 0):
                agent.running, agent.tasks = False, 0
        session.waits.clear()
        main.tasks = 0

    @staticmethod
    def _moved_on(session: Session, key: str, ts: float, name: str, tool: str) -> None:
        """Drop the waits that this event of agent `key` shows to be over. An agent that asked for a permission
        or input sends its next event only after it got it; a question waits for its answer (or the turn's end)."""
        answer = name in ("posttooluse", "posttoolusefailure") and tool.lower() in ASK_TOOLS
        turn = name in PROMPT_EVENTS or name in STOP_EVENTS or name in ("erroroccurred", "sessionend")
        waits = []
        for wait in session.waits:
            if wait.ask:
                over = wait.agents is not None and key in wait.agents and ts >= wait.ts and (answer or turn)
            elif wait.agents is None:
                over = ts > wait.ts
            else:
                if ts > wait.ts:
                    wait.agents.discard(key)
                over = not wait.agents
            if not over:
                waits.append(wait)
        session.waits = waits

    @staticmethod
    def _anonymous_wait(session: Session, ts: float, detail: str) -> Wait | None:
        """A prompt that doesn't say who asked. Any running agent that isn't waiting for a subagent may have;
        None if all of them already sent a newer event (the prompt arrived late)."""
        candidates = [key for key, agent in session.agents.items()
                      if (agent.running if key else session.main == "working") and agent.tasks <= 0]
        if candidates:
            agents = {key for key in candidates if session.agents[key].last_ts <= ts}
            return Wait(ts, detail, agents) if agents else None
        if any(agent.last_ts > ts for agent in session.agents.values()):
            return None
        return Wait(ts, detail, None)

    @staticmethod
    def _reset(session: Session) -> None:
        """Forget what the session's agents were doing and waiting for."""
        session.waits.clear()
        session.pending_error = None
        for agent in session.agents.values():
            agent.running, agent.tasks = False, 0

    @staticmethod
    def _refresh(session: Session, now: float) -> None:
        """Derive the shown state: waiting for you, the main agent's error, any agent working, or the main
        agent's state."""
        if session.waits:
            state, detail = "attention", session.waits[-1].detail
        elif session.main == "error":
            state, detail = "error", session.main_detail
        elif session.main == "working" or any(agent.running for agent in session.agents.values()):
            state, detail = "working", session.tool or session.main_detail
        else:
            state, detail = session.main, session.main_detail
        if session.state != state:
            session.changed = now
        session.state, session.detail = state, detail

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
                self._reset(current)
                current.tool = ""
                if state == "attention":
                    current.waits.append(Wait(now, "set manually", None))  # until the session's next event
                else:
                    current.main, current.main_detail = state, "set manually"
                for agent in current.agents.values():
                    agent.last_ts = max(now, agent.last_ts)
                current.seen, current.last_ts = now, max(now, current.last_ts)
                self._refresh(current, now)
            self._events.append({"time": now, "session": session or "*", "agent": "", "event": f"manual:{state}",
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
                    session.main, session.main_detail = "error", session.pending_error
                    session.pending_error = None
                    self._refresh(session, now)
                quiet = now - session.seen
                # A state shows for its TTL at least: an error that has just turned red counts from now.
                shown = now - max(session.seen, session.changed)
                if quiet > session_ttl:
                    del self._sessions[sid]
                elif session.state != "idle" and shown > self._ttl.get(session.state, session_ttl):
                    if session.ended:
                        del self._sessions[sid]
                    else:
                        self._reset(session)
                        session.main, session.main_detail = "idle", ""
                        self._refresh(session, now)
            for sid, (_, ended_at) in list(self._tombstones.items()):
                if now - ended_at > session_ttl:
                    del self._tombstones[sid]
            live = self._sessions.keys() | self._tombstones.keys()
            for agent in [agent for agent in self._parents if self._root(agent) not in live]:
                del self._parents[agent]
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
