"""Tests for goals + tracked items + the briefing prompt builder."""
from datetime import datetime

import pytest

from agentkai.goals import (GoalError, GoalStore, build_goal_briefing_prompt,
                            goal_tools)


@pytest.fixture()
def store(tmp_path):
    return GoalStore(db_path=tmp_path / "goals.db")


def test_goal_crud(store):
    g = store.create_goal("Ship v1", "launch the thing")
    assert g.id == 1 and g.status == "active"
    assert store.get_goal(1).title == "Ship v1"
    updated = store.update_goal(1, status="paused")
    assert updated.status == "paused"
    with pytest.raises(GoalError):
        store.update_goal(1, status="nope")
    with pytest.raises(GoalError):
        store.create_goal("   ")


def test_subgoals(store):
    parent = store.create_goal("Learn Urdu")
    child = store.create_goal("Alphabet", parent_id=parent.id)
    fetched = store.get_goal(parent.id)
    assert len(fetched.subgoals) == 1
    assert fetched.subgoals[0].id == child.id
    top = store.list_goals()
    assert [g.id for g in top] == [parent.id]  # top-level only
    with pytest.raises(GoalError):
        store.create_goal("Orphan", parent_id=999)


def test_activity_and_close(store):
    g = store.create_goal("Run daily")
    a = store.log_activity(g.id, "progress", "ran 5k")
    assert a.kind == "progress"
    assert len(store.recent_activity(g.id)) == 1
    with pytest.raises(GoalError):
        store.log_activity(g.id, "vibes", "x")
    closed = store.close_goal(g.id, "completed", "done!")
    assert closed.status == "completed"
    assert len(store.recent_activity(g.id)) == 2  # close note logged
    with pytest.raises(GoalError):
        store.close_goal(g.id, "maybe")


def test_breaks(store):
    g = store.create_goal("Side project")
    store.start_break(g.id, "busy week")
    assert store.get_goal(g.id).status == "paused"
    with pytest.raises(GoalError):
        store.start_break(g.id)  # already on break
    store.end_break(g.id)
    assert store.get_goal(g.id).status == "active"
    with pytest.raises(GoalError):
        store.end_break(g.id)  # no open break


def test_tracked_items(store):
    t = store.track_open("Flight PK-304", "reservation")
    assert t.status == "open" and t.kind == "reservation"
    assert len(store.list_tracked("open")) == 1
    closed = store.track_close(t.id, "landed on time")
    assert closed.status == "closed" and closed.evidence == "landed on time"
    assert store.list_tracked("open") == []
    with pytest.raises(GoalError):
        store.track_open("x", "teleport")
    with pytest.raises(GoalError):
        store.track_close(999)


def test_terminal_goals_and_items_stay_closed(store):
    # update_goal enforces create_goal's non-empty-title invariant
    g = store.create_goal("Ship v1")
    with pytest.raises(GoalError):
        store.update_goal(g.id, title="   ")
    assert store.update_goal(g.id, title="  Ship v2  ").title == "Ship v2"

    # a second close cannot flip the recorded outcome
    store.close_goal(g.id, "completed", "shipped")
    with pytest.raises(GoalError):
        store.close_goal(g.id, "abandoned")
    assert store.get_goal(g.id).status == "completed"
    # nor can a break un-close it
    with pytest.raises(GoalError):
        store.start_break(g.id)
    assert store.get_goal(g.id).status == "completed"

    # closing while on break ends the break: end_break afterwards
    # raises instead of resurrecting the goal to "active"
    g2 = store.create_goal("Side project")
    store.start_break(g2.id, "busy week")
    store.close_goal(g2.id, "abandoned")
    with pytest.raises(GoalError):
        store.end_break(g2.id)
    assert store.get_goal(g2.id).status == "abandoned"

    # a tracked item's evidence survives a duplicate close attempt
    t = store.track_open("Parcel", "delivery")
    store.track_close(t.id, "delivered, signed by neighbour")
    with pytest.raises(GoalError):
        store.track_close(t.id)
    assert store.get_tracked(t.id).evidence == \
        "delivered, signed by neighbour"

    # SQLite LIMIT -1 means "unlimited": reject non-positive limits
    store.log_activity(g.id, "note", "post-close note")
    with pytest.raises(GoalError):
        store.recent_activity(g.id, limit=-1)
    with pytest.raises(GoalError):
        store.recent_activity(g.id, limit=0)


def test_briefing_prompt_builder(store):
    g = store.create_goal("Write book")
    store.log_activity(g.id, "progress", "chapter 1 draft done")
    store.track_open("Parcel from DHL", "delivery")
    prompt = build_goal_briefing_prompt(store, now=datetime(2026, 9, 29, 9, 0))
    assert "[goal-briefing · 2026-09-29 09:00]" in prompt
    assert "Write book" in prompt
    assert "chapter 1 draft done" in prompt
    assert "Parcel from DHL" in prompt
    assert "goals_log_activity" in prompt
    # empty store still produces a sane prompt
    empty = GoalStore(db_path=store.db_path.parent / "empty.db")
    p2 = build_goal_briefing_prompt(empty)
    assert "0 active goal(s)" in p2


