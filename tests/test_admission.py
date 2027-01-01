"""Exercise the old receipt schema and the new request boundary on the same disk."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event

import pytest

from engine.jobs import Supervisor


def test_upgrade_rollback_and_uncertain_writer(tmp_path):
    path = tmp_path / "receipts.sqlite3"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute(
            "CREATE TABLE receipts (chat TEXT, token TEXT, id TEXT PRIMARY KEY, state TEXT, UNIQUE(chat,token))"
        )
        con.execute("INSERT INTO receipts VALUES('chat','write','old','started')")
    calls = []

    def work(*args):
        calls.append("write")
        return {"ok": True, "output": "private output"}

    def start(pool, scope):
        return pool.submit("chat", "write", 1, 1, work, writer="/project", scope=scope)

    pool = Supervisor(path)
    assert start(pool, "a") == ("old", "pending")
    assert pool.get("chat", "old", 0)["state"] == "uncertain" and not calls
    assert pool.clear("chat", "old")
    first, origin = start(pool, "a")
    assert origin == "new" and pool.get("chat", first, 5)["ok"]
    restart = Supervisor(path)
    assert start(restart, "a") == (first, "duplicate")
    assert not restart.get("chat", first, 0)["ok"]
    second, origin = start(restart, "b")
    assert origin == "new" and restart.get("chat", second, 5)["ok"]
    assert first != second and start(restart, "a") == (first, "duplicate")
    # 0.3 looks up the plain task fingerprint. It must still find a fence.
    with closing(sqlite3.connect(path)) as con:
        assert con.execute(
            "SELECT id FROM receipts WHERE chat='chat' AND token='write'"
        ).fetchone() == (second,)
        assert "private output" not in str(list(con.iterdump()))
    assert len(calls) == 2


def test_concurrent_retries_have_one_owner(tmp_path):
    path = tmp_path / "db"
    pools = [Supervisor(path) for _ in range(2)]
    start = Barrier(2, timeout=10)
    ready, release = Event(), Event()
    calls = []

    def work(*args):
        calls.append(1)
        ready.set()
        assert release.wait(10)
        return {"ok": True}

    def submit(pool):
        start.wait()
        return pool.submit(
            "chat", "write", 1, 1, work, writer="/project", scope="request"
        )

    try:
        with ThreadPoolExecutor(2) as workers:
            receipts = list(workers.map(submit, pools))
        assert ready.wait(5)
        assert receipts[0][0] == receipts[1][0]
        assert sorted(r[1] for r in receipts) == ["duplicate", "new"]
        assert calls == [1]
    finally:
        release.set()
    owner = next(
        pool for pool, (_, kind) in zip(pools, receipts, strict=True) if kind == "new"
    )
    assert owner.get("chat", receipts[0][0], 5)["ok"]


def test_receipt_contention_precedes_budget_charge(tmp_path, monkeypatch):
    path = tmp_path / "receipts"
    pool = Supervisor(path)
    connect = sqlite3.connect
    charges = []

    def submit(scope, charge):
        return pool.submit(
            "chat", "task", 1, 1, lambda *_: {"ok": True}, scope=scope, charge=charge
        )

    jid, _ = submit("old", None)
    assert pool.get("chat", jid, 5)["ok"]
    with closing(connect(path)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT token FROM receipts").fetchall() == [("task",)]
        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", lambda p: connect(p, timeout=0))
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                submit("new", lambda: charges.append(1))
        assert not charges
        reader.rollback()
        assert submit("new", lambda: "exhausted") == (None, "exhausted")
        assert reader.execute("SELECT token,id FROM receipts").fetchall() == [
            ("task", jid)
        ]
        assert reader.execute("SELECT id FROM requests").fetchall() == [(jid,)]
    new, origin = submit("new", lambda: charges.append(1))
    assert origin == "new" and pool.get("chat", new, 5)["ok"] and charges == [1]


def test_supervisor_lock_consumes_wait_window(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from engine import jobs

    pool = Supervisor(tmp_path / "db")
    release = Event()
    jid = pool.submit("chat", "token", 1, 1, lambda *a: release.wait() and {"ok": True})
    try:
        clock = SimpleNamespace(now=1.0)
        monkeypatch.setattr(jobs, "time", SimpleNamespace(monotonic=lambda: clock.now))
        monkeypatch.setattr(pool, "_expire", lambda: setattr(clock, "now", 3.0))

        def fail(*args):
            raise AssertionError("wait started after budget exhaustion")

        monkeypatch.setattr(pool.jobs[jid].done, "wait", fail)
        assert pool.get("chat", jid, 1)["state"] == "running"
    finally:
        monkeypatch.undo()
        release.set()
        assert pool.get("chat", jid, 5)["ok"]
