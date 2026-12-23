import json
from types import SimpleNamespace as NS

import pytest
from gateway.session_context import clear_session_vars, set_session_vars

from engine import plugin, routes


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin, "get_hermes_home", lambda: tmp_path / "profile")
    hooks = {}
    tools = {}
    handlers = {}
    plugin.attach(
        NS(
            register_tool=lambda name, group, schema, fn, **kw: tools.update(
                {name: fn}
            ),
            register_hook=lambda name, fn: hooks.update({name: fn}),
            register_command=lambda *a, **k: None,
            register_rpc=lambda name, fn: handlers.update({name: fn}),
        )
    )
    parent = NS(
        _delegate_depth=0,
        provider="openai-codex",
        model="gpt-6.3-astra",
        reasoning_config={"effort": "high"},
    )
    tokens = set_session_vars(
        platform="local", chat_id="a", session_key="test-key", cwd=str(tmp_path)
    )

    def change(**kw):
        fn = handlers["settings"]
        return fn(
            {"version": fn({}, session_id="a")["version"], "changes": kw},
            session_id="a",
        )

    def call(**kw):
        return json.loads(tools["orch_execute"](kw, parent_agent=parent))

    try:
        yield change, call, hooks, parent, tmp_path
    finally:
        clear_session_vars(tokens)


def test_policy(session, monkeypatch):
    change, call, hooks, parent, tmp = session
    assert "error" in call(goal="test")
    assert not hooks["pre_llm_call"](model=parent.model)
    change(enabled=True)
    assert "orch_execute" in hooks["pre_llm_call"](model=parent.model)["context"]
    assert not hooks["pre_llm_call"](model=parent.model, parent_session_id="child")
    assert hooks["pre_tool_call"](tool_name="delegate_task")["action"] == "block"
    assert not hooks["pre_tool_call"](tool_name="read_file")
    for bad in [
        {"session_id": "b"},
        {"effort": "low"},
        {"executor": "astra"},
        {"workdir": "/etc"},
    ]:
        assert "error" in call(goal="test", **bad)
    parent._delegate_depth = 1
    assert "error" in call(goal="test")
    parent._delegate_depth = 0
    parent.provider = "openrouter"
    assert "error" in call(goal="test")
    parent.provider = "openai-codex"
    parent.reasoning_config = {"effort": "low"}
    assert "error" in call(goal="test")
    parent.reasoning_config = {"effort": "high"}
    seen = []

    def invoke(**kw):
        seen.append(kw)
        return {"ok": True, "output": "fixture"}

    monkeypatch.setattr(plugin, "neon", invoke)
    monkeypatch.setenv("TERMINAL_ENV", "ssh")
    assert "error" in call(goal="not local") and not seen
    monkeypatch.setenv("TERMINAL_ENV", "local")
    result = call(goal="one whole task")
    assert result["ok"] and seen == [
        {
            "goal": "one whole task",
            "workdir": str(tmp),
            "effort": "high",
            "read_only": False,
        }
    ]
    assert call(goal="review", read_only=True)["ok"] and seen[-1]["read_only"] is True
    assert "error" in call(goal="review", read_only=1) and len(seen) == 2
    clear_session_vars([])
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "a")
    assert "error" in call(goal="test")


def test_worker(session, monkeypatch):
    change, call, _hooks, _parent, _tmp = session
    from agent.subagents import spawn
    from hermes_cli import runtime_provider

    seen = []

    def resolve(config, **kw):
        assert config == {"fallback_providers": []}
        assert kw["requested"] == routes.MODELS["opus"][0]
        return (
            {
                "provider": kw["requested"],
                "api_key": "test-only",
                "base_url": "https://example.invalid",
                "api_mode": "anthropic_messages",
            },
            None,
        )

    def build(**kw):
        seen.append(kw)
        return NS(
            provider=kw["override_provider"],
            model=kw["model"],
            reasoning_config={"effort": "medium"},
        )

    monkeypatch.setattr(runtime_provider, "resolve_runtime_with_fallback", resolve)
    monkeypatch.setattr(spawn, "_build_child_preserving_parent_tools", build)
    monkeypatch.setattr(
        spawn,
        "_run_single_child",
        lambda *a, **kw: {"status": "completed", "summary": "verified fixture"},
    )
    change(enabled=True, executor="opus", effort="medium")
    assert "error" in call(goal="review", read_only=True) and not seen
    result = call(goal="test")
    assert result["ok"] and result["output"] == "verified fixture", result
    assert (
        seen[0]["override_reasoning_effort"] == "medium"
        and seen[0]["model"] == routes.MODELS["opus"][1]
    )
    monkeypatch.setattr(spawn, "is_spawn_paused", lambda: True)
    assert "error" in call(goal="test") and len(seen) == 1