def test_goal_tools_risk_and_errors(store):
    tools = {t.name: t for t in goal_tools(store)}
    assert tools["goals_create"].risk == "medium"
    assert tools["goals_list"].risk == "low"
    assert tools["track_list"].risk == "low"
    out = tools["goals_create"].run(title="Learn piano")
    assert out["ok"] is True
    out = tools["goals_log_activity"].run(goal_id=out["id"], kind="nope",
                                          text="x")
    assert out.startswith("ERROR:")
    out = tools["track_open"].run(title="Dentist", kind="reminder")
    assert out["kind"] == "reminder"
    out = tools["track_close"].run(item_id=out["id"],
                                   evidence="done at 10am")
    assert out["status"] == "closed"
    listed = tools["goals_list"].run(status="active")
    assert any(g["title"] == "Learn piano" for g in listed["goals"])


def test_malformed_goal_args_never_act_on_goal_one(store):
    # SQLite compares True / 1.0 / "1" equal to row id 1: a malformed
    # model argument used to silently close/log/parent onto goal #1.
    g = store.create_goal("Real goal")
    t = store.track_open("Real item", "delivery")
    for bad_id in (True, 1.0, "1", [1], None):
        with pytest.raises(GoalError):
            store.close_goal(bad_id)
        with pytest.raises(GoalError):
            store.track_close(bad_id)
        with pytest.raises(GoalError):
            store.log_activity(bad_id, "note", "hi")
        if bad_id is not None:  # None is the valid "no parent" value
            with pytest.raises(GoalError):
                store.create_goal("sub", parent_id=bad_id)
        with pytest.raises(GoalError):
            store.get_goal(bad_id)
        with pytest.raises(GoalError):
            store.get_tracked(bad_id)
        with pytest.raises(GoalError):
            store.start_break(bad_id)
        with pytest.raises(GoalError):
            store.end_break(bad_id)
        with pytest.raises(GoalError):
            store.recent_activity(bad_id)
    assert store.get_goal(g.id).status == "active"
    assert store.get_tracked(t.id).status == "open"
    assert store.recent_activity(g.id) == []
    assert [x.title for x in store.list_goals(top_level_only=False)] == \
        ["Real goal"]

    # Non-string text raised raw AttributeError / sqlite
    # ProgrammingError, or was silently stored as "123".
    for fn in (
        lambda: store.create_goal(123),
        lambda: store.create_goal("x", description=["a"]),
        lambda: store.create_goal("x", description=123),
        lambda: store.update_goal(g.id, title=["x"]),
        lambda: store.update_goal(g.id, description=123),
        lambda: store.log_activity(g.id, "note", 123),
        lambda: store.close_goal(g.id, note=["done"]),
        lambda: store.start_break(g.id, reason=["busy"]),
        lambda: store.track_open(123),
        lambda: store.track_close(t.id, evidence=123),
        lambda: store.list_goals(top_level_only="false"),
        lambda: build_goal_briefing_prompt(store, now="2026-12-26"),
        lambda: build_goal_briefing_prompt(store="not-a-store"),
        lambda: GoalStore(db_path=""),
        lambda: GoalStore(db_path=123),
    ):
        with pytest.raises(GoalError):
            fn()
    assert store.get_goal(g.id).status == "active"
    assert store.get_tracked(t.id).status == "open"

    # Tool layer: clean ERROR strings, and parent_id lookalikes do not
    # silently create a top-level (or goal-#1-parented) goal.
    tools = {tool.name: tool for tool in goal_tools(store)}
    for bad in (True, "1", 1.0, "", -1):
        out = tools["goals_create"].run(title="sub", parent_id=bad)
        assert out.startswith("ERROR:"), (bad, out)
    assert tools["goals_close"].run(goal_id=True).startswith("ERROR:")
    assert tools["track_close"].run(item_id=True).startswith("ERROR:")
    assert tools["goals_create"].run(title=["x"]).startswith("ERROR:")
    assert store.get_goal(g.id).status == "active"
    # The documented sentinels still work: parent_id=0 = top-level.
    out = tools["goals_create"].run(title="Top", parent_id=0)
    assert out["ok"] is True
    assert store.get_goal(out["id"]).parent_id is None


def test_parent_cycle_in_db_does_not_recurse_forever(store):
    import sqlite3
    a = store.create_goal("A")
    b = store.create_goal("B", parent_id=a.id)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute("UPDATE goals SET parent_id = ? WHERE id = ?",
                     (b.id, a.id))
    fetched = store.get_goal(a.id)  # must terminate
    assert fetched.title == "A"
    assert fetched.subgoals[0].title == "B"
    assert fetched.subgoals[0].subgoals == []
