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
    schemas = {}
    handlers = {}
    commands = {}

    def register(name, group, schema, fn, **kw):
        tools[name] = fn
        schemas[name] = schema

    plugin.attach(
        NS(
            session_cwd=lambda: str(tmp_path),
            register_tool=register,
            register_hook=lambda name, fn: hooks.update({name: fn}),
            register_command=lambda name, fn, **kw: commands.update({name: fn}),
            register_rpc=lambda name, fn: handlers.update({name: fn}),
        )
    )
    parent = NS(
        _current_turn_token="fixture-turn",
        schemas=schemas,
        activity=handlers["activity"],
        status=lambda: json.loads(tools["orch_status"]({})),
        jobs=lambda: commands["orch"](
            "jobs", source=NS(chat_id="a"), session_key="test-key", platform="local"
        ),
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
        {"targets": ["neon"]},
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
    retry = call(goal="test")
    assert retry["origin"] == "duplicate" and retry["job_id"] == result["job_id"]
    _parent._current_turn_token = "next"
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


def test_guardrail_halt_only_fails_its_worker(session, monkeypatch):
    from agent.subagents import routes as api
    from agent.subagents import spawn

    change, call, hooks, parent, _ = session
    change(enabled=True, executor="astra", children=2)
    end = hooks["on_session_end"]

    def build(tasks, *a, **kw):
        child = NS(
            provider=parent.provider,
            model=parent.model,
            reasoning_config=parent.reasoning_config,
            session_id=tasks[0]["goal"],
            tools=[{"function": {"name": "read_file"}}],
        )
        return [(0, {}, child)], None

    def run(index, goal, *, child, **kw):
        # The host can rotate the child's session during compaction.
        child.session_id += "-current"
        end(
            session_id="halt-current", turn_exit_reason="guardrail_halt", completed=True
        )
        return {
            "status": "completed",
            "exit_reason": "completed",
            "summary": "private partial" if goal == "halt" else "guardrail_halt",
        }

    monkeypatch.setattr(api, "route_for_config", lambda cfg, p: api.TaskRoute(cfg, cfg))
    monkeypatch.setattr(spawn, "_build_children", build)
    monkeypatch.setattr(spawn, "_run_single_child", run)
    result = call(tasks=["halt", "normal"])
    assert result["ok"] is False and result["completed"] == 2
    stopped, normal = result["results"]
    assert stopped["code"] == "failed" and "private" not in str(stopped)
    assert normal["ok"] and normal["output"] == "guardrail_halt"
    counts = result["summary"]["counts"]
    assert counts["failed"] == counts["completed"] == 1


MULTIPLE = [
    {"executor": "opus", "effort": "medium"},
    {"executor": "neon", "effort": "high"},
    {"executor": "anthropic/claude-opus-5-6[1m]", "effort": "low"},
]


@pytest.fixture
def multiple(session, monkeypatch):
    from engine import native

    change, _, _, parent, tmp = session
    saved = change(enabled=True, children=1, executors=MULTIPLE)
    assert saved.get("executors") == MULTIPLE, saved
    calls = []

    def reader(leader, goal, choice, effort, **kw):
        assert leader is parent and kw["readers"]
        assert kw["selection"] == routes.resolve(choice, effort)
        calls.append((goal, choice, effort))
        return {"ok": True, "output": f"answer {len(calls)}"}

    def external(**kw):
        assert kw["read_only"] and kw["workdir"] == str(tmp)
        calls.append((kw["goal"], "neon", kw["effort"]))
        return {"ok": False, "code": "review_required", "review": "unverified"}

    monkeypatch.setattr(native, "preflight", lambda *a: None)
    monkeypatch.setattr(plugin.antigravity, "preflight", lambda *a: None)
    monkeypatch.setattr(native, "execute", reader)
    monkeypatch.setattr(plugin, "neon", external)
    return calls


def test_multiple_directed_reviews(session, multiple, monkeypatch):
    from engine import native

    _, call, _, parent, _ = session
    third = MULTIPLE[2]["executor"]
    checks, charges = [], []
    monkeypatch.setattr(native, "charge", lambda _, n: charges.append(n))
    monkeypatch.setattr(
        native, "preflight", lambda _, goal, key, *a: checks.append((key, goal))
    )
    monkeypatch.setattr(plugin.antigravity, "preflight", lambda *a: "not selected")
    result = call(targets=[third, "opus"], tasks=["Read B", "Read A"])
    assert result.get("ok"), result
    assert [r["route"]["executor"] for r in result["results"]] == ["opus", third]
    assert checks == [("opus", "Read A"), (third, "Read B")]
    assert multiple == [("Read A", "opus", "medium"), ("Read B", third, "low")]
    assert charges == [2]
    retry = call(targets=["opus", third], tasks=["Read A", "Read B"])
    assert retry["job_id"] == result["job_id"] and retry["origin"] == "duplicate"
    follow = call(targets=[third], goal="Check B again with the new evidence")
    assert follow["ok"] and follow["total"] == 1
    assert follow["results"][0]["route"]["provider"] == "anthropic"
    assert len(multiple) == 3 and charges == [2, 1]
    assert parent.status()["executors"] == MULTIPLE


def test_multiple_targeted_edits(session, multiple, monkeypatch):
    from threading import Barrier

    from engine import native

    change, call, _, parent, root = session
    change(children=2)
    pair = ["neon", "opus"]
    args = {"targets": pair, "tasks": ["Make B", "Make A"]}
    review = call(**args)
    assert review["total"] == 2 and len(multiple) == 2
    barrier = Barrier(2, timeout=3)
    preflight = []

    def create(name, goal):
        barrier.wait()
        (root / name).write_text(goal)
        return {"ok": True, "output": name}

    def native_write(lead, goal, key, effort, **kw):
        assert lead is parent and not kw["readers"] and effort == "medium"
        return create(key, goal)

    def external(**kw):
        assert not kw["read_only"] and kw["workdir"] == str(root)
        return create("neon", kw["goal"])

    monkeypatch.setattr(native, "execute", native_write)
    monkeypatch.setattr(native, "preflight", lambda *a: preflight.append(a[-1]))
    monkeypatch.setattr(plugin, "neon", external)
    written = call(**args, read_only=False, titles=["B", "A"])
    assert written.get("ok"), written
    assert written["summary"]["peak"] == 2 and preflight == [False]
    assert written["job_id"] != review["job_id"]
    assert (root / "opus").read_text() == "Make A"
    assert (root / "neon").read_text() == "Make B"
    replay = call(targets=["opus", "neon"], tasks=["Make A", "Make B"], read_only=False)
    assert replay["job_id"] == written["job_id"] and replay["origin"] == "duplicate"
    assert preflight == [False]
    # Reordering the saved team must not repeat an identical write.
    assert change(executors=list(reversed(MULTIPLE)))["executors"][0] == MULTIPLE[-1]
    assert call(**args, read_only=False)["job_id"] == written["job_id"]
    assert preflight == [False]
    shared = call(targets=pair, goal="Improve your own work", read_only=False)
    assert shared["ok"] and shared["job_id"] != written["job_id"]
    assert all((root / name).read_text() == "Improve your own work" for name in pair)


def test_multiple_one_goal_per_route(session, multiple):
    change, call, hooks, parent, _ = session
    context = hooks["pre_llm_call"](model=parent.model)["context"]
    assert "Multiple" in context and "provider" in context and "Single" in context
    assert "targets" in context and "read_only=false" in context
    assert "switch to Single" not in context and "overlap" in context
    props = parent.schemas["orch_execute"]["parameters"]["properties"]
    assert props["targets"]["uniqueItems"] and "Always true" not in str(props)
    goal = "Check the cache boundary"
    result = call(goal=goal, titles=["Cache"])
    assert result["origin"] == "new" and result["ok"] is False
    assert result["total"] == result["completed"] == 3
    summary = result["summary"]
    assert (summary["peak"], summary["queued_initial"]) == (1, 2)
    assert summary["counts"]["completed"] == 2 and summary["counts"]["failed"] == 1
    assert summary["route"]["executor"] == "Multiple"
    assert "effort" not in summary["route"]
    assert multiple == [(goal, r["executor"], r["effort"]) for r in MULTIPLE]
    first, second, third = result["results"]
    assert first["output"] == "answer 1" and third["output"] == "answer 3"
    assert second["code"] == "review_required" and not second["ok"]
    jid = result["job_id"]
    assert call(goal=goal, read_only=True)["job_id"] == jid and len(multiple) == 3
    change(executors=[])
    assert call(job_id=jid)["results"] == result["results"]
    row = parent.activity({}, session_id="a")["jobs"][0]
    assert goal not in str(row) and "unverified" not in str(row)
    assert row["items"][0]["title"] == "Claude Opus 5.6 [1m] · Cache"
    assert row["items"][1]["title"] == "gemini-4-neon · Cache"
    for index, (entry, pin) in enumerate(zip(row["items"], MULTIPLE, strict=True)):
        provider, model = routes.resolve(pin["executor"])
        route = dict(pin, provider=provider, model=model)
        assert entry["route"] == result["results"][index]["route"] == route
        detail = parent.activity(
            {"action": "detail", "job_id": jid, "index": index}, session_id="a"
        )
        assert (
            detail["prompt"]
            == (plugin.antigravity.REVIEW_PROMPT if index == 1 else "") + goal
        )
        assert "unverified" not in str(detail)
    change(executors=MULTIPLE)
    parent._current_turn_token = "fresh"
    assert call(goal=goal)["job_id"] != jid and len(multiple) == 6


def test_multiple_refuses_before_any_worker(session, multiple, monkeypatch):
    from engine import native

    change, call, _, parent, _ = session
    for overrides in (
        {"tasks": ["one", "two"]},
        {"goal": "one", "read_only": False},
        {"goal": "one", "targets": []},
        {"goal": "one", "targets": None},
        {"goal": "one", "targets": ["neon", "neon"]},
        {"goal": "one", "targets": ["opus", "astra"]},
        {"goal": "one", "targets": ["opus"], "read_only": 0},
        {"tasks": ["one"], "targets": ["opus", "neon"]},
        {"goal": "one", "executor": "astra"},
        {"goal": "one", "executors": []},
    ):
        assert call(**overrides)["admitted"] is False
    with monkeypatch.context() as patch:
        patch.setattr(plugin.antigravity, "preflight", lambda *a: "offline")
        assert call(goal="one")["admitted"] is False
    with monkeypatch.context() as patch:
        patch.setattr(
            native,
            "preflight",
            lambda *a: "unavailable" if a[2].startswith("anthropic/") else None,
        )
        assert call(goal="two")["admitted"] is False
    with monkeypatch.context() as patch:
        patch.setattr(native, "preflight", lambda *a: change(executors=[]) and None)
        assert call(goal="changed")["admitted"] is False
    assert not multiple and not parent.activity({}, session_id="a")["jobs"]


@pytest.mark.parametrize("window", [4.8, 240])
def test_multiple_neon_preflight_obeys_host_window_and_stop(
    session, monkeypatch, window
):
    from engine import antigravity, jobs, native

    change, call, _, parent, _ = session
    change(enabled=True, executors=MULTIPLE)
    now = [100.0]
    monkeypatch.setattr(jobs, "window", lambda: window)
    monkeypatch.setattr(plugin, "monotonic", lambda: now[0])
    monkeypatch.setattr(antigravity, "time", NS(monotonic=plugin.monotonic))
    observed = []

    def first_route(*args):
        now[0] += 2

    def metadata(cwd, slug, supervisor):
        supervisor.advance("catalog")
        observed.append(supervisor.remaining())
        parent._interrupt_requested = True
        try:
            supervisor.remaining()
        except antigravity._Cancelled:
            observed.append("cancelled")
            raise

    monkeypatch.setattr(native, "preflight", first_route)
    monkeypatch.setattr(antigravity, "_metadata", metadata)
    response = call(goal="bounded")
    assert not response["admitted"] and not parent.status()["jobs"]
    assert observed == [pytest.approx(min(window - 2, 15)), "cancelled"]


def test_multiple_concurrent_retries_charge_once(session, multiple, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from threading import Barrier

    from agent.subagents import spawn

    _, call, _, parent, _ = session
    ready = Barrier(2, timeout=10)
    charges = []

    def check(*args):
        ready.wait()

    monkeypatch.setattr(plugin.antigravity, "preflight", check)
    monkeypatch.setattr(spawn, "_oneshot_spawn_budget", lambda _, n: charges.append(n))
    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(copy_context().run, call, goal="same") for _ in range(2)]
        a, b = [f.result() for f in calls]
    assert {a["origin"], b["origin"]} == {"new", "duplicate"}
    assert a["job_id"] == b["job_id"] and len(parent.status()["jobs"]) == 1
    assert len(multiple) == 3 and charges == [3]


def test_multiple_failed_preflight_recovers_concurrent_receipt(
    session, multiple, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from threading import Event

    _, call, _, parent, _ = session
    entered, release = Event(), Event()

    def check(*args):
        if not entered.is_set():
            entered.set()
            assert release.wait(10)
            return "offline"
        return None

    monkeypatch.setattr(plugin.antigravity, "preflight", check)
    with ThreadPoolExecutor(1) as pool:
        delayed = pool.submit(copy_context().run, call, goal="same")
        try:
            assert entered.wait(5)
            owner = call(goal="same")
            assert owner["origin"] == "new"
        finally:
            release.set()
        retry = delayed.result()
    assert retry["admitted"] and retry["origin"] == "duplicate", retry
    assert retry["job_id"] == owner["job_id"]
    assert len(parent.status()["jobs"]) == 1 and len(multiple) == 3


def test_multiple_changed_settings_do_not_charge(session, multiple, monkeypatch):
    from agent.subagents import spawn

    change, call, _, parent, _ = session
    charges = []
    monkeypatch.setattr(spawn, "_oneshot_spawn_budget", lambda _, n: charges.append(n))
    monkeypatch.setattr(
        plugin.antigravity, "preflight", lambda *a: change(children=2) and None
    )
    response = call(goal="changed")
    assert not response["admitted"] and "changed before admission" in response["error"]
    assert not parent.status()["jobs"] and not multiple and not charges


def test_multiple_preflight_respects_receipts_and_limits(
    session, multiple, monkeypatch
):
    from agent.subagents import spawn

    from engine import native

    _, call, _, _, _ = session
    charges = []
    monkeypatch.setattr(spawn, "_oneshot_spawn_budget", lambda _, n: charges.append(n))
    first = call(goal="one")
    assert first["admitted"] and charges == [3]
    monkeypatch.setattr(plugin.antigravity, "preflight", lambda *a: "offline")
    assert call(goal="one").get("job_id") == first["job_id"]
    assert not call(goal="two")["admitted"]

    def changed(*args):
        monkeypatch.setattr(native, "ceiling", lambda: 0)

    monkeypatch.setattr(plugin.antigravity, "preflight", changed)
    assert not call(goal="three")["admitted"]
    assert len(multiple) == 3 and charges == [3]


def test_multiple_native_queue_keeps_cancelled_route(session, multiple, monkeypatch):
    from threading import Event

    from engine import jobs, native

    change, call, _, parent, _ = session
    change(executors=MULTIPLE[::2])
    entered, release = Event(), Event()
    original = native.execute

    def blocked(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(native, "execute", blocked)
    monkeypatch.setattr(jobs, "window", lambda: 0.5)
    try:
        first = call(goal="Inspect", read_only=True)
        assert first["state"] == "running" and entered.is_set()
        jid = first["job_id"]
        stop = {"action": "stop", "job_id": jid, "index": 1}
        assert "error" in parent.activity(stop, session_id="other")
        assert parent.activity(stop, session_id="a")["state"] == "cancelled"
    finally:
        release.set()
    result = call(job_id=jid)
    assert result["completed"] == 2 and result["ok"] is False
    cancelled = result["results"][1]
    assert cancelled["code"] == "cancelled"
    assert cancelled["route"]["provider"] == "anthropic"
    assert multiple == [("Inspect", "opus", "medium")]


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


def test_activity_is_metadata_only(session, monkeypatch):
    change, call, _, parent, _ = session
    change(enabled=True, children=1)
    monkeypatch.setattr(
        plugin,
        "neon",
        lambda **kw: {
            "ok": True,
            "output": "private result",
            "warning": "optional file missing",
        },
    )
    job = call(goal="private goal", read_only=True)["job_id"]
    change(children=2, executor="astra")
    assert parent.activity({}, session_id="b") == {"jobs": []}
    assert "error" in parent.activity({"session_id": "b"}, session_id="a")
    snapshot = parent.activity({}, session_id="a")
    assert "private" not in str(snapshot) and "missing" not in str(snapshot)
    (batch,) = snapshot["jobs"]
    assert batch["job_id"] == job and batch["state"] == "complete"
    assert batch["limit"] == batch["total"] == batch["completed"] == 1
    assert batch["lead_effort"] == batch["effort"] == "high"
    assert batch["lead"] == "GPT-6.3 Astra" and batch["executor"] == "neon"
    (row,) = batch["items"]
    assert (
        row["state"] == "warning"
        and row["index"] == 0
        and row["title"]
        and row["stage"]
    )
    assert batch["elapsed_ms"] >= row["elapsed_ms"] >= 0
    assert batch["activity_ms"] >= 0 and row["activity_ms"] >= 0
    assert "child_session_id" not in row


def test_activity_detail_public_projection(session, monkeypatch):
    change, call, _, parent, tmp = session
    change(enabled=True)

    def execute(**kw):
        kw["progress"]("login", 0)
        kw["progress"]("execution", 1)
        return {
            "ok": True,
            "output": "<think>HIDDEN</think>Answer\nAuthorization: Bearer ***",
            "warning": "Optional read",
            "reasoning": "HIDDEN",
            "review": "HIDDEN",
            "messages": ["HIDDEN"],
        }

    monkeypatch.setattr(plugin, "neon", execute)
    goal = "Review README\nAPI_KEY=PRIVATE123token"
    job = call(goal=goal, read_only=True)["job_id"]
    args = {"action": "detail", "job_id": job, "index": 0}
    assert "error" in parent.activity(args, session_id="b")
    for bad in (
        {"index": True},
        {"index": -1},
        {"index": 1},
        {"job_id": []},
        {"job_id": "unknown"},
        {"action": "other"},
        {"scope": "a"},
    ):
        assert "error" in parent.activity(dict(args, **bad), session_id="a")
    detail = parent.activity(args, session_id="a")
    assert set(detail) == {"goal", "prompt", "output", "error", "events"}
    assert detail["goal"].startswith("Review README")
    assert detail["prompt"].startswith("Read-only code review.") and detail[
        "prompt"
    ].endswith(detail["goal"])
    assert "Answer" in detail["output"] and detail["error"] == "Optional read"
    assert all(
        bad not in str(detail) for bad in ("PRIVATE123token", "HIDDEN", str(tmp))
    )
    assert [e["stage"] for e in detail["events"]] == [
        "Processing",
        "Checking CLI login",
        "CLI update",
        "Warning",
    ]
    assert all(set(e) == {"elapsed_ms", "stage"} for e in detail["events"])
    assert (
        b"Review README"
        not in (tmp / "profile/orchestrator/receipts.sqlite3").read_bytes()
    )


def test_activity_stop_preserves_slot_and_result(session, monkeypatch):
    from threading import Event

    from engine import jobs

    change, call, _, parent, _ = session
    change(enabled=True, children=1)
    release, started, signalled = Event(), Event(), Event()
    seen = []

    def execute(**kw):
        seen.append(kw["goal"])
        if kw["goal"] == "one":
            started.set()
            assert kw["cancel"].wait(5)
            signalled.set()
            assert release.wait(5)
        return {"ok": True, "output": "late completion"}

    monkeypatch.setattr(plugin, "neon", execute)
    monkeypatch.setattr(jobs, "window", lambda: 0.05)
    jid = call(tasks=["one", "two", "three"], read_only=True)["job_id"]

    def stop(i, sid="a", **kw):
        return parent.activity(
            dict(action="stop", job_id=jid, index=i, **kw), session_id=sid
        )

    try:
        assert started.wait(2)
        for bad in (None, False, 1.0, -1, 3):
            assert "error" in stop(bad)
        assert "error" in stop(0, "b") and "error" in stop(0, session_id="b")
        assert not signalled.is_set()
        assert stop(1) == {"job_id": jid, "index": 1, "state": "cancelled"}
        assert stop(0) == {"job_id": jid, "index": 0, "state": "stopping"}
        assert signalled.wait(2)
        snap = parent.activity({}, session_id="a")["jobs"][0]
        assert [x["state"] for x in snap["items"]] == [
            "stopping",
            "cancelled",
            "queued",
        ]
        assert all(x["elapsed_ms"] == 0 for x in snap["items"][1:])
        assert seen == ["one"] and call(job_id=jid)["active"] == 1
    finally:
        release.set()
    monkeypatch.setattr(jobs, "window", lambda: 3)
    final = call(job_id=jid)
    assert not final["ok"] and final["state"] == "complete" and final["completed"] == 3
    assert seen == ["one", "three"]
    assert final["results"][0]["output"] == "late completion"
    assert final["results"][1] == {"ok": False, "code": "cancelled"}
    assert stop(0) == {"job_id": jid, "index": 0, "state": "completed"}


def test_queued_work_observes_parent_interruption(session, monkeypatch):
    from threading import Event

    from engine import jobs

    change, call, _, parent, _ = session
    change(enabled=True, children=1)
    release, started = Event(), Event()
    seen = []

    def worker(**kw):
        seen.append(kw["goal"])
        started.set()
        release.wait(5)
        return {"ok": True, "output": "done"}

    monkeypatch.setattr(plugin, "neon", worker)
    monkeypatch.setattr(jobs, "window", lambda: 0.05)
    try:
        job = call(tasks=["first", "second"], read_only=True)["job_id"]
        assert started.wait(2)
        parent._interrupt_requested = True
    finally:
        release.set()
    # Do not issue a join: parent interruption during a join cancels the entire batch.
    import time

    for _ in range(100):
        (batch,) = parent.activity({}, session_id="a")["jobs"]
        if batch["completed"] == 2:
            break
        time.sleep(0.01)
    assert batch["job_id"] == job and seen == ["first"]
    assert [r["state"] for r in batch["items"]] == ["completed", "interrupted"]


def test_public_titles_are_optional_scoped_and_not_part_of_admission(
    session, monkeypatch
):
    change, call, _, parent, _ = session
    change(enabled=True)
    monkeypatch.setattr(plugin, "neon", lambda **kw: {"ok": True, "output": "ok"})
    goals = ["private first", "private second"]
    for titles in (
        ["One"],
        ["One", ""],
        [False, "Two"],
        ["One", "Two\nmore"],
        ["One", "x" * 97],
        "ab",
        None,
    ):
        assert "error" in call(tasks=goals, titles=titles, read_only=True)
    result = call(
        tasks=goals, titles=["Review routes", "Inspect token=private"], read_only=True
    )
    assert result.get("ok"), result
    assert call(tasks=goals, read_only=True)["job_id"] == result["job_id"]
    snapshot = parent.activity({}, session_id="a")
    assert "private" not in str(snapshot)
    assert snapshot["jobs"][0]["items"][0]["title"] == "Review routes"
    assert not parent.activity({}, session_id="b")["jobs"]


def test_fresh_review_per_admission(session, monkeypatch):
    from gateway import session_context

    change, call, _, parent, root = session
    change(enabled=True)
    f = root / "version.txt"
    reads = []

    def worker(**kw):
        assert (
            kw["goal"] == "Read version.txt"
            and kw["read_only"]
            and kw["required_files"] == ["version.txt"]
        )
        reads.append(f.read_text())
        return {"ok": True, "output": reads[-1]}

    monkeypatch.setattr(plugin, "neon", worker)
    args = {
        "goal": "Read version.txt",
        "read_only": True,
        "required_files": [["version.txt"]],
    }
    event = NS(message_id="1" * 32, source=NS(chat_id="a"))
    token = session_context._SESSION_TURN_EVENT.set(event)
    try:
        f.write_text("v1")
        a = call(**args)
        f.write_text("v2")
        assert call(**args, titles=["Another label"])["job_id"] == a["job_id"]
        event.message_id = "2" * 32
        b = call(**args)
        assert b.get("output") == "v2" and b["job_id"] != a["job_id"], b
        assert a["origin"] == b["origin"] == "new"
        assert call(job_id=b["job_id"])["origin"] == "join"
        old = call(job_id=a["job_id"])
        assert (
            old["output"] == "v1" and old["origin"] == "reused" and old["age_ms"] >= 0
        )
        (latest, previous) = parent.activity({"history": True}, session_id="a")["jobs"]
        assert previous["reused_age_ms"] >= 0 and "reused_age_ms" not in latest
        assert all("reused_age_ms" not in j for j in parent.status()["jobs"])
        assert "error" in call(**args, admission_id="3" * 32)
        event.message_id = "1" * 32
        replay = call(**args)
        assert replay["job_id"] == a["job_id"] and replay["origin"] == "duplicate"
        assert reads == ["v1", "v2"]
    finally:
        session_context._SESSION_TURN_EVENT.reset(token)


@pytest.mark.parametrize("team_first", [False, True])
@pytest.mark.parametrize("key", ["neon", "opus"])
def test_one_writer_keeps_receipt_across_modes(
    session, multiple, monkeypatch, team_first, key
):
    from threading import Event

    from engine import jobs, native

    change, call, _, parent, _ = session
    release = Event()
    writes = []

    def write(*args, **kwargs):
        writes.append(key)
        assert release.wait(10)
        return {"ok": True, "output": "written"}

    def submit(team):
        route = next(entry for entry in MULTIPLE if entry["executor"] == key)
        assert change(**route, executors=MULTIPLE if team else [])["enabled"]
        if team:
            return call(goal="write", targets=[key], read_only=False)
        return call(goal="write")

    monkeypatch.setattr(plugin, "neon", write)
    monkeypatch.setattr(native, "execute", write)
    monkeypatch.setattr(jobs, "window", lambda: 0.2)
    try:
        first = submit(team_first)
        assert first["state"] == "running"
        parent._current_turn_token = "later"
        pending = submit(not team_first)
        assert pending["origin"] == "pending" and pending["job_id"] == first["job_id"]
    finally:
        release.set()
    assert call(job_id=first["job_id"])["ok"]
    parent._current_turn_token = "fixture-turn"
    assert submit(not team_first)["origin"] == "duplicate"
    assert writes == [key]


def test_write_fence_and_explicit_history(session, monkeypatch):
    from threading import Event

    from engine import jobs

    change, call, _, parent, _root = session
    change(enabled=True)
    release = Event()
    writes = []

    def update(**kw):
        writes.append(1)
        assert release.wait(12)
        return {"ok": True, "output": "wrote once"}

    monkeypatch.setattr(plugin, "neon", update)
    monkeypatch.setattr(jobs, "window", lambda: 0.05)
    try:
        initial = call(goal="write")
        jid = initial["job_id"]
        assert call(goal="write", titles=["new"])["origin"] == "duplicate"
        parent._current_turn_token = "next"
        busy = call(goal="write")
        assert (
            busy["job_id"] == jid
            and busy["origin"] == "pending"
            and "admitted" not in busy
            and "error" in busy
            and "output" not in busy
        )
    finally:
        release.set()
    monkeypatch.setattr(jobs, "window", lambda: 3)
    assert call(job_id=jid)["output"] == "wrote once"
    fresh = call(goal="write")
    assert fresh["origin"] == "new" and fresh["job_id"] != jid
    parent._current_turn_token = "fixture-turn"
    assert call(goal="write")["job_id"] == jid
    parent._current_turn_token = None
    assert "error" in call(goal="write")
    assert len(writes) == 2


def test_route_guidance_and_wait_budget(session, monkeypatch):
    from engine import jobs

    change, call, hooks, parent, _ = session
    change(enabled=True, executor="astra")
    rules = hooks["pre_llm_call"](model=parent.model)["context"]
    assert "Omit read_only and required_files" in rules and "new request" in rules
    assert "Never repeat a successful task" not in rules
    rejected = call(tasks=["one"], read_only=True)
    assert (
        rejected.get("admitted") is False
        and parent.activity({}, session_id="a")["jobs"] == []
    )
    change(executor="neon")
    assert "read_only=true" in hooks["pre_llm_call"](model=parent.model)["context"]
    monkeypatch.setattr(plugin, "neon", lambda **kw: {"ok": True, "output": "done"})
    monkeypatch.setattr(jobs, "window", lambda: 4.8)
    now = [1.0]
    monkeypatch.setattr(plugin, "monotonic", lambda: now[0], raising=False)
    prior = routes.catalog

    def slow_catalog():
        now[0] += 3
        return prior()

    monkeypatch.setattr(routes, "catalog", slow_catalog)
    waits = []
    get = jobs.Supervisor.get

    def observe(pool, chat, jid, seconds, *args, **kw):
        waits.append(seconds)
        return get(pool, chat, jid, seconds, *args, **kw)

    monkeypatch.setattr(jobs.Supervisor, "get", observe)
    first = call(goal="one")
    assert first.get("admitted") is True
    assert call(job_id=first["job_id"])["output"] == "done"
    assert len(waits) == 2 and all(0 <= s <= 1.81 for s in waits), waits


def test_off_keeps_control_but_not_result_access(session, monkeypatch):
    change, call, _, parent, _ = session
    change(enabled=True)
    monkeypatch.setattr(plugin, "neon", lambda **kw: {"ok": True, "output": "private"})
    jid = call(goal="one")["job_id"]
    change(enabled=False)
    assert "error" in call(goal="new") and "error" in call(job_id=jid)
    monkeypatch.setattr(
        routes, "catalog", lambda: pytest.fail("control requires no catalog")
    )
    control = {"job_id": jid, "cancel": True}
    parent._delegate_depth = 1
    assert "error" in call(**control)
    parent._delegate_depth = 0
    parent.model = "other"
    assert "Reconcile" in call(**control)["error"]
    args = {"action": "cancel", "job_id": jid}
    assert "error" in parent.activity(args, session_id="b")
    assert "error" in parent.activity(dict(args, index=0), session_id="a")
    receipt = {"job_id": jid, "state": "complete"}
    assert parent.activity(args, session_id="a") == receipt
    parent.model = "gpt-6.3-astra"
    assert call(**control) == receipt


def test_one_summary_across_four_surfaces(session, monkeypatch):
    change, call, _, parent, _ = session
    change(enabled=True)

    def run(**kw):
        if kw["goal"] == "candidate":
            return {
                "ok": False,
                "code": "review_required",
                "review": "incomplete review",
                "error": "verify reads",
            }
        return {"ok": True, "output": "check this", "warning": "verify line"}

    monkeypatch.setattr(plugin, "neon", run)
    job = call(tasks=["candidate", "warning"], read_only=True)
    summary = job["summary"]
    assert not job["ok"] and job["completed"] == 2 and "output" not in job["results"][0]
    assert summary["counts"]["failed"] == summary["counts"]["warning"] == 1
    assert summary["counts"]["completed"] == 0
    assert (
        summary
        == parent.status()["jobs"][0]["summary"]
        == parent.activity({"history": True}, session_id="a")["jobs"][0]["summary"]
    )
    line = parent.jobs()
    assert all(
        part in line
        for part in (
            job["job_id"],
            "2/2",
            "1 failed",
            "1 warning",
            f"{summary['elapsed_ms'] / 1000:.1f}s",
        )
    )
    assert "incomplete review" not in str(parent.status()) + line
    single = call(goal="warning")
    assert (
        single["output"] == "check this"
        and single["summary"]["counts"]["warning"] == 1
        and "results" not in single
    )


def test_reconfigured_leader_cannot_read_another_leaders_result(session, monkeypatch):
    change, call, _, parent, _ = session
    change(enabled=True)
    monkeypatch.setattr(plugin, "neon", lambda **kw: {"ok": True, "output": "private"})
    job = call(goal="read", read_only=True)
    change(lead="opus")
    parent.provider, parent.model = routes.MODELS["opus"]
    for request in ({"job_id": job["job_id"]}, {"goal": "read", "read_only": True}):
        reply = call(**request)
        assert "error" in reply and "private" not in str(reply)
    assert parent.status()["jobs"][0]["summary"] == job["summary"]


def test_unreadable_limits_refuse_new_work(session, monkeypatch):
    from hermes_cli import config

    change, call, _, parent, _ = session
    policy = {"delegation": {"max_concurrent_children": 2}}
    monkeypatch.setattr(config, "load_config_readonly", lambda: policy)
    assert change(enabled=True)["effective_children"] == 2
    seen = []

    def run(**kw):
        seen.append(kw["goal"])
        return {"ok": True, "output": kw["goal"]}

    monkeypatch.setattr(plugin, "neon", run)
    args = {"tasks": ["one", "two", "three"], "read_only": True}
    policy = config.FailedConfigRead(error=OSError("private path"), fallback="defaults")
    denied = call(**args)
    assert not seen and not parent.status()["jobs"]
    assert denied["admitted"] is False and "job_id" not in denied
    assert "limits unavailable" in denied["error"] and "private path" not in str(denied)

    # A recovered copy is authoritative. The refusal must not own a receipt.
    policy = config.FailedConfigRead(
        {"delegation": {"max_concurrent_children": 2}}, error=OSError("recovered")
    )
    result = call(**args)
    assert result["origin"] == "new" and result["ok"]
    assert result["summary"]["limit"] == 2 and result["summary"]["queued_initial"] == 1
    assert sorted(seen) == sorted(args["tasks"])


@pytest.mark.parametrize("new_limit", [None, 1, 5])
def test_limits_can_change_during_preflight(session, monkeypatch, new_limit):
    from agent.subagents import spawn
    from hermes_cli import config

    from engine import native

    change, call, _, parent, _ = session
    policy = {"delegation": {"max_concurrent_children": 4}}
    monkeypatch.setattr(config, "load_config_readonly", lambda: policy)
    change(enabled=True, executor="astra", children=2)

    def refresh():
        nonlocal policy
        policy = (
            config.FailedConfigRead(error=OSError(), fallback="defaults")
            if new_limit is None
            else {"delegation": {"max_concurrent_children": new_limit}}
        )
        return False

    seen = []

    def run(parent, goal, *args, **kw):
        seen.append(goal)
        return {"ok": True, "output": goal}

    monkeypatch.setattr(spawn, "is_spawn_paused", refresh)
    monkeypatch.setattr(native, "execute", run)
    result = call(tasks=["a", "b", "c"])
    if new_limit is None:
        assert result["admitted"] is False and not seen and not parent.status()["jobs"]
    else:
        assert result["ok"] and result["summary"]["limit"] == min(2, new_limit)
        assert sorted(seen) == ["a", "b", "c"]


def test_limit_outage_keeps_admitted_queue(session, monkeypatch):
    from threading import Event

    from agent.subagents import config as delegation
    from hermes_cli import config

    from engine import jobs

    change, call, _, parent, _ = session
    policy = {}
    monkeypatch.setattr(config, "load_config_readonly", lambda: policy)
    default = delegation._get_max_concurrent_children()
    assert change(enabled=True, children=1)["hermes_children"] == default > 0
    started, release = Event(), Event()
    seen = []

    def run(**kw):
        seen.append(kw["goal"])
        started.set()
        assert release.wait(10)
        return {"ok": True, "output": kw["goal"]}

    monkeypatch.setattr(plugin, "neon", run)
    monkeypatch.setattr(jobs, "window", lambda: 0)
    args = {"tasks": ["first", "second", "third"], "read_only": True}
    jid = call(**args)["job_id"]
    try:
        assert started.wait(3)
        policy = config.FailedConfigRead(error=OSError(), fallback="defaults")
        status = parent.status()
        assert status["effective_children"] == 0 and status["children"] == 1
        assert status["jobs"][0]["summary"]["limit"] == 1
        retry = call(**args)
        assert retry["origin"] == "duplicate" and retry["job_id"] == jid
        assert call(job_id=jid)["summary"]["queued"] == 2
        stop = {"action": "stop", "job_id": jid, "index": 1}
        assert "error" in parent.activity(stop, session_id="b")
        assert parent.activity(stop, session_id="a")["state"] == "cancelled"
        parent._current_turn_token = "other"
        assert call(**args)["admitted"] is False
    finally:
        release.set()
    monkeypatch.setattr(jobs, "window", lambda: 3)
    result = call(job_id=jid)
    assert result["completed"] == 3 and result["summary"]["counts"]["cancelled"] == 1
    assert seen == ["first", "third"]


def test_disabling_during_preflight_prevents_admission(session, monkeypatch):
    from engine import native

    change, call, _, parent, _ = session
    change(enabled=True)

    admission = native.admission

    def disable(*args):
        result = admission(*args)
        assert not change(enabled=False)["enabled"]
        return result

    monkeypatch.setattr(native, "admission", disable)
    monkeypatch.setattr(
        plugin, "neon", lambda **kw: {"ok": True, "output": "should not launch"}
    )
    response = call(goal="only when enabled")
    assert response.get("admitted") is False and "error" in response
    assert not parent.status()["jobs"]


@pytest.mark.parametrize("block", ["pause", "budget"])
def test_retry_is_not_a_new_spawn(session, monkeypatch, block):
    from agent.subagents import spawn

    change, call, _, parent, _ = session
    change(enabled=True)
    seen = []

    def run(**kw):
        seen.append(kw["goal"])
        return {"ok": True, "output": "done"}

    monkeypatch.setattr(plugin, "neon", run)
    first = call(goal="once")
    assert first["ok"]
    if block == "pause":
        monkeypatch.setattr(spawn, "is_spawn_paused", lambda: True)
    else:
        monkeypatch.setattr(
            spawn, "_oneshot_spawn_budget", lambda *_: "budget exhausted"
        )
    retry = call(goal="once")
    assert retry.get("job_id") == first["job_id"] and retry["admitted"], retry
    assert retry["origin"] == "duplicate"
    parent._current_turn_token = block
    denied = call(goal="once")
    assert denied["admitted"] is False and "job_id" not in denied and "error" in denied
    assert seen == ["once"]
    assert len(parent.status()["jobs"]) == 1
    parent._current_turn_token = "fixture-turn"
    assert call(goal="once")["job_id"] == first["job_id"]
