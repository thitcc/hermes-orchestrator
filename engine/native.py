"""Hermes compatibility seam. No monkeypatching or global routing changes.
The public lifecycle request has no reasoning field. Build exactly one pinned
TaskRoute with the same factory and child runner used by the native delegate.
"""

from contextvars import ContextVar
from dataclasses import replace
from threading import Event, Lock, Thread

from .routes import NATIVE_EFFORTS, ceiling, key, native_model, native_provider, resolve

_BUILD = Lock()  # Core child construction is not thread safe.
_UNSET = object()


_READERS = {"read_file", "search_files"}
_RESTRICTED = ContextVar("orch_readers", default=False)
_WORKER = ContextVar("orch_worker", default=None)
_ACTIVE = {}
_LOCK = Lock()


def observe_end(session_id=None, turn_exit_reason=None, **kw):
    # Hermes copies the worker context into the child and hook threads. Check
    # the live ID too: compaction can rotate it, and nested turns share context.
    worker = _WORKER.get()
    if worker and session_id and turn_exit_reason == "guardrail_halt":
        child, halted = worker
        if session_id == getattr(child, "session_id", None):
            halted.set()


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


def current_effort(agent):
    config = getattr(agent, "reasoning_config", None)
    if not isinstance(config, dict):
        return None
    if config.get("enabled") is False:
        return "none"
    level = config.get("effort")
    return level if level != "none" else None


def matches(agent, choice, effort, route=None):
    route = route or resolve(choice, effort)
    if not route:
        return False
    provider, model = route
    actual = getattr(agent, "provider", None)
    if actual == "custom" and provider.startswith("custom:"):
        actual = getattr(agent, "requested_provider", None)
    return (
        isinstance(actual, str)
        and actual.casefold() == provider.casefold()
        and getattr(agent, "model", None) == model
        and (effort == "default" or current_effort(agent) == effort)
    )


def admission(parent, limit):
    """Return the checked concurrency limit and any refusal for new work."""
    from agent.subagents import spawn as api
    from tools.context import host_feature_refusal, is_interrupted

    if (
        host_feature_refusal("delegation", "orch_execute")
        or is_interrupted()
        or api.is_spawn_paused()
    ):
        return 0, "Delegation paused or unavailable."
    if api._get_max_spawn_depth() < 1 or getattr(parent, "_delegate_depth", 0):
        return 0, "Delegation is not permitted at this depth."
    # Recheck after preflight, before charging any one-shot budget. A later
    # host snapshot can tighten but never raise the original chat limit.
    limit = min(limit, ceiling())
    if limit < 1:
        return (
            0,
            "Delegation limits unavailable. Check Hermes configuration. No task sent.",
        )
    return limit, None


def charge(parent, count):
    """Only the owner of a new receipt consumes the host's one-shot budget."""
    from agent.subagents import spawn as api

    return api._oneshot_spawn_budget(parent, count)


def _observe(child, progress):
    # Only wrap this child's own callback. Preserve Hermes' event relay and
    # batch flush. The runner emits start *after* registering the live child.
    relay = getattr(child, "tool_progress_callback", None)
    sub = getattr(child, "_subagent_id", None)
    sid = getattr(child, "session_id", None)

    def observe(event_type, tool_name=None, *args, **kwargs):
        try:
            if event_type == "subagent.start":
                if all(isinstance(v, str) and v for v in (sub, sid)):
                    progress("native_identity", (sub, sid))
            elif event_type in ("tool.started", "delegate.tool_started"):
                progress(
                    {"read_file": "native_read", "search_files": "native_search"}.get(
                        tool_name, "native_tool"
                    ),
                    0,
                )
            elif event_type in ("tool.completed", "delegate.tool_completed"):
                progress("native_update", 0)
        finally:
            if relay:
                relay(event_type, tool_name, *args, **kwargs)

    if hasattr(relay, "_flush"):
        observe._flush = relay._flush
    child.tool_progress_callback = observe
    return relay


def _has_reader(parent, cap):
    from agent.subagents.toolsets import _resolve_child_toolsets
    from tools.schemas import registry
    from tools.toolsets import _select_tool_names

    # A file-only cap makes this a leaf. Apply the host's parent intersection
    # and denies, but never count inherited MCP tools or write-only schemas.
    enabled, disabled = _resolve_child_toolsets(parent, cap, "leaf")
    if "file" not in enabled:
        return False
    names = _select_tool_names(cap, disabled, quiet_mode=True) & _READERS
    return bool(registry.get_definitions(names, quiet=True))


