"""Append-only event log: the durable substrate of every agent run.

Each run writes JSONL events to ``~/.agentkai/runs/<run_id>/events.jsonl``.
The log is the single source of truth — replay, dashboard views, and
debugging are all projections over it.

Event types:
    run_start   — run begins (model, prompt, config snapshot)
    llm_message — one assistant message (text + normalized tool calls)
    tool_call   — a tool invocation (name, args)
    tool_result — a tool's output (truncated for storage)
    approval    — permission-gate decision for a tool call
    run_end     — run finished (status, final text)
"""
from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

DEFAULT_ROOT = Path("~/.agentkai/runs").expanduser()

# How much of a tool result we keep in the event log (full output stays in
# the live context only; the log keeps enough for debugging).
MAX_RESULT_CHARS = 4000


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_dir(run_id: str, root: str | Path) -> Path:
    """The directory for ``run_id`` under ``root``, confined to it.

    A run id is a single plain directory name (the generated hex ids
    and the gateway's ``gateway-<session>`` ids all are). Anything
    else — ``../outside``, an absolute path, ``""`` / ``"."`` /
    ``".."`` — joined onto the root unchecked would read or append
    an ``events.jsonl`` outside the runs tree, and a symlinked run
    dir planted inside the root would do the same, so the resolved
    directory must be exactly ``<resolved root>/<run_id>``. Refused
    with ValueError, the same confinement the memory store and
    ``skills remove`` already apply.
    """
    if (not isinstance(run_id, str) or not run_id
            or run_id in (".", "..") or Path(run_id).name != run_id):
        raise ValueError(f"invalid run id: {run_id!r}")
    root_resolved = Path(root).expanduser().resolve()
    run_dir = root_resolved / run_id
    if (run_dir.is_symlink() or run_dir.exists()) \
            and run_dir.resolve() != run_dir:
        raise ValueError(f"run id escapes the runs root: {run_id!r}")
    return run_dir


def _events_path(run_dir: Path) -> Path:
    """``events.jsonl`` inside ``run_dir``, refusing a symlinked log
    file that would read or append outside the run's own directory."""
    path = run_dir / "events.jsonl"
    if (path.is_symlink() or path.exists()) \
            and path.resolve() != path:
        raise ValueError(f"event log escapes its run dir: {path}")
    return path


@dataclass
class Event:
    seq: int
    ts: str
    type: str
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"seq": self.seq, "ts": self.ts, "type": self.type,
                "data": self.data}

    @staticmethod
    def from_dict(d: dict) -> "Event":
        """Build an Event from a parsed JSON line.

        Raises ValueError (never KeyError/TypeError) on a malformed
        record, so callers that scan a log can treat every bad line
        the same way.
        """
        if not isinstance(d, dict):
            raise ValueError(f"event is not a mapping: {d!r}")
        try:
            seq = int(d["seq"])
            ts = str(d["ts"])
            etype = str(d["type"])
            data = d.get("data", {}) or {}
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"malformed event record: {d!r}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"malformed event record: {d!r}")
        return Event(seq=seq, ts=ts, type=etype, data=data)


