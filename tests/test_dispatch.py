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
            session_cwd=lambda: str(tmp_path),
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
    assert result["ok"] and [
        {k: v for k, v in item.items() if k not in ("progress", "cancel")}
        for item in seen
    ] == [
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


def test_batch_wait_rejoin(session, monkeypatch):
    import threading

    from engine import jobs

    change, call, _, _parent, _ = session
    monkeypatch.setattr(jobs, "window", lambda: 0.12)
    seen = []
    gate = threading.Event()

    def invoke(**kw):
        seen.append(kw["goal"])
        gate.wait(4)
        return {"ok": True, "output": kw["goal"]}

    monkeypatch.setattr(plugin, "neon", invoke)
    change(enabled=True, children=2)
    args = {"tasks": ["one", "two", "three"], "read_only": True}
    first = call(**args)
    assert first.get("state") == "running", first
    jid = first["job_id"]
    assert call(**args)["job_id"] == jid and sorted(seen) == ["one", "two"]
    assert call(job_id=jid)["state"] == "running"
    gate.set()
    result = call(job_id=jid)
    assert result["ok"] and [x["output"] for x in result["results"]] == args["tasks"]
    assert len(seen) == 3
    assert "error" in call(job_id=jid, goal="surprise")
    assert "error" in call(tasks=["same", "same"])


def test_validation_cleanup(session, monkeypatch):
    from agent.subagents import spawn

    change, call, _, parent, _ = session
    seen = []
    change(enabled=True, executor="astra")
    from agent.subagents import routes as api

    monkeypatch.setattr(api, "route_for_config", lambda cfg, p: api.TaskRoute(cfg, cfg))
    monkeypatch.setattr(
        spawn,
        "_build_children",
        lambda *a, **kw: (
            [
                (
                    0,
                    {},
                    NS(
                        provider="openai-codex",
                        model=parent.model,
                        reasoning_config="bad",
                    ),
                )
            ],
            None,
        ),
    )
    monkeypatch.setattr(spawn, "_discard_built_children", lambda *a: seen.append(a))
    assert "error" in call(goal="should reject")
    assert len(seen) == 1


def test_reader_guard(session, monkeypatch):
    from engine import native

    _, _, hooks, _, _ = session
    monkeypatch.setattr(
        native,
        "reader_denied",
        lambda sid, name: sid == "child" and name == "patch",
        raising=False,
    )
    assert (
        hooks["pre_tool_call"](tool_name="patch", session_id="child")["action"]
        == "block"
    )
    assert not hooks["pre_tool_call"](tool_name="patch", session_id="a")


def test_removed_effort_is_not_dispatched(session, monkeypatch):
    from engine import native

    change, call, _, _, _ = session
    change(enabled=True, executor="astra")
    monkeypatch.setattr(
        routes,
        "providers",
        lambda: [
            {
                "slug": "openai-codex",
                "models": ["gpt-6.3-astra"],
                "capabilities": {"gpt-6.3-astra": {"reasoning_efforts": ["low"]}},
            }
        ],
    )
    monkeypatch.setattr(native, "execute", lambda *a, **kw: {"ok": True})
    assert "error" in call(goal="should refuse")


def test_conflicting_host_workspace(session, monkeypatch):
    change, call, _, _, _ = session
    import agent.runtime_cwd as cwd

    change(enabled=True)
    monkeypatch.setattr(plugin, "neon", lambda **kw: {"ok": True})
    from pathlib import Path

    other = Path(cwd.__file__).parent
    monkeypatch.setattr(cwd, "scoped_session_cwd", lambda: str(other))
    assert "error" in call(goal="do not edit")


def test_cancel_verifies_leader_and_never_fetches_results(session, monkeypatch):
    change, call, _, parent, _ = session
    monkeypatch.setattr(
        plugin, "neon", lambda **kw: {"ok": True, "output": "private result"}
    )
    change(enabled=True)
    done = call(goal="review", read_only=True)
    assert done["ok"], done
    jid = done["job_id"]
    parent.reasoning_config = {"effort": "low"}
    assert "Reconcile" in call(job_id=jid, cancel=True).get("error", "")
    parent.reasoning_config = {"effort": "high"}
    assert call(job_id=jid, cancel=True) == {"job_id": jid, "state": "complete"}
    assert call(job_id=jid)["output"] == "private result"
    assert "error" in call(job_id="unknown", cancel=True)


def test_required_files_match_each_review_only(session, monkeypatch):
    change, call, hooks, parent, _ = session
    change(enabled=True)

    def invoke(**kw):
        return {"ok": True, "output": kw["required_files"]}

    monkeypatch.setattr(plugin, "neon", invoke)
    args = {
        "tasks": ["one", "two"],
        "read_only": True,
        "required_files": [["a.py"], ["b.py", "c.py"]],
    }
    for invalid in (None, [], ["a", "b"], [["../a"], ["b"]], [["a"]]):
        assert "error" in call(**dict(args, required_files=invalid))
    assert "error" in call(**dict(args, read_only=False))
    result = call(**args)
    assert result.get("ok"), result
    assert [r["output"] for r in result["results"]] == args["required_files"]
    assert call(**args)["job_id"] == result["job_id"]
    assert (
        call(**dict(args, required_files=[["a.py"], ["b.py"]]))["job_id"]
        != result["job_id"]
    )
    assert call(goal="one", read_only=True, required_files=[["a.py"]])["output"] == [
        "a.py"
    ]
    rules = hooks["pre_llm_call"](model=parent.model)["context"]
    for term in ("required_files", "review_required", "unanswered", "new evidence"):
        assert term in rules


def test_review_rejects_directory_before_admission(session, monkeypatch):
    change, call, _, _, root = session
    change(enabled=True)
    sent = []
    monkeypatch.setattr(
        plugin, "neon", lambda **kw: sent.append(kw) or {"ok": True, "output": "bad"}
    )
    (root / "src").mkdir()
    (root / "link").symlink_to(root.parent, target_is_directory=True)
    for path in ["src", "link/file.txt"]:
        result = call(
            tasks=["one", "two"], read_only=True, required_files=[["a.py"], [path]]
        )
        assert "error" in result and "job_id" not in result and not sent
