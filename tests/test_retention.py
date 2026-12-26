import sqlite3
from contextlib import closing
from threading import Event

import pytest

from engine.jobs import Supervisor


def test_profile_opt_in_survives_restart_and_is_strict(tmp_path):
    db = tmp_path / "receipts"
    first, second = Supervisor(db), Supervisor(db)
    assert first.retention() == {"save": False, "has_saved": False}
    with pytest.raises(ValueError):
        second.retention(1)
    assert first.retention(True) == {"save": True, "has_saved": False}
    assert second.retention() == first.retention() == Supervisor(db).retention()
    assert not Supervisor(tmp_path / "other").retention()["save"]
    assert second.retention(False) == {"save": False, "has_saved": False}
    assert not first.retention()["save"]


def work(*args):
    return {"ok": True, "output": "PRIVATE_OUTPUT"}


def test_opt_in_keeps_only_aggregates_and_preserves_receipts(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    old = pool.submit("a", "old", 1, 1, work)
    assert pool.get("a", old, 5)["ok"]
    pool.retention(True)
    route = {
        "lead": "Claude Opus 5.6 [1m]",
        "lead_effort": "high",
        "executor": "neo",
        "effort": "low",
    }
    jid = pool.submit(
        "a",
        "new",
        1,
        2,
        work,
        writer="/PRIVATE_WORKSPACE",
        route=dict(route, admission_id="PRIVATE_ID"),
        goals=("PRIVATE_GOAL",),
        titles=("PRIVATE_TITLE",),
        prefix="PRIVATE_PREFIX",
    )
    live = pool.get("a", jid, 5)
    assert live["ok"] and live["summary"]["route"] == route
    pool.close()
    other = Supervisor(db)
    assert other.retention(False) == {"save": False, "has_saved": True}
    assert "summary" not in other.get("a", old, 0)
    saved = other.get("a", jid, 0)
    assert saved["availability"] == "summary_only" and saved["items"] == []
    assert saved["ended_at"] == live["ended_at"] and saved["summary"] == live["summary"]
    assert not saved["ok"] and "results" not in saved
    assert "error" in other.detail("a", jid, 0)
    assert other.get("b", jid, 0) == {"error": "Unknown job."}
    assert other.submit("a", "new", 1, 2, work) == jid
    with closing(sqlite3.connect(db)) as con:
        assert "PRIVATE" not in "\n".join(con.iterdump())
        assert con.execute("SELECT count(*) FROM summaries").fetchone() == (1,)


@pytest.mark.parametrize("initial", [True, False])
def test_opt_in_must_cover_the_whole_batch(tmp_path, initial):
    db = tmp_path / "receipts"
    pool, second = Supervisor(db), Supervisor(db)
    pool.retention(initial)
    release = Event()

    def run(*args):
        release.wait()
        return {"ok": True}

    jid = pool.submit("a", "once", 1, 2, run)
    try:
        second.retention(False)
        second.retention(True)
    finally:
        release.set()
    assert pool.get("a", jid, 5)["ok"]
    assert "summary" not in second.get("a", jid, 0)
    assert second.retention() == {"save": True, "has_saved": False}


@pytest.mark.parametrize("action", ["ABORT", "ROLLBACK"])
def test_archive_failure_never_rolls_back_the_receipt(tmp_path, action):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    pool.retention(True)
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "CREATE TRIGGER refuse BEFORE INSERT ON summaries "
            f"BEGIN SELECT RAISE({action}, 'PRIVATE_FAILURE'); END"
        )
    jid = pool.submit("a", "once", 1, 1, lambda *_: {"ok": True})
    row = pool.get("a", jid, 5)
    assert row["ok"] and row["save_failed"] is True and "PRIVATE" not in str(row)
    assert pool.recent("a")[0]["save_failed"]
    assert pool.activity("a")["jobs"][0]["save_failed"]
    other = Supervisor(db)
    state = other.get("a", jid, 0)
    assert state["state"] == "complete" and "summary" not in state
    assert other.submit("a", "once", 1, 1, work) == jid


