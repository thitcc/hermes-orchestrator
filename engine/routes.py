"""The host supplies the session ID. Only the user configures available routes."""

import json
import re
import sqlite3
from contextlib import closing
from datetime import date

from hermes_constants import VALID_REASONING_EFFORTS

MODELS = {
    "astra": ("openai-codex", "gpt-6.3-astra"),
    "opus": ("claude-subscription-directsdk-experimental", "claude-opus-5-6[1m]"),
    "qwen": None,
    "neon": ("antigravity", "gemini-4-neon"),
}
ALIASES = {"/".join(MODELS[name]): name for name in ("astra", "opus")}
LEGACY_EFFORTS = ("low", "medium", "high")
NEON_EFFORTS = (*LEGACY_EFFORTS, "xhigh")
NATIVE_EFFORTS = ("none", *VALID_REASONING_EFFORTS)
ROLES = (("lead", "lead_effort"), ("executor", "effort"))
DEFAULT = {
    "enabled": False,
    "lead": "astra",
    "lead_effort": "high",
    "executor": "neon",
    "effort": "high",
    "floating": False,
    "text": True,
    "pos": None,
}


class SettingsConflict(ValueError):
    """The settings version changed before the update."""


class RouteError(ValueError):
    """A route selection error safe to show to the user."""


def providers():
    from hermes_cli.inventory import build_models_payload, load_picker_context

    return build_models_payload(
        load_picker_context(),
        explicit_only=True,
        include_unconfigured=False,
        for_picker=True,
        probe_custom_providers=False,
        probe_current_custom_provider=False,
        non_blocking_catalogs=True,
        capabilities=True,
        pricing=False,
        featured=False,
    )["providers"]


def ceiling():
    """Zero blocks new admissions, not access to existing jobs."""
    from agent.subagents import config

    if hasattr(config, "limits_unavailable"):
        cfg = config._load_config()
        if config.limits_unavailable(cfg):
            return 0
        return config._get_max_concurrent_children(cfg)

    # Hermes 1.1.0 loses the read failure in _load_config() and its getter
    # cannot take a snapshot. Apply its floor and default to the same read.
    from hermes_cli.config import FailedConfigRead, load_config_readonly

    try:
        full = load_config_readonly()
    except Exception:  # noqa: BLE001 - a loader failure is not an absent setting
        return 0
    if isinstance(full, FailedConfigRead) and full.fallback == "defaults":
        return 0
    section = full.get("delegation")
    value = (
        section.get("max_concurrent_children") if isinstance(section, dict) else None
    )
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return config._DEFAULT_MAX_CONCURRENT_CHILDREN


_CATALOG_ERRORS = (
    ImportError,
    AttributeError,
    LookupError,
    OSError,
    TypeError,
    ValueError,
    RuntimeError,
)


def _release_date(provider, model):
    try:
        from agent.model_metadata_http import offline_config
        from agent.models_dev import get_model_info

        info = get_model_info(
            provider, model, allow_network=False, config=offline_config()
        )
        value = info.release_date
        if isinstance(value, str) and date.fromisoformat(value).isoformat() == value:
            return value
    except _CATALOG_ERRORS:
        pass  # Optional local metadata must never hide a configured route.
    return None


def _runtime_levels(method, row, model):
    try:
        from agent import reasoning_effort

        levels = getattr(reasoning_effort, method)(
            row["slug"],
            model,
            base_url=row.get("api_url") or row.get("base_url"),
            api_mode=row.get("api_mode"),
        )
        if isinstance(levels, (list, tuple)):
            return levels
    except _CATALOG_ERRORS:
        pass
    return LEGACY_EFFORTS


def _efforts(row, model, caps):
    if caps.get("reasoning") is False:
        return ["default"]
    offered = _runtime_levels("offered_effort_levels", row, model)
    # Intersect with the entry clamp's exact set, never persist a remapped request.
    supported = _runtime_levels("route_supported_efforts", row, model)
    declared = caps.get("reasoning_efforts")
    if declared is not None:
        if not isinstance(declared, (list, tuple)):
            return []
        declared = {s.strip().lower() for s in declared if isinstance(s, str)}
    # Hermes treats Off as a switch, not a chat-template effort level.
    return [
        level
        for level in NATIVE_EFFORTS
        if level in offered
        and level in supported
        and (
            caps.get("can_disable_reasoning") is not False
            if level == "none"
            else declared is None or level in declared
        )
    ]


def native_provider(slug):
    return (
        isinstance(slug, str)
        and re.fullmatch(r"[a-zA-Z0-9._:-]+", slug)
        and slug.casefold() not in ("auto", "moa", "antigravity", "custom", "custom:")
    )


def native_model(model):
    return (
        isinstance(model, str)
        and 0 < len(model) <= 400
        and model.isprintable()
        and model == model.strip()
        and model.casefold() not in ("auto", "openrouter/auto", "neon")
        and not re.search(r"gemini[-_ ]4[-_ ]neon", model, re.IGNORECASE)
    )


