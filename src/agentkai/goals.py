"""Durable user goals + tracked items (reservations, deliveries, reminders).

Goals are long-lived outcomes the user works toward ("ship the v1 launch",
"learn conversational Urdu"). Tracked items are concrete commitments with
an open/closed lifecycle (a booked flight, a parcel in transit, a reminder).
Both live in SQLite under ``~/.agentkai/goals.db`` — separate from the
markdown memory, because they need structured queries (what's open? what's
stuck?), while the narrative still belongs in MEMORY.md.

Wiring into the scheduler: call :func:`build_goal_briefing_prompt` from a
daily ``dreaming``/``heartbeat`` job (or a dedicated cron job) to get a
prompt that carries the open goals into an agent run. The scheduler module
is deliberately not imported here — pass a store in, get a prompt out.
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .tools import Tool

DEFAULT_DB = Path("~/.agentkai/goals.db").expanduser()

GOAL_STATUSES = ("active", "paused", "completed", "abandoned")
# Terminal statuses: a closed goal stays closed through the close/break
# paths (explicitly reopening via update_goal(status="active") is the
# one deliberate way back).
TERMINAL_GOAL_STATUSES = ("completed", "abandoned")
TRACK_KINDS = ("reservation", "delivery", "reminder", "commitment", "other")
TRACK_STATUSES = ("open", "closed")


def _utcnow() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


@dataclass
class Goal:
    id: int
    title: str
    description: str
    status: str
    parent_id: int | None
    created_at: float
    updated_at: float
    subgoals: list["Goal"] = field(default_factory=list)
    activity_count: int = 0


@dataclass
class Activity:
    id: int
    goal_id: int
    ts: float
    kind: str  # progress | setback | note
    text: str


@dataclass
class TrackedItem:
    id: int
    kind: str
    title: str
    status: str
    evidence: str
    created_at: float
    updated_at: float


class GoalError(Exception):
    """Invalid goal/tracking operation."""


def _require_id(value, field: str) -> int:
    """An id is a real int — never a bool/float/str lookalike.

    SQLite compares ``True``, ``1.0`` and ``"1"`` equal to row id 1,
    so a malformed model argument used to silently act on goal/item
    #1: ``goals_close(goal_id=True)`` completed the first goal and
    ``track_close(True)`` closed the first tracked item (both
    verified). Validate at the store layer every caller goes
    through, like the other stores.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise GoalError(
            f"{field} must be an integer id, got {type(value).__name__}")
    return value


def _require_text(value, field: str, *, nonempty: bool = False) -> str:
    """Text fields are strings — never str()-ed or sqlite-bound raw.

    A non-string title/text raised raw ``AttributeError`` (``.strip``)
    and a list description/evidence raised sqlite's
    ``ProgrammingError``; an int description was silently stored as
    ``"123"``. All become a clean :class:`GoalError` here.
    """
    if not isinstance(value, str):
        raise GoalError(
            f"{field} must be a string, got {type(value).__name__}")
    if nonempty:
        value = value.strip()
        if not value:
            raise GoalError(f"{field} must not be empty")
    return value