def _checked_route(parent, tasks, choice, effort, selection, *, readers):
    if type(readers) is not bool:
        return None, "Cannot verify worker permissions."
    if not isinstance(selection, tuple) or len(selection) != 2:
        return None, "Executor not available. Check /orch models."
    try:
        from agent.subagents.auto_resume import refuse_waiting_duplicates
        from agent.subagents.routes import route_for_config

        provider, model = selection
        cfg = {"model": model, "provider": provider, "fallback_providers": []}
        # The caller checked the full catalog. Bind aliases to that exact pin
        # independently of tool permissions, without rebuilding the picker.
        pin = f"{provider}/{model}"
        if (
            not native_provider(provider)
            or not native_model(model)
            or effort not in ("default", *NATIVE_EFFORTS)
            or key(choice, {pin: cfg}) != pin
        ):
            return None, "Refused an unexpected route."
        route = replace(
            route_for_config(cfg, parent),
            reasoning_effort=None if effort == "default" else effort,
        )
        # An explicit [] disables startup fallback and parent-chain inheritance.
        # Only a built child can confirm its actual chain and effective effort.
        if (
            route.error
            or route.profile_home is not None
            or route.creds.get("provider") != provider
            or route.creds.get("model") != model
            or route.routing_cfg.get("fallback_providers") != []
        ):
            return None, "Refused an unexpected route."
        if readers:
            route = replace(route, toolsets=["file"])
            if not _has_reader(parent, route.toolsets):
                return None, "Cannot verify a file reader."
        routes = refuse_waiting_duplicates(tasks, [route], parent)
        if routes[0].error:
            return None, "Pending duplicate task."
        return routes, None
    except Exception:  # noqa: BLE001 - resolver errors can include credentials
        return None, "Cannot verify the native executor. Check /orch models."


def preflight(parent, goal, choice, effort, selection, readers=True) -> str | None:
    """Use the caller's catalog selection; never retain credentials for dispatch."""
    _, error = _checked_route(
        parent, [{"goal": goal}], choice, effort, selection, readers=readers
    )
    return error


def execute(
    parent,
    goal,
    choice,
    effort,
    *,
    selection=_UNSET,
    cancel=None,
    readers=False,
    progress=None,
):
    from agent.subagents import spawn as api

    # Legacy direct calls can omit the pin. Never replace an invalid supplied one.
    if selection is _UNSET:
        selection = resolve(choice, effort)
    tasks = [{"goal": goal}]
    routes, error = _checked_route(
        parent, tasks, choice, effort, selection, readers=readers
    )
    if error:
        return {"error": error}
    provider, model = selection
    _, ui, transport, record, _ = api._capture_origin()
    with _BUILD:
        if cancel and cancel.is_set():
            return {
                "ok": False,
                "code": "cancelled",
                "error": "Cancelled before start.",
            }
        if api.is_spawn_paused():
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
    halted = Event()
    worker = None
    ready = False
    ended = Event()
    watcher = None
    sent = False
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
                nonlocal sent
                while not ended.wait(0.15):
                    if cancel.is_set() and not ended.is_set():
                        if not getattr(child, "_interrupt_requested", False):
                            sent = True
                            _signal_child_stop(child, "Orchestrator stopped")
                        return

            if cancel.is_set():
                return {
                    "ok": False,
                    "code": "cancelled",
                    "error": "Cancelled before start.",
                }
            watcher = Thread(target=watch, daemon=True)
            watcher.start()
        if progress is not None:
            relay = _observe(child, progress)
        worker = _WORKER.set((child, halted))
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
        if worker is not None:
            _WORKER.reset(worker)
        ended.set()
        if ready and progress is not None:
            child.tool_progress_callback = relay
        if ready and watcher is not None:
            # A host stop already in flight must not block teardown indefinitely.
            watcher.join(timeout=0.25)
        if restriction is not None:
            _RESTRICTED.reset(restriction)
            with _LOCK:
                _ACTIVE.pop(id(child), None)
        if not ready:
            api._discard_built_children(children, parent)
    # A completed runner can still return unfinished work. Older hosts omit
    # the cause or report completion even after a tool guardrail stopped it.
    if (
        out.get("status") != "completed"
        or out.get("truncated")
        or out.get("exit_reason", "completed") != "completed"
        or halted.is_set()
    ):
        # Only an actual interrupt after our signal acknowledges our stop.
        code = out.get("status")
        if code == "interrupted" and sent:
            code = "cancelled"
        if code not in ("cancelled", "interrupted", "timeout"):
            code = "failed"
        return {
            "ok": False,
            "code": code,
            **({"truncated": "executor"} if out.get("truncated") else {}),
            "error": "Executor reported incomplete output. Check artifacts before retrying."
            if out.get("truncated")
            else f"Worker stopped ({code}). Check artifacts before retrying.",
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
        **(
            {
                "truncated": "adapter",
                "warning": "Output shortened by adapter. Verify the omitted portion before relying on it.",
            }
            if len(str(out["summary"])) > 32000
            else {}
        ),
    }