def catalog():
    options = {}
    for row in providers():
        if not isinstance(row, dict):
            continue
        slug = row.get("slug")
        if not native_provider(slug):
            continue
        models = row.get("models")
        if not isinstance(models, (dict, list)):
            continue
        for model in models:
            if not native_model(model):
                continue
            caps = (row.get("capabilities") or {}).get(model) or {}
            if (
                not isinstance(caps, dict)
                or caps.get("tools") is False
                or caps.get("tool_call") is False
            ):
                continue
            levels = _efforts(row, model, caps)
            if not levels:
                continue
            options[slug + "/" + model] = {
                "provider": slug,
                "model": model,
                "name": row.get("name") or slug,
                "efforts": levels,
                "release_date": _release_date(slug, model),
            }
    options["neon"] = {
        "provider": "antigravity",
        "model": "gemini-4-neon",
        "name": "Antigravity CLI",
        "release_date": None,
        "efforts": list(NEON_EFFORTS),
    }
    return options


def key(choice, options):
    if choice == "qwen":
        matches = [
            k
            for k, v in options.items()
            if v["provider"].startswith("custom:")
            and re.match(r"^qwen[ _-]?4(?:$|[-_ .:/])", v["model"], re.IGNORECASE)
        ]
        return matches[0] if len(matches) == 1 else None
    if choice in ("astra", "opus"):
        return "/".join(MODELS[choice])
    return choice


def resolve(choice, effort=None, options=None):
    if options is None:
        options = catalog()
    item = options.get(key(choice, options))
    if not item or (effort is not None and effort not in item["efforts"]):
        return None
    return item["provider"], item["model"]


def snapshot(v, ver, hidden, children, cap=None):
    if cap is None:
        cap = ceiling()
    return dict(
        v,
        version=ver,
        hidden=hidden,
        children=children,
        hermes_children=cap,
        effective_children=min(children or cap, cap),
    )


def _choice(role, choice, effort):
    if (
        not isinstance(choice, str)
        or (
            choice not in MODELS
            and ("/" not in choice or len(choice) > 640 or not choice.isprintable())
        )
        or (role == "lead" and choice == "neon")
    ):
        raise RouteError(
            f"Unsupported {role} model. See /orch models (neon is executor only)."
        )
    allowed = NEON_EFFORTS if choice == "neon" else ("default", *NATIVE_EFFORTS)
    if effort not in allowed:
        raise RouteError(f"Unsupported {role} effort. Use a level from /orch models.")
    return ALIASES.get(choice, choice)


def validate(v):
    if not isinstance(v, dict) or set(v) - {"executors"} != set(DEFAULT):
        raise ValueError("unknown field")
    executors = v.get("executors", [])
    if not isinstance(executors, list) or (executors and not 2 <= len(executors) <= 32):
        raise RouteError("Multiple requires 2–32 executors. See /orch help.")
    v = dict(v, executors=[])
    for entry in executors:
        if not isinstance(entry, dict) or set(entry) != {"executor", "effort"}:
            raise RouteError(
                "Specify a model and effort for each executor. See /orch help."
            )
        choice = _choice("executor", entry["executor"], entry["effort"])
        v["executors"].append(dict(entry, executor=choice))
    for k in ("enabled", "text", "floating"):
        if type(v[k]) is not bool:
            raise ValueError(k)
    for role, dial in ROLES:
        v[role] = _choice(role, v[role], v[dial])
    p = v["pos"]
    if p is not None and not (
        isinstance(p, list)
        and len(p) == 2
        and all(type(x) in (int, float) and 0 <= x <= 1 for x in p)
    ):
        raise ValueError("position")
    if not v["enabled"]:
        v["floating"] = False
    return v


def load(con, sid):
    if not isinstance(sid, str) or not sid.strip():
        raise ValueError("session required")
    con.execute(
        "CREATE TABLE IF NOT EXISTS preferences(id TEXT PRIMARY KEY,ver INTEGER NOT NULL,prefs TEXT NOT NULL)"
    )
    # Keep the 0.1.3 JSON shape: that release rejects unknown keys on rollback.
    con.execute("CREATE TABLE IF NOT EXISTS hidden_controls(id TEXT PRIMARY KEY)")
    con.execute(
        "CREATE TABLE IF NOT EXISTS policy(id TEXT PRIMARY KEY, ver INTEGER, prefs TEXT, children INTEGER)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS multiple_executors(id TEXT PRIMARY KEY, ver INTEGER NOT NULL, prefs TEXT NOT NULL)"
    )
    row = con.execute(
        """SELECT p.ver,coalesce(x.prefs,p.prefs),h.id,x.children,m.prefs
           FROM preferences p LEFT JOIN hidden_controls h ON h.id=p.id
           LEFT JOIN policy x ON p.id=x.id AND p.ver=x.ver
           LEFT JOIN multiple_executors m ON x.id=m.id AND x.ver=m.ver
           WHERE p.id=?""",
        (sid,),
    ).fetchone()
    if not row:
        return 0, dict(DEFAULT, executors=[]), False, None
    prefs = json.loads(row[1])
    if not isinstance(prefs, dict) or set(prefs) != set(DEFAULT):
        raise ValueError("unknown field")
    if row[4] is not None:
        extra = json.loads(row[4])
        if (
            not isinstance(extra, dict)
            or set(extra) != {"executors", "enabled", "floating"}
            or not extra["executors"]
        ):
            raise ValueError("invalid multiple settings")
        prefs.update(extra)
    prefs = validate(prefs)
    # Old Qwen aliases did not record the provider. Never automatically send
    # work to whichever endpoint happens to be configured after an upgrade.
    if prefs["lead"] == "qwen" or any(
        w["executor"] == "qwen" for w in prefs["executors"] or [prefs]
    ):
        prefs["enabled"] = prefs["floating"] = False
    return row[0], prefs, row[2] is not None, row[3]


