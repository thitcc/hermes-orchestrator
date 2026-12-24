"""The authority supplies the session ID. No route is ever selected by the LLM."""

import json
import re
import sqlite3
from contextlib import closing

MODELS = {
    "astra": ("openai-codex", "gpt-6.3-astra"),
    "opus": ("claude-subscription-directsdk-experimental", "claude-opus-5-6[1m]"),
    "qwen": None,
    "neon": ("antigravity", "gemini-4-neon"),
}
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
    from agent.subagents.config import _get_max_concurrent_children

    return _get_max_concurrent_children()


def catalog():
    options = {}
    for row in providers():
        if not isinstance(row, dict):
            continue
        slug = row.get("slug")
        if (
            not isinstance(slug, str)
            or not re.fullmatch(r"[a-zA-Z0-9._:-]+", slug)
            or slug in ("auto", "moa", "antigravity", "custom")
        ):
            continue
        models = row.get("models")
        if not isinstance(models, (dict, list)):
            continue
        for model in models:
            if (
                not isinstance(model, str)
                or not model
                or len(model) > 400
                or not model.isprintable()
                or model != model.strip()
                or model.casefold() in ("auto", "openrouter/auto")
                or re.search(r"gemini[-_ ]4[-_ ]neon", model, re.IGNORECASE)
            ):
                continue
            caps = (row.get("capabilities") or {}).get(model) or {}
            if caps.get("tools") is False or caps.get("tool_call") is False:
                continue
            levels = [
                s
                for s in ("low", "medium", "high")
                if not caps.get("reasoning_efforts") or s in caps["reasoning_efforts"]
            ]
            if caps.get("reasoning") is False:
                levels = ["default"]
            if not levels:
                continue
            options[slug + "/" + model] = {
                "provider": slug,
                "model": model,
                "name": row.get("name") or slug,
                "efforts": levels,
            }
    options["neon"] = {
        "provider": "antigravity",
        "model": "gemini-4-neon",
        "name": "Antigravity CLI",
        "efforts": ["low", "medium", "high", "xhigh"],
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


def snapshot(v, ver, hidden, children):
    cap = ceiling()
    return dict(
        v,
        version=ver,
        hidden=hidden,
        children=children,
        hermes_children=cap,
        effective_children=min(children or cap, cap),
    )


def validate(v):
    if not isinstance(v, dict) or set(v) != set(DEFAULT):
        raise ValueError("unknown field")
    for k in ("enabled", "text", "floating"):
        if type(v[k]) is not bool:
            raise ValueError(k)
    for k in ("lead", "executor"):
        if (
            not isinstance(v[k], str)
            or (
                v[k] not in MODELS
                and ("/" not in v[k] or len(v[k]) > 640 or not v[k].isprintable())
            )
            or (k == "lead" and v[k] == "neon")
        ):
            raise ValueError(k)
    for k in ("effort", "lead_effort"):
        if k == "effort" and v["executor"] == "neon" and v[k] == "xhigh":
            continue
        if v[k] == "default" and v["executor" if k == "effort" else "lead"] != "neon":
            continue
        if v[k] not in ("low", "medium", "high"):
            raise ValueError(k)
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
    row = con.execute(
        "SELECT p.ver,coalesce(x.prefs,p.prefs),h.id,x.children FROM preferences p LEFT JOIN hidden_controls h ON h.id=p.id LEFT JOIN policy x ON p.id=x.id AND p.ver=x.ver WHERE p.id=?",
        (sid,),
    ).fetchone()
    if not row:
        return 0, DEFAULT.copy(), False, None
    prefs = validate(json.loads(row[1]))
    # Old Qwen aliases did not record the provider. Never automatically send
    # work to whichever endpoint happens to be configured after an upgrade.
    if "qwen" in (prefs["lead"], prefs["executor"]):
        prefs["enabled"] = prefs["floating"] = False
    return row[0], prefs, row[2] is not None, row[3]


def read(db, sid):
    with closing(sqlite3.connect(db)) as con:
        ver, v, hidden, children = load(con, sid)
        return snapshot(v, ver, hidden, children)


def update(db, sid, version, changes):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes required")
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        ver, v, hidden, children = load(con, sid)
        if type(version) is not int or ver != version:
            raise ValueError("conflict: reopen settings")
        changes = changes.copy()
        if "children" in changes:
            children = changes.pop("children")
            if children is not None and (
                type(children) is not int or not 1 <= children <= ceiling()
            ):
                raise ValueError("children")
        if "hidden" in changes:
            changes = changes.copy()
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
        if changes.get("enabled") or set(changes) & {
            "lead",
            "executor",
            "lead_effort",
            "effort",
        }:
            options = catalog()
            for role, dial in [("lead", "lead_effort"), ("executor", "effort")]:
                if not result["enabled"] and not {role, dial} & set(changes):
                    continue
                token = key(result[role], options)
                if (
                    token not in options
                    or result[dial] not in options[token]["efforts"]
                ):
                    raise ValueError("Unavailable model or effort. Use /orch models.")
                if result[role] == "qwen":
                    result[role] = token
        # Legacy readers must not activate another model on downgrade.
        legacy = result
        if any(result[k] not in MODELS for k in ("lead", "executor")) or "default" in (
            result["lead_effort"],
            result["effort"],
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
            (sid, ver + 1, json.dumps(result, allow_nan=False), children),
        )
        return snapshot(result, ver + 1, hidden, children)
