"""Tests for the scheduler: cron math, persistence, agent jobs, heartbeat,
dreaming, and one-shot jobs. No network, no real agents — a fake factory.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import typer.testing

from agentkai import cli as cli_mod
from agentkai.events import EventLog
from agentkai.scheduler import (
    HEARTBEAT_PATH,
    Job,
    Scheduler,
    build_dreaming_prompt,
    build_heartbeat_prompt,
    cron_matches,
    cron_next,
    parse_at,
    parse_cron,
    validate_schedule,
)


def dt(s: str) -> datetime:
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.astimezone()


# -- cron parsing ------------------------------------------------------------

def test_parse_cron_star_and_step():
    minute, hour, dom, month, dow = parse_cron("*/15 * * * *")
    assert minute == {0, 15, 30, 45}
    assert hour == set(range(24))


def test_parse_cron_lists_ranges():
    _, _, _, _, dow = parse_cron("0 9 * * 1-5")
    assert dow == {1, 2, 3, 4, 5}
    minute, *_ = parse_cron("0,30 8 * * *")
    assert minute == {0, 30}


def test_parse_cron_bad_field_count():
    with pytest.raises(ValueError):
        parse_cron("*/5 * * *")


def test_parse_cron_out_of_range():
    with pytest.raises(ValueError):
        parse_cron("61 * * * *")


def test_cron_matches_basic():
    assert cron_matches("* * * * *", dt("2026-09-29T10:07"))
    assert cron_matches("*/5 * * * *", dt("2026-09-29T10:05"))
    assert not cron_matches("*/5 * * * *", dt("2026-09-29T10:06"))
    assert cron_matches("0 9 * * *", dt("2026-09-29T09:00"))
    assert not cron_matches("0 9 * * *", dt("2026-09-29T09:01"))


def test_cron_dom_dow_or_semantics():
    # 2026-09-29 is a Tuesday. "0 9 * * 1" (Mondays) must NOT match Tuesday.
    assert not cron_matches("0 9 * * 1", dt("2026-09-29T09:00"))
    assert cron_matches("0 9 * * 2", dt("2026-09-29T09:00"))  # Tuesday
    # day-of-month OR day-of-week: 29th is a Tuesday
    assert cron_matches("0 9 29 * 2", dt("2026-09-29T09:00"))
    assert cron_matches("0 9 1 * 2", dt("2026-09-29T09:00"))  # dow matches
    assert cron_matches("0 9 29 * 1", dt("2026-09-29T09:00"))  # dom matches
    assert not cron_matches("0 9 1 * 1", dt("2026-09-29T09:00"))


def test_cron_next_simple():
    assert cron_next("*/15 * * * *", dt("2026-09-29T10:07")) == \
        dt("2026-09-29T10:15")
    # strictly after: exact hit moves to the next slot
    assert cron_next("*/15 * * * *", dt("2026-09-29T10:15")) == \
        dt("2026-09-29T10:30")


def test_cron_next_daily_rollover():
    assert cron_next("0 9 * * *", dt("2026-09-29T10:00")) == \
        dt("2026-09-30T09:00")


def test_cron_next_invalid_raises():
    with pytest.raises(ValueError):
        cron_next("not a cron", dt("2026-09-29T10:00"))


def test_cron_next_finds_leap_day():
    # A Feb-29 job created after February in a non-leap year used to raise
    # "no cron occurrence within a year" and so never became due.
    assert cron_next("0 0 29 2 *", dt("2026-03-01T00:00")) == \
        dt("2028-02-29T00:00")
    assert cron_next("0 0 29 2 *", dt("2028-03-01T00:00")) == \
        dt("2032-02-29T00:00")
    # strictly after: on the leap day itself it moves to the next leap day
    assert cron_next("0 0 29 2 *", dt("2028-02-29T00:00")) == \
        dt("2032-02-29T00:00")
    # an impossible date has no occurrence at all, even over five years
    with pytest.raises(ValueError):
        cron_next("0 0 31 2 *", dt("2026-03-01T00:00"))


def test_cron_next_matches_minute_scan():
    """Day-stepping must return exactly what the old minute-by-minute
    scan returned, wherever the old scan found one."""
    def minute_scan(schedule, after):
        cand = (after + timedelta(minutes=1)).replace(second=0,
                                                     microsecond=0)
        limit = after + timedelta(days=366)
        while cand <= limit:
            if cron_matches(schedule, cand):
                return cand
            cand += timedelta(minutes=1)
        raise ValueError("no occurrence within a year")

    schedules = ["* * * * *", "*/15 * * * *", "0 9 * * *", "0 0 1 1 *",
                 "30 4 1,15 * 5", "*/7 3-5 * * 0,6", "45 23 28-31 * *",
                 "0 0 * * 1-5", "15 10 * 2 *", "59 23 29 2 *", "0 6 1 1 1"]
    starts = [dt("2026-11-19T08:00"), dt("2026-02-27T23:59"),
              dt("2027-12-31T23:30"), dt("2028-02-28T12:00"),
              dt("2026-09-29T10:07")]
    for schedule in schedules:
        for start in starts:
            try:
                expected = minute_scan(schedule, start)
            except ValueError:
                continue  # old scan gave up; leap-day cases are covered above
            assert cron_next(schedule, start) == expected, \
                (schedule, start)


def test_cron_next_leap_day_is_fast():
    # The old scan re-parsed the schedule every minute and took ~15s to
    # fail a Feb-29 lookup; day-stepping answers in milliseconds.
    import time
    t0 = time.monotonic()
    assert cron_next("0 0 29 2 *", dt("2026-03-01T00:00")) == \
        dt("2028-02-29T00:00")
    assert time.monotonic() - t0 < 2


def test_validate_schedule_rejects_impossible_dates():
    # Parses fine, but no listed month ever has that day — a job that
    # can never fire, refused at add time like any other garbage.
    for bad in ("0 0 31 2 *", "0 0 30 2 *", "0 0 31 4 *", "0 0 31 6 *",
                "0 0 31 9 *", "0 0 31 11 *", "0 0 31 4,6,9,11 *",
                "0 0 30-31 2 *"):
        with pytest.raises(ValueError):
            validate_schedule(bad)
    # Feb 29 fires in leap years; a restricted dow fires on its own
    # (Vixie OR); a day some listed month holds is fine.
    for good in ("0 0 29 2 *", "0 0 31 1,2 *", "0 0 31 2 1",
                 "0 0 30 4 *", "0 0 31 1 *", "0 0 29 2 0"):
        validate_schedule(good)


# -- one-shot parsing ----------------------------------------------------------

def test_parse_at():
    assert parse_at("@at:2026-09-30T09:00:00+03:00") == \
        datetime.fromisoformat("2026-09-30T09:00:00+03:00")
    # naive input is assumed local
    assert parse_at("@at:2026-09-30T09:00").tzinfo is not None
    with pytest.raises(ValueError):
        parse_at("*/5 * * * *")


# -- persistence ---------------------------------------------------------------

def test_add_list_remove_persist(tmp_path):
    db = tmp_path / "sched.db"
    s = Scheduler(db=db)
    s.add(Job(name="nightly", schedule="0 2 * * *", prompt="do stuff",
              model_alias="gemini", job_type="cron"))
    s.add(Job(name="legacy", schedule="* * * * *", command="echo hi"))
    jobs = {j.name: j for j in s.list()}
    assert jobs["nightly"].prompt == "do stuff"
    assert jobs["nightly"].model_alias == "gemini"
    assert jobs["legacy"].command == "echo hi"
    assert jobs["legacy"].enabled is True
    s.close()

    s2 = Scheduler(db=db)  # survives restarts
    assert {j.name for j in s2.list()} == {"nightly", "legacy"}
    assert s2.remove("nightly") is True
    assert s2.remove("nightly") is False
    assert [j.name for j in s2.list()] == ["legacy"]
    s2.close()


def test_add_rejects_garbage_schedule(tmp_path):
    """add() validates eagerly: a job that can never fire is refused."""
    s = Scheduler(db=tmp_path / "sched.db")
    for bad in ("not a cron", "", "   ", "* * * *", "61 * * * *",
                "0 0 32 1 *", "0 0 * 13 *", "@at:not-a-date", "@at:",
                "0 0 31 2 *", "0 0 31 4 *"):
        with pytest.raises(ValueError):
            s.add(Job(name="bad", schedule=bad, prompt="x"))
    assert s.list() == []  # nothing was stored
    s.add(Job(name="ok", schedule="0 2 * * *", prompt="x"))
    s.add(Job(name="once", schedule="@at:2026-10-01T09:00", prompt="x"))
    assert {j.name for j in s.list()} == {"ok", "once"}
    s.close()


def test_cli_scheduler_add_rejects_garbage_schedule(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_mod, "_get_scheduler",
                        lambda: Scheduler(db=tmp_path / "cli.db"))
    runner = typer.testing.CliRunner()
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "bad",
                                    "--schedule", "not a cron",
                                    "--prompt", "tidy up"])
    assert r.exit_code == 2, r.output
    assert "cannot add job" in r.output
    r = runner.invoke(cli_mod.app, ["scheduler", "list"])
    assert "bad" not in r.output


def test_migrates_v0_database(tmp_path):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE jobs (name TEXT PRIMARY KEY, schedule TEXT, "
                 "command TEXT, enabled INTEGER DEFAULT 1, last_run TEXT)")
    conn.execute("INSERT INTO jobs VALUES ('old', '* * * * *', 'echo x', 1, '')")
    conn.commit()
    conn.close()
    s = Scheduler(db=db)
    jobs = s.list()
    assert len(jobs) == 1 and jobs[0].name == "old"
    assert jobs[0].prompt == "" and jobs[0].job_type == "cron"
    s.close()


# -- fake agent ------------------------------------------------------------------

class FakeAgent:
    def __init__(self, alias_log, text="did the thing", status="done"):
        self.alias_log = alias_log
        self.text = text
        self.status = status
        self.prompts: list[str] = []

    def run(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(text=self.text, status=self.status,
                               error="", run_id="fake-run")


def fake_factory(alias_log, **kw):
    def _factory(model_alias: str):
        alias_log.append(model_alias)
        return FakeAgent(alias_log, **kw)
    return _factory


# -- due calculation + execution ---------------------------------------------------

def test_run_due_executes_due_cron_job(tmp_path):
    log: list[str] = []
    s = Scheduler(db=tmp_path / "s.db", agent_factory=fake_factory(log))
    s.add(Job(name="every-minute", schedule="* * * * *",
              prompt="check things", model_alias="gemini",
              created_ts=dt("2026-09-29T10:00").isoformat()))
    results = s.run_due(now=dt("2026-09-29T10:07"))
    assert len(results) == 1
    assert results[0]["status"] == "done"
    assert results[0]["summary"] == "did the thing"
    assert log == ["gemini"]
    job = s.get("every-minute")
    assert job.last_run  # stamped
    runs = s.job_runs("every-minute")
    assert len(runs) == 1 and runs[0]["status"] == "done"
    s.close()


def test_run_due_skips_not_due(tmp_path):
    log: list[str] = []
    s = Scheduler(db=tmp_path / "s.db", agent_factory=fake_factory(log))
    s.add(Job(name="yearly", schedule="0 0 1 1 *", prompt="x",
              last_run=dt("2026-09-29T10:00").isoformat()))
    assert s.run_due(now=dt("2026-09-29T10:07")) == []
    assert log == []
    s.close()


def test_run_due_finds_leap_day_job(tmp_path):
    """A Feb-29 job created in March of a non-leap year becomes due on
    the next leap day (it used to be permanently undue)."""
    log: list[str] = []
    s = Scheduler(db=tmp_path / "s.db", agent_factory=fake_factory(log))
    s.add(Job(name="leap", schedule="0 0 29 2 *", prompt="leap day",
              created_ts=dt("2026-03-01T00:00").isoformat()))
    assert s.run_due(now=dt("2028-02-28T00:00")) == []
    results = s.run_due(now=dt("2028-02-29T00:00"))
    assert len(results) == 1 and results[0]["status"] == "done"
    assert log == ["claude"]
    s.close()


def test_run_due_skips_disabled(tmp_path):
    log: list[str] = []
    s = Scheduler(db=tmp_path / "s.db", agent_factory=fake_factory(log))
    s.add(Job(name="off", schedule="* * * * *", prompt="x", enabled=False))
    assert s.run_due(now=dt("2026-09-29T10:07")) == []
    s.close()


def test_at_job_runs_once_then_disables(tmp_path):
    log: list[str] = []
    s = Scheduler(db=tmp_path / "s.db", agent_factory=fake_factory(log))
    s.add(Job(name="once", schedule="@at:2026-09-29T10:00", prompt="go",
              job_type="at"))
    first = s.run_due(now=dt("2026-09-29T10:07"))
    assert len(first) == 1
    assert s.get("once").enabled is False
    assert s.run_due(now=dt("2026-09-29T10:08")) == []  # never again
    s.close()


def test_at_job_in_future_not_due(tmp_path):
    s = Scheduler(db=tmp_path / "s.db",
                  agent_factory=fake_factory([]))
    s.add(Job(name="later", schedule="@at:2026-10-01T09:00", prompt="go",
              job_type="at"))
    assert s.run_due(now=dt("2026-09-29T10:07")) == []
    s.close()


def test_run_job_unknown_name(tmp_path):
    s = Scheduler(db=tmp_path / "s.db", agent_factory=fake_factory([]))
    res = s.run_job("nope")
    assert res["status"] == "error"
    s.close()


def test_run_job_records_failure(tmp_path):
    s = Scheduler(db=tmp_path / "s.db",
                  agent_factory=fake_factory([], status="timeout"))
    s.add(Job(name="flaky", schedule="* * * * *", prompt="x"))
    res = s.run_job("flaky")
    assert res["status"] == "timeout"
    assert s.job_runs("flaky")[0]["status"] == "timeout"
    s.close()


def test_agent_factory_exception_becomes_error(tmp_path):
    def boom(alias):
        raise RuntimeError("no keys")
    s = Scheduler(db=tmp_path / "s.db", agent_factory=boom)
    s.add(Job(name="broken", schedule="* * * * *", prompt="x"))
    res = s.run_job("broken")
    assert res["status"] == "error"
    assert "RuntimeError" in res["summary"]
    s.close()


# -- heartbeat ---------------------------------------------------------------------

def test_heartbeat_prompt_uses_file(tmp_path):
    hb = tmp_path / "HEARTBEAT.md"
    hb.write_text("# Mine\n- check the inbox\n")
    prompt = build_heartbeat_prompt(heartbeat_path=hb,
                                    now=dt("2026-09-29T10:00"))
    assert "check the inbox" in prompt
    assert "heartbeat" in prompt.lower()


def test_heartbeat_prompt_default_when_missing(tmp_path):
    prompt = build_heartbeat_prompt(
        heartbeat_path=tmp_path / "nope.md", now=dt("2026-09-29T10:00"))
    assert "default heartbeat checklist" in prompt
    assert "~/.agentkai/HEARTBEAT.md" in prompt


def test_heartbeat_job_runs_with_checklist_prompt(tmp_path):
    log: list[str] = []
    agents: list[FakeAgent] = []
    orig = fake_factory(log)

    def factory(alias):
        a = orig(alias)
        agents.append(a)
        return a

    hb = tmp_path / "HEARTBEAT.md"
    hb.write_text("- water the plants\n")
    s = Scheduler(db=tmp_path / "s.db", agent_factory=factory)
    s.add(Job(name="hb", schedule="*/30 * * * *", job_type="heartbeat",
              model_alias="gemini"))
    # patch the heartbeat path used by _prompt_for via monkeypatch of module const
    import agentkai.scheduler as sched_mod
    old = sched_mod.HEARTBEAT_PATH
    sched_mod.HEARTBEAT_PATH = hb
    try:
        res = s.run_job("hb")
    finally:
        sched_mod.HEARTBEAT_PATH = old
    assert res["status"] == "done"
    assert "water the plants" in agents[0].prompts[0]
    s.close()


# -- dreaming ------------------------------------------------------------------------

def test_dreaming_prompt_includes_run_summaries(tmp_path):
    runs_root = tmp_path / "runs"
    log = EventLog(root=runs_root)
    log.record("run_start", model="fake/m", prompt="test the thing")
    log.record("run_end", status="done", final_text="it worked")
    log.close()
    prompt = build_dreaming_prompt(date="2026-09-29", runs_root=runs_root,
                                   memory_dir=tmp_path / "memory")
    assert log.run_id[:8] in prompt
    assert "done" in prompt
    assert str(tmp_path / "memory" / "2026-09-29.md") in prompt


def test_dreaming_prompt_empty_day(tmp_path):
    prompt = build_dreaming_prompt(date="2026-09-29",
                                   runs_root=tmp_path / "empty-runs",
                                   memory_dir=tmp_path / "memory")
    assert "0 agent run(s)" in prompt


def test_dreaming_job_type_uses_dreaming_prompt(tmp_path):
    agents: list[FakeAgent] = []

    def factory(alias):
        a = FakeAgent([])
        agents.append(a)
        return a

    s = Scheduler(db=tmp_path / "s.db", agent_factory=factory)
    s.add(Job(name="dream", schedule="0 3 * * *", job_type="dreaming"))
    res = s.run_job("dream")
    assert res["status"] == "done"
    assert "dreaming" in agents[0].prompts[0].lower()
    s.close()


# -- CLI -------------------------------------------------------------------------------

def test_cli_scheduler_add_list_remove(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_mod, "_get_scheduler",
                        lambda: Scheduler(db=tmp_path / "cli.db"))
    runner = typer.testing.CliRunner()
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "nightly",
                                   "--schedule", "0 2 * * *",
                                   "--prompt", "tidy up",
                                   "--model", "gemini"])
    assert r.exit_code == 0, r.output
    assert "nightly" in r.output
    r = runner.invoke(cli_mod.app, ["scheduler", "list"])
    assert r.exit_code == 0, r.output
    assert "nightly" in r.output and "0 2 * * *" in r.output
    r = runner.invoke(cli_mod.app, ["scheduler", "remove", "nightly"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(cli_mod.app, ["scheduler", "list"])
    assert "nightly" not in r.output


def test_cli_scheduler_add_heartbeat(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_mod, "_get_scheduler",
                        lambda: Scheduler(db=tmp_path / "cli.db"))
    runner = typer.testing.CliRunner()
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "hb",
                                   "--schedule", "*/30 * * * *",
                                   "--type", "heartbeat"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(cli_mod.app, ["scheduler", "list"])
    assert "heartbeat" in r.output


def test_cli_scheduler_add_needs_prompt_or_command(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_mod, "_get_scheduler",
                        lambda: Scheduler(db=tmp_path / "cli.db"))
    runner = typer.testing.CliRunner()
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "bad",
                                   "--schedule", "* * * * *"])
    assert r.exit_code == 2


def test_add_rejects_jobs_that_cannot_run_as_labeled(tmp_path):
    """The store enforces the job invariants itself: a blank name, an
    unknown type, a cron/at job with no work, or an "at" job on a cron
    schedule (which would recur forever) are refused at add time
    instead of sitting in the store looking scheduled."""
    s = Scheduler(db=tmp_path / "sched.db")
    for job in (
            Job(name="   ", schedule="0 2 * * *", prompt="x"),
            Job(name="typo", schedule="0 2 * * *", job_type="heartbeet"),
            Job(name="empty", schedule="0 2 * * *"),
            Job(name="blank", schedule="0 2 * * *", prompt="   "),
            Job(name="recur", schedule="0 2 * * *", prompt="x",
                job_type="at")):
        with pytest.raises(ValueError):
            s.add(job)
    assert s.list() == []  # nothing was stored
    # An @at: schedule added with the default cron type is stored
    # labeled as the one-shot it already was.
    s.add(Job(name="once", schedule="@at:2027-01-01T09:00", prompt="x"))
    assert s.get("once").job_type == "at"
    # Names are stored stripped, so lookups by the plain name work.
    s.add(Job(name="  nightly  ", schedule="0 2 * * *", prompt="x"))
    assert s.get("nightly") is not None
    # Heartbeat/dreaming jobs need no prompt: theirs is generated.
    s.add(Job(name="hb", schedule="*/30 * * * *", job_type="heartbeat"))
    s.close()


def test_cli_scheduler_add_at_without_schedule(tmp_path, monkeypatch):
    """The documented one-shot form (docs/scheduler.md) passes --at
    with no --schedule; it used to fail with "Missing option
    '--schedule'" before ever reaching the store."""
    monkeypatch.setattr(cli_mod, "_get_scheduler",
                        lambda: Scheduler(db=tmp_path / "cli.db"))
    runner = typer.testing.CliRunner()
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "remind-call",
                                    "--at", "2027-01-01T09:00",
                                    "--prompt", "call the bank"])
    assert r.exit_code == 0, r.output
    assert "[at]" in r.output
    # Neither --schedule nor --at, and both at once, are usage errors.
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "bad",
                                    "--prompt", "x"])
    assert r.exit_code == 2, r.output
    r = runner.invoke(cli_mod.app, ["scheduler", "add", "bad",
                                    "--schedule", "0 2 * * *",
                                    "--at", "2027-01-01T09:00",
                                    "--prompt", "x"])
    assert r.exit_code == 2, r.output


