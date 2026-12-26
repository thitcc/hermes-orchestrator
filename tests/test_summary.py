from threading import Event

import pytest

from engine import jobs


def test_mixed_outcomes_share_one_summary(tmp_path):
    pool = jobs.Supervisor(tmp_path / "receipts")
    results = [
        {"ok": True},
        {"ok": True, "warning": "check", "output": "usable"},
        {"ok": False, "code": "review_required"},
        {"ok": False, "code": "interrupted"},
        {"ok": False, "code": "cancelled"},
    ]
    route = {
        "lead": "GPT-6.3 Astra",
        "lead_effort": "high",
        "executor": "neon",
        "effort": "low",
    }
    jid = pool.submit(
        "a",
        "x",
        5,
        3,
        lambda i, *_: results[i],
        route=dict(route, admission_id="private"),
    )
    row = pool.get("a", jid, 5)
    summary = row["summary"]
    assert summary["route"] == route
    assert row["state"] == "complete" and not row["ok"]
    assert row["completed"] == summary["total"] == sum(summary["counts"].values()) == 5
    assert summary["counts"] == {
        "completed": 1,
        "warning": 1,
        "failed": 1,
        "cancelled": 1,
        "interrupted": 1,
    }
    assert not summary["stop_requested"]
    assert pool.detail("a", jid, 1)["output"] == "usable"
    assert (
        pool.activity("a")["jobs"][0]["summary"]
        == pool.recent("a")[0]["summary"]
        == summary
    )


@pytest.mark.parametrize("n, cap", [(12, 10), (5, 2)])
def test_measured_concurrency_and_order(tmp_path, n, cap):
    pool = jobs.Supervisor(tmp_path / "receipts")
    entered, release = [Event() for _ in range(n)], [Event() for _ in range(n)]
    ends = []

    def run(i, stop, progress):
        entered[i].set()
        release[i].wait()
        ends.append(i)
        return {"ok": True, "output": i}

    try:
        jid = pool.submit("a", "one", n, cap, run)
        assert all(e.wait(3) for e in entered[:cap])
        assert not any(e.is_set() for e in entered[cap:])
        live = pool.get("a", jid, 0)["summary"]
        assert live["peak"] == live["running"] == live["limit"] == cap
        assert live["queued_initial"] == live["queued"] == n - cap
        for i in range(cap, n):
            release[i - 1].set()
            assert entered[i].wait(3)
    finally:
        for event in release:
            event.set()
    row = pool.get("a", jid, 5)
    summary = row["summary"]
    assert summary["peak"] == cap and summary["queued_initial"] == n - cap
    assert summary["running"] == summary["queued"] == summary["stopping"] == 0
    assert summary["counts"]["completed"] == n and ends[0] != 0
    assert [v["output"] for v in row["results"]] == list(range(n))


def test_writer_queue_wait_is_part_of_frozen_batch_time(tmp_path, monkeypatch):
    from types import SimpleNamespace

    clock = SimpleNamespace(tick=1.0, time=lambda: 1730000000.0)
    clock.monotonic = lambda: clock.tick
    monkeypatch.setattr(jobs, "time", clock)
    pool = jobs.Supervisor(tmp_path / "receipts")
    entered, release = Event(), Event()

    def write(*args):
        entered.set()
        release.wait()
        return {"ok": True}

    try:
        pool.submit("a", "one", 1, 3, write, writer="/work")
        assert entered.wait(3)
        jid = pool.submit("a", "two", 1, 3, write, writer="/work/sub")
        clock.tick += 2
        live = pool.get("a", jid, 0)["summary"]
        assert live["queued_initial"] == live["queued"] == 1 and live["peak"] == 0
        assert live["elapsed_ms"] == 2000
    finally:
        release.set()
    assert pool.jobs[jid].done.wait(3)
    clock.tick += 1
    row = pool.get("a", jid, 0)
    assert row["summary"]["elapsed_ms"] == 2000 and row["summary"]["peak"] == 1
    assert row["ended_at"] == clock.time()


@pytest.mark.parametrize("whole", [True, False])
def test_requested_stop_survives_late_success(tmp_path, whole):
    pool = jobs.Supervisor(tmp_path / "receipts")
    entered, release = Event(), Event()
    seen = []

    def run(i, stop, progress):
        seen.append(i)
        entered.set()
        release.wait()
        return {"ok": True}

    try:
        jid = pool.submit("a", "stop", 2, 1, run)
        assert entered.wait(3)
        assert "error" in pool.cancel_one("b", jid, 0)
        if whole:
            assert pool.cancel("a", jid)["state"] == "stopping"
        else:
            assert pool.cancel_one("a", jid, 1)["state"] == "cancelled"
            assert pool.cancel_one("a", jid, 0)["state"] == "stopping"
        live = pool.get("a", jid, 0)["summary"]
        assert (
            live["stop_requested"]
            and live["stopping"] == live["counts"]["cancelled"] == 1
        )
        assert live["running"] == live["queued"] == 0
    finally:
        release.set()
    row = pool.get("a", jid, 5)
    assert seen == [0] and row["summary"]["counts"]["completed"] == 1
    assert row["state"] == ("cancelled" if whole else "complete")
    items = pool.activity("a")["jobs"][0]["items"]
    assert [item["state"] for item in items] == ["completed", "cancelled"]
    assert all(item["stop_requested"] for item in items)
    assert pool.get("a", jid, 0)["summary"] == row["summary"]


def test_failed_thread_start_never_counts_as_concurrency(tmp_path, monkeypatch):
    pool = jobs.Supervisor(tmp_path / "receipts")

    def fail(*args):
        raise RuntimeError("private error")

    monkeypatch.setattr(jobs.Thread, "start", fail)
    jid = pool.submit("a", "x", 1, 2, fail)
    row = pool.get("a", jid, 0)
    assert row["summary"]["peak"] == 0 and row["summary"]["counts"]["failed"] == 1
    assert "private error" not in str(row)
    pool.cancel_one("a", jid, 0)
    assert not pool.activity("a")["jobs"][0]["items"][0]["stop_requested"]
