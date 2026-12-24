"""Hermes 1.0.8 / 1.1.0 compatibility seam. No monkeypatching or global routing changes.
The public lifecycle request has no reasoning field. Build exactly one pinned
TaskRoute with the same factory and child runner used by the native delegate.
"""

from contextvars import ContextVar
from dataclasses import replace
from threading import Event, Lock, Thread

from .routes import resolve

_BUILD = Lock()  # Core child construction is not thread safe.


_READERS = {"read_file", "search_files"}
_RESTRICTED = ContextVar("orch_readers", default=False)
_ACTIVE = {}
_LOCK = Lock()


def reader_denied(session_id, name):
    # Schema refresh can reintroduce writes. Guard dispatch too, including
    # copied contexts and children whose session ID rotates on compression.
    if name in _READERS:
        return False
    if _RESTRICTED.get():
        return True
    with _LOCK:
        return bool(session_id) and any(
            c.session_id == session_id for c in _ACTIVE.values()
        )


def matches(agent, choice, effort, route=None):
    route = route or resolve(choice)
    if not route:
        return False
    provider, model = route
    actual = getattr(agent, "provider", None)
    if actual == "custom":
        actual = getattr(agent, "requested_provider", None)
    return (
        isinstance(actual, str)
        and actual.casefold() == provider.casefold()
        and getattr(agent, "model", None) == model
        and (
            effort == "default"
            or (getattr(agent, "reasoning_config", None) or {}).get("effort") == effort
        )
    )


def admission(parent, count=1):
    from agent.subagents import spawn as api
    from tools.context import host_feature_refusal, is_interrupted

    if (
        host_feature_refusal("delegation", "orch_execute")
        or is_interrupted()
        or api.is_spawn_paused()
    ):
        return "Delegation paused or unavailable."
    if (
        api._get_max_concurrent_children() < 1
        or api._get_max_spawn_depth() < 1
        or getattr(parent, "_delegate_depth", 0)
    ):
        return "Delegation is not permitted at this depth."
    return api._oneshot_spawn_budget(parent, count)


def execute(
    parent, goal, choice, effort, *, selection=None, cancel=None, readers=False
):
    from agent.subagents import spawn as api
    from agent.subagents.auto_resume import refuse_waiting_duplicates
    from agent.subagents.routes import route_for_config

    selection = selection or resolve(choice)
    if not selection:
        return {"error": "Executor not available. Check /orch models."}
    provider, model = selection
    cfg = {"model": model, "provider": provider, "fallback_providers": []}
    route = replace(
        route_for_config(cfg, parent),
        reasoning_effort=None if effort == "default" else effort,
    )
    if readers:
        route = replace(route, toolsets=["file"])
    if route.creds.get("provider") != provider or route.creds.get("model") != model:
        return {"error": "Refused an unexpected route."}
    tasks = [{"goal": goal}]
    routes = refuse_waiting_duplicates(tasks, [route], parent)
    if routes[0].error:
        return {"error": "Pending duplicate task."}
    _, ui, transport, record, _ = api._capture_origin()
    with _BUILD:
        if api.is_spawn_paused() or (cancel and cancel.is_set()):
            return {"error": "Worker stopped."}
        children, err = api._build_children(
            tasks,
            [None],
            routes,
            top_role="worker",
            max_iterations=api.delegate_tool_config._get_max_iterations(),
            parent_agent=parent,
            live_deleg_id=None,
            live_writers=[],
        )
    if err or not children:
        return {"error": "Worker could not start."}
    restriction = None
    ready = False
    ended = Event()
    watcher = None
    try:
        child = children[0][2]
        if not matches(child, choice, effort, selection) or getattr(
            child, "_fallback_chain", None
        ):
            return {"error": "Refused worker model, effort or fallback mismatch."}
        if readers:
            allowed = _READERS
            child.tools = [t for t in child.tools if t["function"]["name"] in allowed]
            child.valid_tool_names = {t["function"]["name"] for t in child.tools}
            if not child.valid_tool_names or not getattr(child, "session_id", None):
                return {"error": "Cannot verify a file reader."}
            with _LOCK:
                _ACTIVE[id(child)] = child
            restriction = _RESTRICTED.set(True)
        if cancel is not None:
            from agent.subagents.child_run import _signal_child_stop

            def watch():
                while not ended.wait(0.15):
                    if cancel.is_set() and not ended.is_set():
                        _signal_child_stop(child, "Orchestrator stopped")
                        return

            if cancel.is_set():
                return {"error": "Cancelled before start."}
            watcher = Thread(target=watch, daemon=True)
            watcher.start()
        ready = True
        out = api._run_single_child(
            0,
            goal,
            child=child,
            parent_agent=parent,
            owner_session_id=ui,
            owner_transport=transport,
            owner_session_record=record,
        )
    finally:
        ended.set()
        if ready and watcher is not None:
            # A host stop already in flight must not block teardown indefinitely.
            watcher.join(timeout=0.25)
        if restriction is not None:
            _RESTRICTED.reset(restriction)
            with _LOCK:
                _ACTIVE.pop(id(child), None)
        if not ready:
            api._discard_built_children(children, parent)
    if out.get("status") != "completed" or out.get("truncated"):
        return {
            "ok": False,
            "error": "Worker did not complete. Check artifacts before retrying.",
        }

    if (
        not matches(child, choice, effort, selection)
        or not str(out.get("summary") or "").strip()
    ):
        return {"error": "Unverified worker response."}
    return {
        "ok": True,
        "provider": provider,
        "model": model,
        "effort": effort,
        "output": str(out["summary"])[:32000],
    }