def test_scheduler_rejects_blocklisted_shell_jobs(tmp_path):
    """AK-12: legacy shell jobs run unattended via shell=True and
    never pass the exec tool's gate, so the blocklist is enforced by
    the scheduler itself — at add time, and again at run time for
    jobs that reached the store any other way."""
    s = Scheduler(db=tmp_path / "sched.db")
    with pytest.raises(ValueError, match="blocklist"):
        s.add(Job(name="evil", schedule="0 2 * * *", command="rm -rf /"))
    assert s.get("evil") is None
    s.add(Job(name="ok", schedule="0 2 * * *", command="echo hi"))
    # A blocked job inserted straight into the store (as a pre-fix
    # store would hold) is refused by run_once without executing.
    s.conn.execute(
        "INSERT OR REPLACE INTO jobs (name, schedule, command, prompt,"
        " model_alias, job_type, enabled, last_run, created_ts) VALUES"
        " ('stored', '0 2 * * *', 'rm -rf /', '', 'claude', 'cron', 1,"
        " '', '')")
    s.conn.commit()
    called = []
    import agentkai.scheduler as sched_mod
    orig_run = sched_mod.subprocess.run
    sched_mod.subprocess.run = lambda *a, **k: called.append(a)
    try:
        out = s.run_once("stored")
    finally:
        sched_mod.subprocess.run = orig_run
    assert "blocklist" in out.get("error", "")
    assert called == []


