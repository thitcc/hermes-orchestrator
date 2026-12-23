"""Hermes 1.0.8 compatibility seam. No monkeypatching or global routing changes.
The public lifecycle request has no reasoning field. Build exactly one pinned
TaskRoute with the same factory and child runner used by the native delegate.
"""

from dataclasses import replace

from .routes import resolve


def matches(agent, choice, effort):
    route = resolve(choice)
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
        and (getattr(agent, "reasoning_config", None) or {}).get("effort") == effort
    )


def admission(parent):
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
    return api._oneshot_spawn_budget(parent, 1)


def execute(parent, goal, choice, effort):
    from agent.subagents import spawn as api
    from agent.subagents.auto_resume import refuse_waiting_duplicates
    from agent.subagents.routes import route_for_config

    selection = resolve(choice)
    if not selection:
        return {"error": "Configure exactly one custom Qwen 4 model in Hermes."}
    provider, model = selection
    cfg = {"model": model, "provider": provider, "fallback_providers": []}
    route = replace(route_for_config(cfg, parent), reasoning_effort=effort)
    if route.creds.get("provider") != provider or route.creds.get("model") != model:
        return {"error": "Refused an unexpected route."}
    tasks = [{"goal": goal}]
    routes = refuse_waiting_duplicates(tasks, [route], parent)
    if routes[0].error:
        return {"error": "Pending duplicate task."}
    _, ui, transport, record, _ = api._capture_origin()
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
    child = children[0][2]
    if not matches(child, choice, effort) or getattr(child, "_fallback_chain", None):
        api._discard_built_children(children, parent)
        return {"error": "Refused worker model, effort or fallback mismatch."}
    out = api._run_single_child(
        0,
        goal,
        child=child,
        parent_agent=parent,
        owner_session_id=ui,
        owner_transport=transport,
        owner_session_record=record,
    )
    if out.get("status") != "completed" or out.get("truncated"):
        return {
            "ok": False,
            "error": "Worker did not complete. Check artifacts before retrying.",
        }
    return {"ok": True, "output": str(out.get("summary") or "")[:32000]}