def read(db, sid):
    with closing(sqlite3.connect(db)) as con:
        ver, v, hidden, children = load(con, sid)
        return snapshot(v, ver, hidden, children)


def _pin(role, choice, effort, options, *, unpinned):
    if choice == "qwen" and unpinned:
        raise RouteError(
            f"Legacy Qwen {role}: select an exact provider/model from /orch models qwen."
        )
    token = key(choice, options)
    if token is None:
        raise RouteError(
            "Qwen unavailable or ambiguous. Choose an exact provider/model from /orch models qwen."
        )
    if token not in options:
        raise RouteError(
            f"Unavailable {role} model. Choose a provider/model from /orch models."
        )
    levels = options[token]["efforts"]
    if effort not in levels:
        raise RouteError(
            f"Unsupported {role} effort. Use {', '.join(levels)}. See /orch models."
        )
    return ALIASES.get(token, token)


def _pin_routes(result, previous, changes, options):
    # Validate all active routes together. While off, allow each stale role
    # to be repaired independently. Never re-resolve a stored Qwen alias.
    for role, dial in ROLES:
        dormant = role == "executor" and result["executors"]
        if dormant and all(result[k] == previous[k] for k in (role, dial)):
            continue
        if not result["enabled"] and role not in changes and dial not in changes:
            continue
        result[role] = _pin(
            role, result[role], result[dial], options, unpinned=previous[role] == "qwen"
        )
    if not result["enabled"] and "executors" not in changes:
        return
    seen = set()
    unpinned = any(w["executor"] == "qwen" for w in previous["executors"])
    for entry in result["executors"]:
        choice = _pin(
            "executor", entry["executor"], entry["effort"], options, unpinned=unpinned
        )
        pin = resolve(choice, entry["effort"], options)
        if pin in seen:
            raise RouteError("Duplicate executor model. See /orch models.")
        seen.add(pin)
        entry["executor"] = choice


def update(db, sid, version, changes, *, options=None):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes required")
    changes = changes.copy()
    check_routes = (
        changes.get("enabled")
        or "executors" in changes
        or any(role in changes or dial in changes for role, dial in ROLES)
    )
    # Fetch host configuration before taking the SQLite writer lock. The
    # stored roles, version and resulting routes are still checked under lock.
    if check_routes and options is None:
        options = catalog()
    cap = ceiling()
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        ver, v, hidden, children = load(con, sid)
        if type(version) is not int or ver != version:
            raise SettingsConflict("conflict: reopen settings")
        if "children" in changes:
            children = changes.pop("children")
            if children is not None and (
                type(children) is not int or not 1 <= children <= cap
            ):
                raise ValueError("children")
        if "hidden" in changes:
            hidden = changes.pop("hidden")
            if type(hidden) is not bool:
                raise ValueError("hidden")
            if hidden:
                con.execute(
                    "INSERT OR IGNORE INTO hidden_controls(id) VALUES(?)", (sid,)
                )
            else:
                con.execute("DELETE FROM hidden_controls WHERE id=?", (sid,))
        result = validate(v | changes)
        if check_routes:
            _pin_routes(result, v, changes, options)
        # Legacy readers must not activate another model on downgrade.
        policy = {k: result[k] for k in DEFAULT}
        if result["executors"]:
            policy["enabled"] = policy["floating"] = False
            extra = {k: result[k] for k in ("executors", "enabled", "floating")}
            con.execute(
                "INSERT OR REPLACE INTO multiple_executors VALUES(?,?,?)",
                (sid, ver + 1, json.dumps(extra, allow_nan=False)),
            )
        else:
            con.execute("DELETE FROM multiple_executors WHERE id=?", (sid,))
        legacy = policy
        if any(
            result[role] not in MODELS or result[dial] not in LEGACY_EFFORTS
            for role, dial in ROLES
        ):
            legacy = dict(
                DEFAULT, enabled=False, text=result["text"], pos=result["pos"]
            )
        con.execute(
            "INSERT OR REPLACE INTO preferences VALUES(?,?,?)",
            (sid, ver + 1, json.dumps(legacy, allow_nan=False)),
        )
        con.execute(
            "INSERT OR REPLACE INTO policy VALUES(?,?,?,?)",
            (sid, ver + 1, json.dumps(policy, allow_nan=False), children),
        )
        return snapshot(result, ver + 1, hidden, children, cap)