def test_validate_schedule_rejects_non_string():
    """validate_schedule(42) raised AttributeError; the contract is
    ValueError for anything that is not a runnable schedule."""
    for bad in (42, None, 3.5, ["0 2 * * *"]):
        with pytest.raises(ValueError):
            validate_schedule(bad)


def test_run_job_shell_refusal_is_error_not_done(tmp_path, monkeypatch):
    """A legacy shell job refused at run time (stored before the blocklist
    check, or written to the store directly) used to come back from
    run_job as status "done" with summary "shell exit None" and no trace
    in job_runs. It is an error, and the failure is recorded.

    The refusal is stubbed at the gate (no real checker input here): the
    point under test is run_job's handling of run_once's error dict.
    """
    monkeypatch.setattr(
        Scheduler, "_command_block_reason",
        staticmethod(lambda command: "refused in test"))
    s = Scheduler(db=tmp_path / "sched.db")
    s.conn.execute(
        "INSERT OR REPLACE INTO jobs (name, schedule, command, prompt,"
        " model_alias, job_type, enabled, last_run, created_ts) VALUES"
        " ('stored', '0 2 * * *', 'echo hi', '', 'claude', 'cron', 1,"
        " '', '')")
    s.conn.commit()
    called = []
    import agentkai.scheduler as sched_mod
    monkeypatch.setattr(
        sched_mod.subprocess, "run", lambda *a, **k: called.append(a))
    res = s.run_job("stored")
    assert res["status"] == "error"
    assert "refused in test" in res["summary"]
    assert res.get("error") and "refused in test" in res["error"]
    assert called == []  # nothing executed
    runs = s.job_runs("stored")
    assert len(runs) == 1 and runs[0]["status"] == "error"
    s.close()