def test_receipts_require_history_and_never_invent_zeroes(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    old = pool.submit("a", "old", 1, 1, work)
    assert pool.get("a", old, 5)["ok"]
    pool.retention(True)
    saved = pool.submit("a", "saved", 1, 1, work)
    summary = pool.get("a", saved, 5)["summary"]
    release = Event()
    try:
        pending = pool.submit(
            "a", "writing", 1, 1, lambda *_: release.wait() and work()
        )
        other = Supervisor(db)
        plain = other.activity("a")["jobs"]
        assert plain == []  # A 0.3 client cannot distinguish summaries from live tasks.
        for rows in (other.activity("a", history=True)["jobs"], other.recent("a")):
            assert [r["job_id"] for r in rows] == [pending, saved, old]
            assert [r["availability"] for r in rows] == [
                "uncertain",
                "summary_only",
                "receipt",
            ]
            assert rows[1]["summary"] == summary and rows[1]["ended_at"] > 0
            assert all(r["items"] == [] for r in rows)
            for row in (rows[0], rows[2]):
                assert not set(row) & {"total", "completed", "summary", "ended_at"}
                assert (
                    other.get("a", row["job_id"], 0)["availability"]
                    == row["availability"]
                )
        assert not other.activity("b", history=True)["jobs"] and not other.recent("b")
        assert len(pool.activity("a", history=True)["jobs"]) == 3
    finally:
        release.set()
    assert pool.get("a", pending, 5)["ok"]


def test_purge_keeps_current_preference_receipts_and_in_memory_results(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    assert pool.purge() == {"save": False, "has_saved": False}
    pool.retention(True)
    ids = {chat: pool.submit(chat, "x", 1, 1, work) for chat in ("a", "b")}
    for chat, jid in ids.items():
        assert pool.get(chat, jid, 5)["ok"]
    other = Supervisor(db)
    assert other.purge() == {"save": True, "has_saved": False}
    for chat, jid in ids.items():
        assert pool.get(chat, jid, 0)["ok"]
        assert other.get(chat, jid, 0)["availability"] == "receipt"
        assert other.submit(chat, "x", 1, 1, work) == jid
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("SELECT COUNT(*) FROM summaries").fetchone() == (0,)


@pytest.mark.parametrize("cleanup", ["open", "write"])
def test_thirty_days_filter_before_cleanup_and_remove_only_aggregates(
    tmp_path, cleanup
):
    import time

    db = tmp_path / "receipts"
    pool, reader = Supervisor(db), Supervisor(db)
    pool.retention(True)
    jid = pool.submit("a", "once", 1, 1, work)
    assert pool.get("a", jid, 5)["ok"]
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("UPDATE summaries SET ended=?", (time.time() - 29 * 86400,))
    assert reader.get("a", jid, 0)["availability"] == "summary_only"
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("UPDATE summaries SET ended=?", (time.time() - 30 * 86400,))
    assert reader.get("a", jid, 0)["availability"] == "receipt"
    assert not reader.retention()["has_saved"] and not reader.activity("a")["jobs"]
    if cleanup == "open":
        Supervisor(db)
    else:
        next_id = pool.submit("a", "next", 1, 1, work)
        assert pool.get("a", next_id, 5)["ok"]
    with closing(sqlite3.connect(db)) as con:
        assert not con.execute("SELECT 1 FROM summaries WHERE jid=?", (jid,)).fetchone()
    assert reader.submit("a", "once", 1, 1, work) == jid


def test_route_cannot_smuggle_paths_secrets_or_private_fields_into_summaries(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    pool.retention(True)
    route = {
        "lead": "token=PRIVATE",
        "lead_effort": "PRIVATE",
        "executor": "/home/PRIVATE/models",
        "effort": "high",
        "admission_id": "PRIVATE_ADMISSION",
        "notes": "PRIVATE",
    }
    jid = pool.submit("a", "x", 1, 1, work, route=route)
    live = pool.get("a", jid, 5)
    assert live["summary"]["route"] == {"effort": "high"}
    assert Supervisor(db).get("a", jid, 0)["summary"] == live["summary"]
    with closing(sqlite3.connect(db)) as con:
        assert "PRIVATE" not in "\n".join(con.iterdump())


def test_broken_optional_schema_does_not_disable_execution_or_receipts(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    with closing(sqlite3.connect(db)) as con:
        con.execute("CREATE TABLE optin (incompatible TEXT)")
        con.execute("CREATE TABLE summaries (incompatible TEXT)")
    jid = pool.submit("a", "x", 1, 1, work)
    live = pool.get("a", jid, 5)
    assert live["ok"] and live["save_failed"]
    other = Supervisor(db)
    assert other.submit("a", "x", 1, 1, work) == jid
    assert other.get("a", jid, 0)["availability"] == "receipt"
    assert other.recent("a")[0]["state"] == "complete"
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("INSERT INTO receipts VALUES('a','write','uncertain','started')")
    assert other.submit("a", "write", 1, 1, work, writer="/project", scope="next") == (
        "uncertain",
        "pending",
    )
    assert not other.clear("b", "uncertain")
    assert other.clear("a", "uncertain")
    fresh, origin = other.submit(
        "a", "write", 1, 1, work, writer="/project", scope="next"
    )
    assert origin == "new" and other.get("a", fresh, 5)["ok"]
    assert other.get("a", jid, 0)["availability"] == "receipt"


def test_clearing_a_receipt_removes_only_its_own_aggregate(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    pool.retention(True)
    a, b = [pool.submit(chat, "x", 1, 1, work) for chat in ("a", "b")]
    assert pool.get("a", a, 5)["ok"] and pool.get("b", b, 5)["ok"]
    other = Supervisor(db)
    assert not other.clear("b", a)
    assert other.clear("a", a)
    assert other.get("b", b, 0)["availability"] == "summary_only"
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("SELECT jid FROM summaries").fetchall() == [(b,)]


def test_optional_encoding_failure_preserves_receipt_and_drains_queue(tmp_path):
    # SQLite cannot encode an integer larger than signed 64-bit, but the
    # scheduler itself does not need to store its configured limit on disk.
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    pool.retention(True)
    release = Event()
    jid = pool.submit("a", "x", 1, 2**70, lambda *_: release.wait() and work())
    try:
        second = pool.submit("a", "y", 1, 1, work)
        assert pool.get("a", second, 0)["summary"]["queued"] == 1
    finally:
        release.set()
    row = pool.get("a", jid, 5)
    assert row["ok"] and row["save_failed"]
    assert pool.get("a", second, 5)["ok"]
    assert Supervisor(db).get("a", jid, 0)["state"] == "complete"


def test_ignored_archive_insert_is_not_reported_as_saved(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    pool.retention(True)
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "CREATE TRIGGER skip BEFORE INSERT ON summaries BEGIN SELECT RAISE(IGNORE); END"
        )
    jid = pool.submit("a", "once", 1, 1, work)
    assert pool.get("a", jid, 5)["save_failed"]
    assert Supervisor(db).get("a", jid, 0)["state"] == "complete"


def test_locked_history_cannot_hide_available_results(tmp_path):
    db = tmp_path / "receipts"
    pool, reader = Supervisor(db), Supervisor(db)
    pool.retention(True)
    jid = pool.submit("a", "x", 1, 1, work)
    summary = pool.get("a", jid, 5)["summary"]
    with closing(sqlite3.connect(db)) as con:
        con.execute("BEGIN EXCLUSIVE")
        assert pool.recent("a")[0]["summary"] == summary
        assert pool.activity("a", history=True)["jobs"][0]["summary"] == summary
        assert not pool.recent("b")
        assert "Do not retry" in reader.get("a", jid, 0)["error"]
    assert reader.get("a", jid, 0)["summary"] == summary


def test_revocation_does_not_depend_on_aggregate_schema(tmp_path):
    db = tmp_path / "receipts"
    pool = Supervisor(db)
    pool.retention(True)
    with closing(sqlite3.connect(db)) as con:
        con.execute("DROP TABLE summaries")
        con.execute("CREATE TABLE summaries (incompatible TEXT)")
    assert pool.retention(False) == {"save": False, "has_saved": False}
    jid = pool.submit("a", "later", 1, 1, work)
    row = pool.get("a", jid, 5)
    assert row["ok"] and not row.get("save_failed")


def test_activity_does_not_mislabel_concurrent_admission(tmp_path, monkeypatch):
    from engine import summary

    pool = Supervisor(tmp_path / "receipts")
    release = Event()
    original = summary.history
    admitted = []

    def history(*args, **kwargs):
        if not admitted:
            admitted.append(
                pool.submit("a", "worker", 1, 1, lambda *_: release.wait() and work())
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(summary, "history", history)
    try:
        # The first snapshot may predate admission; it must never invent an
        # uncertain receipt for a live, controllable job.
        rows = pool.activity("a", history=True)["jobs"]
        assert not rows or (
            len(rows) == 1 and rows[0]["state"] == "running" and rows[0]["items"]
        ), rows
        (live,) = pool.activity("a", history=True)["jobs"]
        assert (
            live["job_id"] == admitted[0]
            and live["state"] == "running"
            and live["items"]
        )
    finally:
        release.set()
    assert pool.get("a", admitted[0], 5)["ok"]
