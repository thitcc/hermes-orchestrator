"""Offline native child contract and cancellation lifecycle tests."""

import json
import socket
from threading import Event, Thread, current_thread
from types import SimpleNamespace

import pytest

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
                "models": {model: {"reasoning_efforts": ["low", "xhigh"]}},
            }
        ]
    }
    (tmp_path / "config.yaml").write_text(json.dumps(config))
    assert routes.resolve("qwen") == ("custom:example", model)
    seen = []

    restricted = []
    halt = False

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
        if halt:
            # Run in the host's child thread, not in the submitting thread.
            native.observe_end(
                session_id=self.session_id, turn_exit_reason="guardrail_halt"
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
        halt = True
        stopped = native.execute(parent, "halted", "qwen", "low")
        assert not stopped["ok"] and stopped["code"] == "failed"
        halt = False
        for level, expected in (
            ("xhigh", {"enabled": True, "effort": "xhigh"}),
            ("none", {"enabled": False}),
        ):
            pin = "custom:example/" + model
            selection = routes.resolve(pin, level)
            assert selection == ("custom:example", model)
            result = native.execute(
                parent, "contract-" + level, pin, level, selection=selection
            )
            assert result.get("ok") and result["effort"] == level, result
            assert seen[-1][3] == expected and ":18993" in seen[-1][-1]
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
    checking = Event()
    polled = []

    class ObservedEvent(Event):
        def wait(self, timeout=None):
            # Observe the watcher's own event without aliasing unrelated flags.
            polled.append(self)
            return super().wait(timeout)

    monkeypatch.setattr(native, "Event", ObservedEvent)
    watchers, checks, stops = [], [], []
    caller = current_thread()

    def is_set():
        if current_thread() is caller:
            return False
        # Suspend the watcher after the poll timeout until execute's finally.
        watchers.append(current_thread())
        checking.set()
        checks.append(polled[-1].wait(3))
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


@pytest.mark.parametrize(
    "status, requested, expected",
    [
        ("interrupted", False, "interrupted"),
        ("interrupted", True, "cancelled"),
        ("failed", True, "failed"),
        ("timeout", False, "timeout"),
    ],
)
def test_native_terminal_cause(run_with_cancel, status, requested, expected):
    cancel, sent = Event(), Event()

    def run(*a, **kw):
        if requested:
            cancel.set()
            assert sent.wait(2)
        return {"status": status, "error": "private failure", "summary": "private text"}

    out = run_with_cancel(cancel, run, lambda *a: sent.set())
    assert not out["ok"] and out.get("code") == expected
    assert "private" not in str(out)


def test_incomplete_exit_is_not_success(run_with_cancel):
    def partial(*a, **kw):
        return {
            "status": "completed",
            "exit_reason": "incomplete",
            "truncated": False,
            "summary": "private partial answer",
        }

    result = run_with_cancel(Event(), partial, lambda *a: None)
    assert result["ok"] is False and result["code"] == "failed"
    assert "output" not in result and "private" not in str(result)
    assert "truncated" not in result


def test_off_requires_explicit_disable_not_a_missing_or_stale_effort():
    from hermes_constants import parse_reasoning_effort

    route = ("custom:lab", "Qwen4-Demo")
    pin = "/".join(route)
    agent = SimpleNamespace(
        provider="custom",
        requested_provider="custom:Lab",
        model=route[1],
        reasoning_config=parse_reasoning_effort("none"),
    )
    assert native.matches(agent, pin, "none", route)
    agent.reasoning_config["effort"] = "high"
    assert not native.matches(agent, pin, "high", route)
    for config in (None, {}, {"enabled": True, "effort": "none"}, "none"):
        agent.reasoning_config = config
        assert not native.matches(agent, pin, "none", route)
    agent.reasoning_config = None
    assert native.matches(agent, pin, "default", route)
    agent.reasoning_config = parse_reasoning_effort("xhigh")
    assert native.matches(agent, pin, "xhigh", route)
    agent.requested_provider = "custom:other"
    assert not native.matches(agent, pin, "xhigh", route)


def test_shortened_output_distinguishes_adapter_from_executor(run_with_cancel):
    def invoke(size, cut=False):
        return run_with_cancel(
            Event(),
            lambda *a, **kw: {
                "status": "completed",
                "summary": "a" * size,
                "truncated": cut,
            },
            lambda *a: None,
        )

    exact = invoke(32000)
    assert exact["ok"] and "truncated" not in exact and not exact.get("warning")
    shortened = invoke(32001)
    assert (
        shortened["ok"]
        and shortened.get("truncated") == "adapter"
        and shortened.get("warning")
    )
    assert len(shortened["output"]) == 32000
    rejected = invoke(100, True)
    assert (
        not rejected["ok"]
        and rejected["truncated"] == "executor"
        and "output" not in rejected
    )
