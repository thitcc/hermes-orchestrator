from threading import Barrier, Event

from engine import jobs, plugin


def test_wait_yields_before_either_host_deadline(monkeypatch):
    from agent import tool_executor

    for concurrent, sequential in [(40, 10), (5, 40), (None, 5), (0, None), (600, 600)]:
        monkeypatch.setattr(
            tool_executor, "_resolve_concurrent_tool_timeout", lambda c=concurrent: c
        )
        monkeypatch.setattr(
            tool_executor, "_resolve_sequential_tool_timeout", lambda s=sequential: s
        )
        seconds = jobs.window()
        assert 0 < seconds <= 240
        assert all(seconds < limit for limit in (concurrent, sequential) if limit)


def test_parallel_order_scope_and_duplicate(tmp_path):
    assert hasattr(plugin, "Supervisor")
    pool = plugin.Supervisor(tmp_path / "jobs")
    ready, release, seen = Barrier(3, timeout=4), Event(), []

    def run(i, cancel, progress):
        seen.append(i)
        if i < 2:
            ready.wait()
            assert release.wait(4)
        return {"ok": True, "output": str(i)}

    job = pool.submit("chat", "first", 3, 2, run)
    ready.wait()
    second = pool.submit("chat", "second", 1, 2, lambda *a: seen.append(99))
    assert pool.submit("chat", "first", 3, 2, run) == job
    assert pool.get("chat", job, 0)["state"] == "running"
    assert "error" in pool.get("other", job, 0)
    assert sorted(seen) == [0, 1]
    assert pool.get(
        "other", pool.submit("other", "first", 1, 1, lambda *a: {"ok": True}), 2
    )["ok"]
    assert pool.cancel("chat", second)["state"] == "cancelled"
    release.set()
    assert [v["output"] for v in pool.get("chat", job, 3)["results"]] == ["0", "1", "2"]
    assert sorted(seen) == [0, 1, 2]


def test_stop_and_restart_fence(tmp_path):
    assert hasattr(plugin, "Supervisor")
    path = tmp_path / "jobs"
    pool = plugin.Supervisor(path)
    entered, release, stopped = Event(), Event(), Event()

    def run(i, cancel, progress):
        assert i == 0
        entered.set()
        if cancel.wait(3):
            stopped.set()
        release.wait(4)
        return {"ok": False}

    job = pool.submit("a", "request", 2, 1, run)
    assert entered.wait(3)
    other = plugin.Supervisor(path)
    assert other.submit("a", "request", 2, 1, run) == job
    assert other.get("a", job, 0)["state"] == "uncertain"
    assert pool.cancel("a", job)["state"] == "stopping"
    assert stopped.wait(2)
    release.set()
    assert pool.get("a", job, 3)["state"] == "cancelled"
    assert pool.get("a", job, 0)["results"][1]["code"] == "cancelled"


def test_nested_writes_and_limit(tmp_path):
    pool = plugin.Supervisor(tmp_path / "receipts")
    release = Event()

    def writer(*args):
        release.wait(2)
        return {"ok": True}

    first = pool.submit("a", "first", 1, 2, writer, "/work")
    second = pool.submit("b", "other", 1, 2, writer, "/work/sub")
    try:
        assert pool.get("b", second, 0)["active"] == 0
        assert not pool.clear("a", first)
    finally:
        release.set()
    assert pool.get("a", first, 3)["ok"]
    assert pool.get("b", second, 3)["ok"]
    assert pool.clear("a", first)
