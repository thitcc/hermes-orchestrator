import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest


def test_route(tmp_path):
    from engine import routes as r

    a, b = "local-a", "local-b"
    db = tmp_path / "prefs.db"
    assert not r.read(db, a)["enabled"]
    assert r.update(db, "neon", 0, {"effort": "xhigh"})["effort"] == "xhigh"
    for invalid in ({"lead_effort": "xhigh"}, {"executor": "astra", "effort": "xhigh"}):
        with pytest.raises(ValueError):
            r.update(db, "reject", 0, invalid)
    assert (
        r.update(
            db,
            a,
            0,
            {"enabled": True, "lead": "qwen", "executor": "astra", "effort": "low"},
        )["version"]
        == 1
    )
    with ThreadPoolExecutor(4) as pool:
        assert (
            list(pool.map(lambda key: r.read(db, key)["enabled"], [a, b] * 20))
            == [True, False] * 20
        )
    assert r.read(db, b)["executor"] == "neon"
    for bad in (
        {"lead": "neon"},
        {"executor": "paid"},
        {"enabled": 1},
        {"pos": [0, 5]},
        {"pos": [0, float("nan")]},
        {"effort": "invalid"},
        {"session_id": "local-b"},
    ):
        with pytest.raises(ValueError):
            r.update(db, a, 1, bad)
    with pytest.raises(ValueError, match="conflict"):
        r.update(db, a, 0, {"executor": "opus"})
    snap = r.read(db, a)
    r.update(db, a, 1, {"executor": "opus", "floating": True, "pos": [0.5, 0.2]})
    with ThreadPoolExecutor(2) as pool:

        def write_one(i):
            try:
                return r.update(db, b, 0, {"executor": i})["version"]
            except ValueError:
                return 0

        assert sorted(pool.map(write_one, ["astra", "opus"])) == [0, 1]
    assert snap["executor"] == "astra" and r.read(db, a)["executor"] == "opus"


def test_inventory_and_limits_do_not_block_other_writers(tmp_path, monkeypatch):
    from engine import routes as r

    db = tmp_path / "prefs"
    inventory = r.providers()

    def unlocked(value):
        with closing(sqlite3.connect(db, timeout=0)) as other:
            other.execute("BEGIN IMMEDIATE")
        return value

    monkeypatch.setattr(r, "providers", lambda: unlocked(inventory))
    monkeypatch.setattr(r, "ceiling", lambda: unlocked(4))
    saved = r.update(db, "a", 0, {"enabled": True, "children": 2})
    assert saved["enabled"] and saved["effective_children"] == 2


def test_catalog_and_pinned_preferences(tmp_path, monkeypatch):
    from engine import routes as r

    assert hasattr(r, "catalog")
    data = [
        {
            "slug": "custom:studio",
            "name": "GPU Host",
            "models": ["Qwen4-Demo", "other"],
        },
        {"slug": "anthropic", "models": ["claude-opus-5-6[1m]"]},
    ]
    monkeypatch.setattr(r, "providers", lambda: data)
    assert not r.resolve("opus") and r.resolve("qwen") == (
        "custom:studio",
        "Qwen4-Demo",
    )
    db = tmp_path / "prefs"
    monkeypatch.setattr(r, "ceiling", lambda: 4)
    out = r.update(db, "a", 0, {"lead": "qwen", "children": 3, "enabled": True})
    assert out["lead"] == "custom:studio/Qwen4-Demo" and out["effective_children"] == 3
    data[0]["slug"] = "custom:changed"
    assert not r.resolve(out["lead"])
    monkeypatch.setattr(r, "ceiling", lambda: 2)
    assert r.read(db, "a")["effective_children"] == 2
    for bad in [0, True, 3, 1.5]:
        with pytest.raises(ValueError):
            r.update(db, "a", 1, {"children": bad})
    assert r.update(db, "a", 1, {"children": None})["children"] is None
    assert r.read(db, "b")["version"] == 0
    with pytest.raises(ValueError):
        r.update(db, "a", 2, {"lead": "unknown/Model"})


@pytest.mark.parametrize("role,dial", [("lead", "lead_effort"), ("executor", "effort")])
def test_unpinned_legacy_route_requires_confirmation(tmp_path, role, dial):
    from engine import routes as r

    db = tmp_path / "legacy"
    with closing(sqlite3.connect(db)) as con, con:
        con.execute(
            "CREATE TABLE preferences(id TEXT PRIMARY KEY,ver INTEGER NOT NULL,prefs TEXT NOT NULL)"
        )
        con.execute(
            "INSERT INTO preferences VALUES(?,?,?)",
            ("a", 1, json.dumps(r.DEFAULT | {"enabled": True, role: "qwen"})),
        )
    assert not r.read(db, "a")["enabled"]
    before = r.update(db, "a", 1, {"enabled": False, "hidden": True})
    assert before[role] == "qwen" and not before["enabled"]
    for changes in ({"enabled": True}, {dial: "low"}, {role: "qwen", "enabled": True}):
        with pytest.raises(ValueError, match="provider/model"):
            r.update(db, "a", 2, changes)
        assert r.read(db, "a") == before
    pin = "custom:studio/Qwen4-Demo"
    selected = r.update(db, "a", 2, {role: pin, dial: "low"})
    assert not selected["enabled"] and selected[role] == pin
    again = r.update(db, "a", 3, {"enabled": True})
    assert again["enabled"] and again[role] == pin and again[dial] == "low"
    with closing(sqlite3.connect(db)) as con:
        assert not json.loads(
            con.execute("SELECT prefs FROM preferences").fetchone()[0]
        )["enabled"]