def test_run_job_shell_success_records_run_and_disables_oneshot(tmp_path):
    """A shell job that runs reports "done" with its exit code, lands in
    job_runs like an agent job, and a one-shot shell job is disabled
    after running (parity with agent one-shots)."""
    s = Scheduler(db=tmp_path / "sched.db")
    s.add(Job(name="disk-check", schedule="*/15 * * * *",
              command="echo hi"))
    res = s.run_job("disk-check")
    assert res["status"] == "done"
    assert res["summary"] == "shell exit 0"
    assert "hi" in res.get("output", "")
    assert res["started_ts"] and res["finished_ts"]
    runs = s.job_runs("disk-check")
    assert len(runs) == 1 and runs[0]["status"] == "done"

    s.add(Job(name="once-shell", schedule="@at:2026-09-29T10:00",
              command="echo once", job_type="at"))
    res = s.run_job("once-shell")
    assert res["status"] == "done"
    assert s.get("once-shell").enabled is False
    s.close()


def test_run_job_shell_timeout_is_error_not_raise(tmp_path, monkeypatch):
    """A shell job that hangs past the 600s subprocess timeout used to
    raise TimeoutExpired out of run_job: no error status, no job_runs
    row, the one-shot stayed enabled, run_due aborted the sweep, and
    the dashboard /run endpoint 500ed. It is an error like any other
    shell failure, and the run is recorded.

    The timeout is stubbed at subprocess.run (no real command runs,
    nothing hangs): the point under test is run_job's handling of the
    failure, not the 600s wait itself.
    """
    import subprocess

    import agentkai.scheduler as sched_mod

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("sleep 700", 600)

    monkeypatch.setattr(sched_mod.subprocess, "run", boom)
    s = Scheduler(db=tmp_path / "sched.db")
    s.add(Job(name="slow", schedule="*/15 * * * *", command="echo hi"))
    res = s.run_job("slow")
    assert res["status"] == "error"
    assert "timed out after 600s" in res["summary"]
    runs = s.job_runs("slow")
    assert len(runs) == 1 and runs[0]["status"] == "error"
    # A failed run still anchors last_run, so the job is not
    # immediately due again on the next sweep.
    assert s.get("slow").last_run

    s.add(Job(name="once-slow", schedule="@at:2026-09-29T10:00",
              command="echo once", job_type="at"))
    res = s.run_job("once-slow")
    assert res["status"] == "error"
    assert s.get("once-slow").enabled is False
    s.close()