class GoalStore:
    """SQLite-backed goals and tracked items."""

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            self.db_path = DEFAULT_DB
        elif isinstance(db_path, (str, Path)) and str(db_path).strip():
            self.db_path = Path(db_path).expanduser()
        else:
            # "" used to fall through to the default ~/.agentkai DB —
            # silently reading/writing a different store than asked.
            raise GoalError(
                f"db_path must be a non-empty path, got {db_path!r}")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS goals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    parent_id INTEGER REFERENCES goals(id),
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    goal_id INTEGER NOT NULL REFERENCES goals(id),
                    ts REAL NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'note',
                    text TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS goal_breaks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    goal_id INTEGER NOT NULL REFERENCES goals(id),
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    reason TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS tracked_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT 'other',
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    evidence TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_goals_status
                    ON goals(status);
                CREATE INDEX IF NOT EXISTS idx_tracked_status
                    ON tracked_items(status);
            """)

    # ---- goals --------------------------------------------------------

    def create_goal(self, title: str, description: str = "",
                    parent_id: int | None = None) -> Goal:
        title = _require_text(title, "goal title", nonempty=True)
        description = _require_text(description, "goal description")
        if parent_id is not None:
            _require_id(parent_id, "parent_id")
        if parent_id is not None and self.get_goal(parent_id) is None:
            raise GoalError(f"no parent goal with id {parent_id}")
        now = _utcnow()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO goals (title, description, status, parent_id, "
                "created_at, updated_at) VALUES (?, ?, 'active', ?, ?, ?)",
                (title, description, parent_id, now, now))
            gid = cur.lastrowid
        goal = self.get_goal(gid)
        assert goal is not None
        return goal

    def _row_to_goal(self, row: sqlite3.Row,
                     conn: sqlite3.Connection,
                     _seen: frozenset = frozenset()) -> Goal:
        # A hand-edited parent cycle (a -> b -> a) recursed until
        # RecursionError on every list/briefing; stop at the repeat.
        seen = _seen | {row["id"]}
        subs = [self._row_to_goal(r, conn, seen) for r in conn.execute(
            "SELECT * FROM goals WHERE parent_id = ? ORDER BY created_at",
            (row["id"],)) if r["id"] not in seen]
        act = conn.execute(
            "SELECT COUNT(*) AS n FROM activities WHERE goal_id = ?",
            (row["id"],)).fetchone()["n"]
        return Goal(id=row["id"], title=row["title"],
                    description=row["description"], status=row["status"],
                    parent_id=row["parent_id"], created_at=row["created_at"],
                    updated_at=row["updated_at"], subgoals=subs,
                    activity_count=act)

    def get_goal(self, goal_id: int) -> Goal | None:
        _require_id(goal_id, "goal_id")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM goals WHERE id = ?",
                               (goal_id,)).fetchone()
            return self._row_to_goal(row, conn) if row else None

    def list_goals(self, status: str | None = None,
                   top_level_only: bool = True) -> list[Goal]:
        if not isinstance(top_level_only, bool):
            raise GoalError("top_level_only must be a boolean")
        with self._connect() as conn:
            if status:
                if status not in GOAL_STATUSES:
                    raise GoalError(f"unknown status {status!r}")
                rows = conn.execute(
                    "SELECT * FROM goals WHERE status = ? ORDER BY updated_at DESC",
                    (status,)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM goals ORDER BY updated_at DESC").fetchall()
            goals = [self._row_to_goal(r, conn) for r in rows]
        if top_level_only:
            goals = [g for g in goals if g.parent_id is None]
        return goals

    def update_goal(self, goal_id: int, title: str | None = None,
                    description: str | None = None,
                    status: str | None = None) -> Goal:
        _require_id(goal_id, "goal_id")
        if description is not None:
            _require_text(description, "goal description")
        goal = self.get_goal(goal_id)
        if goal is None:
            raise GoalError(f"no goal with id {goal_id}")
        if status is not None and status not in GOAL_STATUSES:
            raise GoalError(f"unknown status {status!r}")
        if title is not None:
            # Same invariant create_goal enforces: a goal always has a
            # non-empty title. The old COALESCE update happily stored
            # "" / "   ", leaving a blank goal in every list/briefing.
            title = _require_text(title, "goal title", nonempty=True)
        now = _utcnow()
        with self._connect() as conn:
            conn.execute(
                "UPDATE goals SET title = COALESCE(?, title), "
                "description = COALESCE(?, description), "
                "status = COALESCE(?, status), updated_at = ? WHERE id = ?",
                (title, description, status, now, goal_id))
            if status in TERMINAL_GOAL_STATUSES:
                # Closing ends any open break in the same transaction:
                # a break left open on a closed goal used to let a later
                # end_break flip it back to "active" (resurrection).
                conn.execute(
                    "UPDATE goal_breaks SET ended_at = ? WHERE goal_id = ? "
                    "AND ended_at IS NULL", (now, goal_id))
        updated = self.get_goal(goal_id)
        assert updated is not None
        return updated

    def close_goal(self, goal_id: int, outcome: str = "completed",
                   note: str = "") -> Goal:
        _require_id(goal_id, "goal_id")
        _require_text(note, "close note")
        if outcome not in ("completed", "abandoned"):
            raise GoalError("outcome must be 'completed' or 'abandoned'")
        existing = self.get_goal(goal_id)
        if existing is None:
            raise GoalError(f"no goal with id {goal_id}")
        if existing.status in TERMINAL_GOAL_STATUSES:
            # Already closed: a second close used to silently flip
            # completed -> abandoned (or vice versa), rewriting the
            # recorded outcome. Reopen explicitly via update_goal first.
            raise GoalError(
                f"goal {goal_id} is already {existing.status}")
        goal = self.update_goal(goal_id, status=outcome)
        if note:
            self.log_activity(goal_id, "note", f"Closed as {outcome}: {note}")
        return goal

    # ---- activity -----------------------------------------------------

    def log_activity(self, goal_id: int, kind: str, text: str) -> Activity:
        _require_id(goal_id, "goal_id")
        if self.get_goal(goal_id) is None:
            raise GoalError(f"no goal with id {goal_id}")
        if kind not in ("progress", "setback", "note"):
            raise GoalError(f"unknown activity kind {kind!r}")
        text = _require_text(text, "activity text", nonempty=True)
        now = _utcnow()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO activities (goal_id, ts, kind, text) "
                "VALUES (?, ?, ?, ?)", (goal_id, now, kind, text))
            conn.execute("UPDATE goals SET updated_at = ? WHERE id = ?",
                         (now, goal_id))
            aid = cur.lastrowid
        return Activity(id=aid, goal_id=goal_id, ts=now, kind=kind, text=text)

    def recent_activity(self, goal_id: int, limit: int = 20) -> list[Activity]:
        _require_id(goal_id, "goal_id")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            # SQLite treats LIMIT -1 as "no limit", so a negative limit
            # silently returned the goal's whole history instead of
            # the bounded page the caller asked for.
            raise GoalError("activity limit must be a positive integer")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM activities WHERE goal_id = ? "
                "ORDER BY ts DESC LIMIT ?", (goal_id, limit)).fetchall()
        return [Activity(id=r["id"], goal_id=r["goal_id"], ts=r["ts"],
                         kind=r["kind"], text=r["text"]) for r in rows]

    # ---- breaks (pausing a goal) ----------------------------------------

    def start_break(self, goal_id: int, reason: str = "") -> None:
        _require_id(goal_id, "goal_id")
        _require_text(reason, "break reason")
        goal = self.get_goal(goal_id)
        if goal is None:
            raise GoalError(f"no goal with id {goal_id}")
        if goal.status in TERMINAL_GOAL_STATUSES:
            # A break pauses live work; starting one on a closed goal
            # used to flip it to "paused", undoing the close.
            raise GoalError(
                f"cannot start a break on a {goal.status} goal")
        with self._connect() as conn:
            open_break = conn.execute(
                "SELECT id FROM goal_breaks WHERE goal_id = ? "
                "AND ended_at IS NULL", (goal_id,)).fetchone()
            if open_break:
                raise GoalError("a break is already open for this goal")
            conn.execute(
                "INSERT INTO goal_breaks (goal_id, started_at, reason) "
                "VALUES (?, ?, ?)", (goal_id, _utcnow(), reason))
            conn.execute("UPDATE goals SET status = 'paused', updated_at = ? "
                         "WHERE id = ?", (_utcnow(), goal_id))

    def end_break(self, goal_id: int) -> None:
        _require_id(goal_id, "goal_id")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE goal_breaks SET ended_at = ? WHERE goal_id = ? "
                "AND ended_at IS NULL", (_utcnow(), goal_id))
            if cur.rowcount == 0:
                raise GoalError("no open break for this goal")
            # Only a paused goal resumes. A goal closed while its break
            # was open (possible in databases written before closing
            # ended breaks) keeps its terminal status — ending the
            # break must not resurrect it to "active".
            conn.execute("UPDATE goals SET status = 'active', updated_at = ? "
                         "WHERE id = ? AND status = 'paused'",
                         (_utcnow(), goal_id))

    # ---- tracked items --------------------------------------------------

    def track_open(self, title: str, kind: str = "other") -> TrackedItem:
        title = _require_text(title, "tracked item title", nonempty=True)
        if kind not in TRACK_KINDS:
            raise GoalError(f"unknown kind {kind!r}")
        now = _utcnow()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO tracked_items (kind, title, status, created_at, "
                "updated_at) VALUES (?, ?, 'open', ?, ?)",
                (kind, title, now, now))
            tid = cur.lastrowid
        item = self.get_tracked(tid)
        assert item is not None
        return item

    def get_tracked(self, item_id: int) -> TrackedItem | None:
        _require_id(item_id, "item_id")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tracked_items WHERE id = ?",
                               (item_id,)).fetchone()
        return self._row_to_tracked(row) if row else None

    @staticmethod
    def _row_to_tracked(row: sqlite3.Row) -> TrackedItem:
        return TrackedItem(id=row["id"], kind=row["kind"], title=row["title"],
                           status=row["status"], evidence=row["evidence"],
                           created_at=row["created_at"],
                           updated_at=row["updated_at"])

    def list_tracked(self, status: str | None = None) -> list[TrackedItem]:
        with self._connect() as conn:
            if status:
                if status not in TRACK_STATUSES:
                    raise GoalError(f"unknown status {status!r}")
                rows = conn.execute(
                    "SELECT * FROM tracked_items WHERE status = ? "
                    "ORDER BY updated_at DESC", (status,)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tracked_items ORDER BY updated_at DESC"
                ).fetchall()
        return [self._row_to_tracked(r) for r in rows]

    def track_close(self, item_id: int, evidence: str = "") -> TrackedItem:
        _require_id(item_id, "item_id")
        _require_text(evidence, "evidence")
        item = self.get_tracked(item_id)
        if item is None:
            raise GoalError(f"no tracked item with id {item_id}")
        if item.status == "closed":
            # A second close used to overwrite the recorded evidence
            # (a retry with no evidence erased it entirely).
            raise GoalError(f"tracked item {item_id} is already closed")
        with self._connect() as conn:
            conn.execute(
                "UPDATE tracked_items SET status = 'closed', evidence = ?, "
                "updated_at = ? WHERE id = ?",
                (evidence, _utcnow(), item_id))
        item = self.get_tracked(item_id)
        assert item is not None
        return item


# ---- daily briefing prompt --------------------------------------------------

def build_goal_briefing_prompt(store: GoalStore | None = None,
                               now: datetime | None = None) -> str:
    """Assemble a daily goal-briefing prompt for a scheduler job.

    Wire it like the scheduler's dreaming/heartbeat prompts: create a cron
    job whose agent prompt is the return value of this function, e.g.
    run once a morning. The agent reviews open goals and open tracked
    items, nudges on stale ones, and logs the briefing as activity.
    """
    if store is not None and not isinstance(store, GoalStore):
        raise GoalError(
            f"store must be a GoalStore, got {type(store).__name__}")
    if now is not None and not isinstance(now, datetime):
        raise GoalError(
            f"now must be a datetime, got {type(now).__name__}")
    store = store or GoalStore()
    now = now or datetime.now()
    active = store.list_goals(status="active")
    open_items = store.list_tracked(status="open")

    lines = [f"[goal-briefing · {now.strftime('%Y-%m-%d %H:%M')}] "
             f"Daily goal check-in. {len(active)} active goal(s), "
             f"{len(open_items)} open tracked item(s).", ""]
    if active:
        lines.append("Active goals:")
        for g in active:
            recent = store.recent_activity(g.id, limit=1)
            last = (f"last activity {_iso(recent[0].ts)}: "
                    f"{recent[0].text[:120]}" if recent
                    else "no activity logged yet")
            lines.append(f"- #{g.id} {g.title} [{g.status}] — {last}")
            for s in g.subgoals:
                lines.append(f"    - #{s.id} {s.title} [{s.status}]")
        lines.append("")
    if open_items:
        lines.append("Open tracked items:")
        for t in open_items:
            lines.append(f"- #{t.id} [{t.kind}] {t.title} "
                         f"(open since {_iso(t.created_at)})")
        lines.append("")
    lines += [
        "For each goal: note one concrete next step the user could take "
        "today. Flag anything that has been idle for over a week. For each "
        "open tracked item: check whether it still needs attention or can "
        "be closed with evidence. Log this briefing with goals_log_activity "
        "on the goals you reviewed, then give the user a short, casual "
        "summary — only what they'd actually want to hear.",
    ]
    return "\n".join(lines)


# ---- agent tools ------------------------------------------------------------

def goal_tools(store: GoalStore | None = None) -> list[Tool]:
    """Tools the agent uses to manage the user's goals and tracked items."""
    st = store or GoalStore()

    def _goals_create(title: str, description: str = "",
                      parent_id: int = 0) -> dict:
        try:
            if isinstance(parent_id, bool) or \
                    not isinstance(parent_id, int) or parent_id < 0:
                raise GoalError(
                    "parent_id must be a non-negative integer id "
                    "(0 = no parent)")
            g = st.create_goal(title, description,
                               parent_id or None)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"ok": True, "id": g.id, "title": g.title}

    def _goals_list(status: str = "active") -> dict:
        try:
            goals = st.list_goals(status=status or None)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"goals": [
            {"id": g.id, "title": g.title, "status": g.status,
             "subgoals": [{"id": s.id, "title": s.title,
                           "status": s.status} for s in g.subgoals],
             "activity_count": g.activity_count} for g in goals]}

    def _goals_log_activity(goal_id: int, kind: str, text: str) -> dict:
        try:
            a = st.log_activity(goal_id, kind, text)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"ok": True, "activity_id": a.id}

    def _goals_close(goal_id: int, outcome: str = "completed",
                     note: str = "") -> dict:
        try:
            g = st.close_goal(goal_id, outcome, note)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"ok": True, "id": g.id, "status": g.status}

    def _track_open(title: str, kind: str = "other") -> dict:
        try:
            t = st.track_open(title, kind)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"ok": True, "id": t.id, "title": t.title, "kind": t.kind}

    def _track_close(item_id: int, evidence: str = "") -> dict:
        try:
            t = st.track_close(item_id, evidence)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"ok": True, "id": t.id, "status": t.status}

    def _track_list(status: str = "open") -> dict:
        try:
            items = st.list_tracked(status=status or None)
        except GoalError as exc:
            return f"ERROR: {exc}"
        return {"items": [
            {"id": t.id, "kind": t.kind, "title": t.title,
             "status": t.status, "evidence": t.evidence} for t in items]}

    return [
        Tool(name="goals_create",
             description="Create a durable user goal (e.g. 'ship v1 launch').",
             json_schema={"type": "object",
                          "properties": {
                              "title": {"type": "string"},
                              "description": {"type": "string"},
                              "parent_id": {"type": "integer",
                                             "description": "make this a subgoal of an existing goal"},
                          },
                          "required": ["title"]},
             risk="medium", func=_goals_create),
        Tool(name="goals_list",
             description="List the user's goals, optionally filtered by status.",
             json_schema={"type": "object",
                          "properties": {
                              "status": {"type": "string",
                                         "enum": list(GOAL_STATUSES) + [""]},
                          }},
             risk="low", func=_goals_list),
        Tool(name="goals_log_activity",
             description="Log progress, a setback, or a note on a goal.",
             json_schema={"type": "object",
                          "properties": {
                              "goal_id": {"type": "integer"},
                              "kind": {"type": "string",
                                       "enum": ["progress", "setback", "note"]},
                              "text": {"type": "string"},
                          },
                          "required": ["goal_id", "kind", "text"]},
             risk="medium", func=_goals_log_activity),
        Tool(name="goals_close",
             description="Close a goal as completed or abandoned, with an optional note.",
             json_schema={"type": "object",
                          "properties": {
                              "goal_id": {"type": "integer"},
                              "outcome": {"type": "string",
                                          "enum": ["completed", "abandoned"]},
                              "note": {"type": "string"},
                          },
                          "required": ["goal_id"]},
             risk="medium", func=_goals_close),
        Tool(name="track_open",
             description="Open a tracked item: reservation, delivery, reminder, or commitment.",
             json_schema={"type": "object",
                          "properties": {
                              "title": {"type": "string"},
                              "kind": {"type": "string",
                                       "enum": list(TRACK_KINDS)},
                          },
                          "required": ["title"]},
             risk="medium", func=_track_open),
        Tool(name="track_close",
             description="Close a tracked item with evidence of the outcome.",
             json_schema={"type": "object",
                          "properties": {
                              "item_id": {"type": "integer"},
                              "evidence": {"type": "string"},
                          },
                          "required": ["item_id"]},
             risk="medium", func=_track_close),
        Tool(name="track_list",
             description="List tracked items, optionally filtered by status.",
             json_schema={"type": "object",
                          "properties": {
                              "status": {"type": "string",
                                         "enum": list(TRACK_STATUSES) + [""]},
                          }},
             risk="low", func=_track_list),
    ]
