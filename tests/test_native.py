"""Offline native child contract and cancellation lifecycle tests."""

import socket
from threading import Event, Thread, current_thread
from types import SimpleNamespace

import pytest
import yaml

from engine import native, routes


def test_native_worker(tmp_path, monkeypatch):
    def offline(*a, **kw):
        raise AssertionError("unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    from run_agent import AIAgent

    model = "qwen4-demo"
    config = {
        "custom_providers": [
            {
                "name": "Example",
                "base_url": "http://127.0.0.1:18993/v1",
                "api_key": "fixture-only",
                "models": {model: {}},
            }
        ]
    }
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
    assert routes.resolve("qwen") == ("custom:example", model)
    seen = []

    restricted = []

    def no_inference(self, *a, **kw):
        if seen:
            from agent.tool_snapshot import refresh_agent_mcp_tools

            initial = self.valid_tool_names.copy()
            refresh_agent_mcp_tools(self, content_aware=True)
            restricted.append(
                (
                    initial,
                    self.session_id,
                    native.reader_denied(self.session_id, "write_file"),
                    native.reader_denied(self.session_id, "read_file"),
                )
            )

        seen.append(
            (
                self.model,
                self.provider,
                getattr(self, "requested_provider", None),
                self.reasoning_config,
                self.base_url,
            )
        )
        return {"completed": True, "final_response": "fixture-complete", "messages": []}

    monkeypatch.setattr(AIAgent, "run_conversation", no_inference)
    parent = AIAgent(
        provider="custom",
        api_key="other-fixture",
        model="test-root",
        base_url="http://127.0.0.1:18992/v1",
        quiet_mode=True,
        enabled_toolsets=["file"],
        skip_memory=True,
        skip_context_files=True,
        load_soul_identity=False,
        reasoning_config={"enabled": True, "effort": "high"},
    )
    try:
        answer = native.execute(parent, "contract-test", "qwen", "low")
        assert answer.get("ok") and "fixture-complete" in answer["output"], (
            answer,
            seen,
        )
        assert (
            len(seen) == 1 and seen[0][3]["effort"] == "low" and ":18993" in seen[0][-1]
        )
        batch = native.execute(parent, "analysis", "qwen", "low", readers=True)
        assert batch.get("ok") and restricted, batch
        names, sid, deny, allow = restricted[0]
        assert names == {"read_file", "search_files"} and deny and not allow
        assert not native.reader_denied(sid, "write_file")
        assert parent.reasoning_config["effort"] == "high"
    finally:
        parent.close()


@pytest.fixture
def run_with_cancel(monkeypatch):
    from agent.subagents import child_run, spawn
    from agent.subagents import routes as api

    child = SimpleNamespace(provider="fixture", model="demo")
    monkeypatch.setattr(api, "route_for_config", lambda cfg, p: api.TaskRoute(cfg, cfg))
    monkeypatch.setattr(
        spawn, "_build_children", lambda *a, **kw: ([(0, {}, child)], None)
    )

    def execute(cancel, run, stop):
        monkeypatch.setattr(spawn, "_run_single_child", run)
        monkeypatch.setattr(child_run, "_signal_child_stop", stop)
        return native.execute(
            SimpleNamespace(),
            "test",
            "demo",
            "default",
            selection=(child.provider, child.model),
            cancel=cancel,
        )

    return execute


def test_cancel_check_overtaken_by_completion(monkeypatch, run_with_cancel):
    ended, checking = Event(), Event()
    monkeypatch.setattr(native, "Event", lambda: ended)
    watchers, checks, stops = [], [], []
    caller = current_thread()

    def is_set():
        if current_thread() is caller:
            return False
        # Suspend the watcher after the poll timeout until execute's finally.
        watchers.append(current_thread())
        checking.set()
        checks.append(ended.wait(3))
        return True

    def run(*args, **kwargs):
        assert checking.wait(3)
        return {"status": "completed", "summary": "done"}

    cancel = SimpleNamespace(is_set=is_set)
    result = run_with_cancel(cancel, run, lambda *args: stops.append(args))
    watchers[0].join(3)  # Observe any late signal even if execute forgot to join.
    assert not watchers[0].is_alive() and checks == [True]
    assert result["ok"] and not stops


def test_cancel_watcher_join_is_bounded(monkeypatch, run_with_cancel):
    cancel, stopping, release = Event(), Event(), Event()
    joins, watchers = [], []

    class Watcher(Thread):
        def join(self, timeout=None):
            joins.append(timeout)
            super().join(timeout)

    monkeypatch.setattr(native, "Thread", Watcher)

    def stop(*args):
        watchers.append(current_thread())
        stopping.set()
        release.wait(5)  # Simulate a stalled stop without hanging a failing test.

    def run(*args, **kwargs):
        cancel.set()
        assert stopping.wait(3)
        return {"status": "cancelled"}

    try:
        result = run_with_cancel(cancel, run, stop)
        assert not result["ok"]
        assert len(joins) == 1 and 0 < joins[0] <= 1
        assert watchers[0].is_alive()
    finally:
        release.set()
        for watcher in watchers:
            watcher.join(3)
            assert not watcher.is_alive()