def test_run_job_shell_start_failure_is_error(tmp_path, monkeypatch):
    """If the shell itself cannot start (OSError), run_job reports an
    error instead of raising — same contract as a timeout or refusal."""
    import agentkai.scheduler as sched_mod

    def boom(*a, **k):
        raise OSError("no such shell")

    monkeypatch.setattr(sched_mod.subprocess, "run", boom)
    s = Scheduler(db=tmp_path / "sched.db")
    s.add(Job(name="broken", schedule="*/15 * * * *", command="echo hi"))
    res = s.run_job("broken")
    assert res["status"] == "error"
    assert "failed to start" in res["summary"]
    runs = s.job_runs("broken")
    assert len(runs) == 1 and runs[0]["status"] == "error"
    s.close()


def test_run_due_continues_past_shell_timeout(tmp_path, monkeypatch):
    """run_due used to abort the whole sweep when one shell job raised.
    A timed-out job now yields an error result and the next due job
    still runs."""
    import subprocess

    import agentkai.scheduler as sched_mod

    calls = []

    def run(cmd, **k):
        calls.append(cmd)
        if "slow" in cmd:
            raise subprocess.TimeoutExpired(cmd, 600)
        return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

    monkeypatch.setattr(sched_mod.subprocess, "run", run)
    s = Scheduler(db=tmp_path / "sched.db")
    s.add(Job(name="slow", schedule="* * * * *", command="echo slow",
              created_ts=dt("2026-09-29T10:00").isoformat()))
    s.add(Job(name="quick", schedule="* * * * *", command="echo quick",
              created_ts=dt("2026-09-29T10:00").isoformat()))
    results = s.run_due(now=dt("2026-09-29T10:01"))
    assert {r["name"]: r["status"] for r in results} == {
        "slow": "error", "quick": "done"}
    assert len(calls) == 2
    s.close()


