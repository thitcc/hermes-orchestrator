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


def test_activity_history_and_events_keep_all_live_jobs(tmp_path):
    pool = jobs.Supervisor(tmp_path / "receipts")
    release = Event()

    def run(i, stop, progress):
        for n in range(100):
            progress("execution", n)
        progress("secret", "hidden")
        return {"ok": True}

    entered = Event()

    def sentinel(*args):
        entered.set()
        release.wait()  # Only the snapshot owner can release the sentinel.
        return {"ok": True}

    first = pool.submit("A", "live", 1, 2, sentinel)
    try:
        assert entered.wait(3)
        done = []
        for n in range(10):
            jid = pool.submit("A", str(n), 1, 2, run)
            done.append(jid)
            assert pool.get("A", jid, 2)["ok"]
        roster = pool.activity("A")["jobs"]
        assert roster[-1]["state"] == "running"
        assert [b["job_id"] for b in roster] == list(reversed(done[-8:])) + [first]
        detail = pool.detail("A", done[-1], 0)
        assert len(detail["events"]) == 64 and "secret" not in str(detail)
        assert pool.clear("A", done[-1])
        assert "error" in pool.detail("A", done[-1], 0)
        assert pool.get("A", done[0], 0)["ok"]
    finally:
        release.set()
    assert pool.get("A", first, 2)["ok"]


def test_close_requests_stop_then_drains_without_lock(tmp_path):
    from threading import Thread

    pool = jobs.Supervisor(tmp_path / "receipts")
    started, stopped, release, closed = Event(), Event(), Event(), Event()

    def run(i, cancel, progress):
        started.set()
        assert cancel.wait(3)
        stopped.set()
        release.wait(4)
        return {"ok": True}

    job = pool.submit("a", "token", 2, 1, run)
    assert started.wait(2)

    def shutdown():
        pool.close()
        closed.set()

    thread = Thread(target=shutdown)
    thread.start()
    try:
        assert stopped.wait(2)
        items = pool.activity("a")["jobs"][0]["items"]
        assert [x["state"] for x in items] == ["stopping", "cancelled"]
        assert not closed.wait(0.05)
        assert closed.wait(2)
    finally:
        release.set()
        thread.join(2)
    assert pool.get("a", job, 2)["state"] == "cancelled"
    assert pool.activity("a")["jobs"][0]["items"][0]["state"] == "completed"


def test_public_text_removes_short_inline_credentials_and_private_blocks():
    for prefix in ("token=", "password: ", "Bearer ", "secret=", '"access_token": "'):
        assert "dummy" not in jobs.public_text("Check " + prefix + "dummy")
    assert (
        jobs.public_text("<think>one<think>inner</think>two</think>answer") == "answer"
    )
    assert jobs.public_text("answer<analysis>unfinished") == "answer"
    assert jobs.public_text("answer<|channel|>analysis<|message|>hidden") == "answer"
    assert not jobs.public_text({"reasoning": "hidden"})


def test_public_text_requires_matching_private_tag_names():
    for close in ("analysis", "think-example", "think invalid", "thinking"):
        assert "private" not in jobs.public_text(f"<think>notes</{close}>still private")
    assert not jobs.public_text("<think><analysis>x</think></analysis>private")
    assert (
        jobs.public_text('<THINK id="1"><analysis>x</analysis></think >answer')
        == "answer"
    )
