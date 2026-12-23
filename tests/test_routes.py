from concurrent.futures import ThreadPoolExecutor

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