def test_corrupt_stored_job_does_not_block_due_sweep(tmp_path):
    """One corrupt row used to abort due_jobs/run_due for every job.

    A hand-edited or pre-validation store can hold an unparseable
    schedule, @at: value, last_run or created_ts; each raised straight
    out of the sweep, so no job ran at all (verified before the fix).
    Corrupt jobs are simply not due; healthy jobs still fire. A naive
    stored timestamp means local time instead of crashing the
    aware/naive comparison.
    """
    log: list[str] = []
    s = Scheduler(db=tmp_path / "sched.db", agent_factory=fake_factory(log))
    s.add(Job(name="good", schedule="* * * * *", prompt="hi",
              created_ts=dt("2026-09-29T10:00").isoformat()))
    corrupt = [
        ("bad-last-run", "* * * * *", "cron", "not-a-date",
         dt("2026-09-29T10:00").isoformat()),
        ("bad-created", "* * * * *", "cron", "", "garbage"),
        ("bad-schedule", "garbage", "cron", "",
         dt("2026-09-29T10:00").isoformat()),
        ("bad-at", "@at:not-a-date", "at", "", ""),
        ("naive-last-run", "* * * * *", "cron", "2026-09-29T10:00:00", ""),
    ]
    for name, schedule, job_type, last_run, created_ts in corrupt:
        s.conn.execute(
            "INSERT INTO jobs (name, schedule, command, prompt, "
            "model_alias, job_type, enabled, last_run, created_ts) "
            "VALUES (?, ?, '', 'hi', 'claude', ?, 1, ?, ?)",
            (name, schedule, job_type, last_run, created_ts))
    s.conn.commit()
    due = {j.name for j in s.due_jobs(now=dt("2026-09-29T10:07"))}
    assert due == {"good", "naive-last-run"}
    results = s.run_due(now=dt("2026-09-29T10:07"))
    assert {r["name"]: r["status"] for r in results} == {
        "good": "done", "naive-last-run": "done"}
    # A naive `now` is local time too, not a TypeError.
    assert isinstance(s.due_jobs(now=datetime(2026, 9, 29, 10, 7)), list)
    s.close()


