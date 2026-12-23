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


def local_route(providers):
    matches = set()
    for item in providers or []:
        if not isinstance(item, dict):
            continue
        name, models = item.get("name"), item.get("models")
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(models, (dict, list))
        ):
            continue
        for model in models:
            if isinstance(model, str) and re.match(
                r"^qwen[ _-]?4(?:$|[-_ .:/])", model, re.IGNORECASE
            ):
                matches.add((f"custom:{name}", model))
    return next(iter(matches)) if len(matches) == 1 else None


def resolve(choice):
    if choice != "qwen":
        return MODELS[choice]
    from hermes_cli.config import load_config_readonly

    return local_route(load_config_readonly().get("custom_providers"))


def validate(v):
    if set(v) != set(DEFAULT):
        raise ValueError("unknown field")
    for k in ("enabled", "text", "floating"):
        if type(v[k]) is not bool:
            raise ValueError(k)
    for k in ("lead", "executor"):
        if (
            not isinstance(v[k], str)
            or v[k] not in MODELS
            or (k == "lead" and v[k] == "neon")
        ):
            raise ValueError(k)
    for k in ("effort", "lead_effort"):
        if k == "effort" and v["executor"] == "neon" and v[k] == "xhigh":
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
    row = con.execute(
        "SELECT ver, prefs, h.id FROM preferences p LEFT JOIN hidden_controls h ON h.id=p.id WHERE p.id=?",
        (sid,),
    ).fetchone()
    if not row:
        return 0, DEFAULT.copy(), False
    return row[0], validate(json.loads(row[1])), row[2] is not None


def read(db, sid):
    with closing(sqlite3.connect(db)) as con:
        ver, v, hidden = load(con, sid)
        return dict(v, version=ver, hidden=hidden)


def update(db, sid, version, changes):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes required")
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        ver, v, hidden = load(con, sid)
        if type(version) is not int or ver != version:
            raise ValueError("conflict: reopen settings")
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
        con.execute(
            "INSERT OR REPLACE INTO preferences VALUES(?,?,?)",
            (sid, ver + 1, json.dumps(result, allow_nan=False)),
        )
        return dict(result, version=ver + 1, hidden=hidden)