class EventLog:
    """Thread-safe append-only JSONL writer for one run."""

    def __init__(self, run_id: str | None = None,
                 root: str | Path | None = None,
                 on_event: Callable[[Event], None] | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.root = Path(root).expanduser() if root else DEFAULT_ROOT
        self.dir = _run_dir(self.run_id, self.root)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = _events_path(self.dir)
        self._lock = threading.Lock()
        self._listeners: list[Callable[[Event], None]] = []
        if on_event is not None:
            self._listeners.append(on_event)
        # Resume the sequence when reopening an existing run's log, so
        # seqs stay unique and replay order is stable across sessions.
        # A crash mid-write leaves a partial line; it must not abort
        # the scan (the old whole-loop try/except did exactly that,
        # so seqs could collide with lines written after the bad one).
        self._seq = 0
        if self.path.exists():
            try:
                # errors="replace": a kill mid-write can split a
                # multi-byte UTF-8 char, leaving undecodable bytes in
                # the tail line. Replacing them keeps the scan (and the
                # good lines' seqs) intact; the bad line itself is
                # skipped per-line below. The old strict read raised
                # and dropped the whole scan, resetting _seq to 0 so
                # the next record reused a seq already in the log.
                text = self.path.read_text(encoding="utf-8",
                                           errors="replace")
            except OSError:
                text = ""
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    self._seq = max(self._seq,
                                    int(json.loads(line).get("seq", 0)))
                except (ValueError, TypeError, AttributeError):
                    continue  # partial/corrupt line: skip, keep scanning
        # Open in append mode once; flush after every record.
        self._fh = open(self.path, "a", encoding="utf-8")

    def record(self, type: str, **data) -> Event:
        with self._lock:
            self._seq += 1
            ev = Event(seq=self._seq, ts=_utcnow(), type=type, data=data)
            self._fh.write(json.dumps(ev.to_dict(), default=str) + "\n")
            self._fh.flush()
            listeners = list(self._listeners)
        # Notify outside the lock: a listener must never block recording,
        # and a listener bug must never break the agent loop.
        for fn in listeners:
            try:
                fn(ev)
            except Exception:
                pass
        return ev

    def add_listener(self, fn: Callable[[Event], None]) -> None:
        """Attach a live event listener (called from the recording thread)."""
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[Event], None]) -> None:
        with self._lock:
            if fn in self._listeners:
                self._listeners.remove(fn)

    def record_tool_result(self, call_id: str, name: str, output: str,
                           ok: bool = True) -> Event:
        """Record a tool result, truncating long outputs for storage."""
        stored = output
        truncated = False
        if len(output) > MAX_RESULT_CHARS:
            stored = (output[:MAX_RESULT_CHARS]
                      + f"\n... [truncated {len(output) - MAX_RESULT_CHARS} chars]")
            truncated = True
        return self.record("tool_result", call_id=call_id, name=name,
                           output=stored, ok=ok, truncated=truncated)

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.close()

    def __enter__(self) -> "EventLog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def replay(run_id: str, root: str | Path = DEFAULT_ROOT) -> Iterator[Event]:
    """Yield every event of a finished (or live) run, in order.

    A line that does not parse — a partial line left by a crash or
    kill mid-write, or a record missing its fields — is skipped, not
    fatal: the log is append-only, so one bad line must not destroy
    the rest of the run's history (before this fix, a single truncated
    tail line made ``runs show``, ``runs list`` and ``summarize`` all
    raise JSONDecodeError for the whole run). The file is opened with
    ``errors="replace"`` for the same reason: a kill mid-write can
    split a multi-byte UTF-8 character, and a strict decode would
    raise UnicodeDecodeError before any line could be skipped.
    """
    path = _events_path(_run_dir(run_id, root))
    if not path.exists():
        raise FileNotFoundError(f"no event log for run {run_id!r} at {path}")
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield Event.from_dict(json.loads(line))
            except (json.JSONDecodeError, ValueError):
                continue


def list_runs(root: str | Path = DEFAULT_ROOT) -> list[str]:
    """Newest-first run ids that have an event log."""
    root = Path(root).expanduser()
    if not root.exists():
        return []
    # Only real run dirs directly under the root: a symlinked entry
    # (or a symlinked events.jsonl) pointing outside is not a run
    # this root owns, and summarize() would follow it out.
    runs = []
    for p in root.iterdir():
        try:
            log = _events_path(_run_dir(p.name, root))
        except ValueError:
            continue
        if p.is_dir() and log.exists():
            runs.append(p.name)
    runs.sort(key=lambda r: (root / r / "events.jsonl").stat().st_mtime,
              reverse=True)
    return runs


def summarize(run_id: str, root: str | Path = DEFAULT_ROOT) -> dict:
    """Small projection over a run: status, model, tool calls, approvals."""
    tool_calls: list[str] = []
    approvals: list[str] = []
    status = "unknown"
    model = ""
    final_text = ""
    for ev in replay(run_id, root):
        d = ev.data
        if ev.type == "run_start":
            model = d.get("model", "")
        elif ev.type == "tool_call":
            tool_calls.append(d.get("name", "?"))
        elif ev.type == "approval":
            approvals.append(f"{d.get('tool')}:{d.get('decision')}")
        elif ev.type == "run_end":
            status = d.get("status", "unknown")
            final_text = (d.get("final_text") or "")[:500]
    return {"run_id": run_id, "model": model, "status": status,
            "tool_calls": tool_calls, "approvals": approvals,
            "final_text": final_text}