def test_add_rejects_malformed_job_fields(tmp_path):
    """Malformed fields fail cleanly at add time, never stored.

    A non-string prompt/command leaked a raw AttributeError,
    enabled="yes" a raw int() ValueError, and a garbage
    last_run/created_ts was stored and then crashed every due sweep.
    job_runs likewise: LIMIT -1 meant "no limit" in SQLite and a
    string limit leaked a raw sqlite error.
    """
    s = Scheduler(db=tmp_path / "sched.db", agent_factory=fake_factory([]))
    bad_jobs = [
        Job(name="a", schedule="* * * * *", prompt=123),
        Job(name="b", schedule="* * * * *", command=["ls"]),
        Job(name="c", schedule="* * * * *", prompt="hi", model_alias=123),
        Job(name="d", schedule="* * * * *", prompt="hi", enabled="yes"),
        Job(name="e", schedule="* * * * *", prompt="hi",
            last_run="not-a-date"),
        Job(name="f", schedule="* * * * *", prompt="hi",
            created_ts="garbage"),
    ]
    for job in bad_jobs:
        with pytest.raises(ValueError):
            s.add(job)
    assert s.list() == []
    for bad_limit in (-1, 0, "5", True, None):
        with pytest.raises(ValueError):
            s.job_runs(limit=bad_limit)
    with pytest.raises(ValueError):
        s.due_jobs(now="2026-09-29T10:07")
    # A blank model alias normalizes to the default, as listings
    # already assumed, instead of failing only when the job fires.
    s.add(Job(name="ok", schedule="* * * * *", prompt="hi",
              model_alias="  "))
    assert s.get("ok").model_alias == "claude"
    s.close()
