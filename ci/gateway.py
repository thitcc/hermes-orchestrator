"""Run from plugin root: HERMES_SOURCE=/absolute/checkout python -B ci/gateway.py.

Use a short TMPDIR and a loopback-only network namespace. The only scripted
component is the local Chat Completions endpoint; no provider credentials.
"""

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, web

CAP = 6
TASKS = [f"CI_ITEM_{i}_END" for i in range(CAP + 1)]
DEADLINE = 6
PROVIDER = "custom:fixture"
MODEL = "synthetic"
ROUTE = f"{PROVIDER}/{MODEL}"


def query(path, sql):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(sql).fetchall()


async def control(home, verb, **params):
    async with asyncio.timeout(5):
        reader, writer = await asyncio.open_unix_connection(home / "gateway.sock")
        try:
            request = {"protocol": 1, "id": 1, "verb": verb, "params": params}
            writer.write((json.dumps(request) + "\n").encode())
            reply = json.loads(await reader.readline())
            assert reply["ok"], verb
            return reply["result"]
        finally:
            writer.close()
            await writer.wait_closed()


async def check(home, work, desc, peer):
    grant = await control(
        home,
        "session-ticket",
        profile_id=str(home),
        instance_id=desc["instance_id"],
        purpose="interactive",
    )
    origin = desc["api_origin"]
    assert origin.startswith("http://127.0.0.1:")
    protocols = ["hermes-gateway-v1", "hermes-gateway-ticket." + grant["ticket"]]
    db = home / "state.db"

    def admissions():
        if peer.error:
            raise peer.error
        return query(
            db,
            "SELECT target_session_id, request_id, status, outcome "
            "FROM session_admissions",
        )

    async with (
        ClientSession() as client,
        client.ws_connect(origin + "/api/ws", protocols=protocols) as ws,
    ):

        async def rpc(method, **params):
            await ws.send_json(
                {"jsonrpc": "2.0", "id": method, "method": method, "params": params}
            )
            while True:
                item = await ws.receive_json()
                if item.get("id") == method:
                    assert "result" in item, (method, item.get("error", {}).get("code"))
                    return item["result"]

        async def create(label):
            session = await rpc(
                "session.create",
                request_id=f"create-{label}",
                source="desktop",
                toolsets=["hermes_orchestrator", "file"],
                cwd=str(work),
            )
            return session["session_id"]

        async def slash(sid, cmd):
            result = await rpc("slash.exec", session_id=sid, command="orch " + cmd)
            return result["output"]

        a, b = await create("A"), await create("B")
        assert a != b
        settings = "plugin.hermes-orchestrator.settings"
        assert ROUTE in (await rpc(settings, session_id=a, catalog=True))["models"]
        snap = await rpc("session.resume", session_id=a)
        await rpc(
            "session.mutate",
            operation="model",
            request_id="pick",
            session_id=a,
            expected_revision=snap["revision"],
            expected_generation=snap["execution_generation"],
            payload={"provider": PROVIDER, "model": MODEL, "reasoning": "high"},
        )
        conf = await rpc(
            settings,
            session_id=a,
            version=0,
            changes={
                "lead": ROUTE,
                "executor": ROUTE,
                "enabled": True,
                "children": CAP,
            },
        )
        assert conf["enabled"] and conf["effective_children"] == CAP
        assert not (await rpc(settings, session_id=b))["enabled"]
        for sid, label in ((a, "A"), (b, "B")):
            result = await rpc(
                "prompt.submit",
                session_id=sid,
                input_id=f"input-{label}",
                text=f"CI_START_{label}",
            )
            assert result["status"] == "queued"

        done_b = (b, "input-B", "terminal", "completed")
        min_joins = 1 if peer.cancel else 2
        while True:
            rows = admissions()
            assert not any(
                s == a and status == "terminal" for s, _, status, _ in rows
            ), "A ended before joins"
            if done_b in rows and peer.joins >= min_joins and len(peer.started) >= CAP:
                break
            await asyncio.sleep(0.05)
        assert sorted(peer.started) == list(range(CAP))
        if peer.cancel:
            cancel = "cancel " + peer.job
            assert await slash(b, "jobs") == "No recent jobs."
            assert await slash(b, cancel) == "Unknown job."
            assert await slash(a, "jobs") == f"{peer.job} · running · 0/{len(TASKS)}"
            assert await slash(a, cancel) in ("stopping", "cancelled")
        else:
            assert time.monotonic() - peer.start > DEADLINE
            await ws.close()
        peer.release.set()
        while any(status != "terminal" for _, _, status, _ in admissions()):
            await asyncio.sleep(0.05)
        assert sorted(admissions()) == sorted(
            [(a, "input-A", "terminal", "completed"), done_b]
        )
        verify(db, home, peer, a, b)


def verify(db, home, peer, a, b):
    tools = query(
        db, "SELECT session_id, content FROM messages WHERE role='tool' ORDER BY id"
    )
    results = [json.loads(text) for sid, text in tools if sid == a]
    assert len(results) == peer.joins + 1
    assert all(r["job_id"] == peer.job for r in results)
    final = results[-1]
    state = "cancelled" if peer.cancel else "complete"
    assert final["state"] == state and final["ok"] is (not peer.cancel)
    assert final["completed"] == len(TASKS)
    if peer.cancel:
        assert sorted(peer.started) == list(range(CAP))
        assert final["results"][CAP] == {"ok": False, "code": "cancelled"}
    else:
        assert sorted(peer.started) == list(range(len(TASKS)))
        assert [x["output"] for x in final["results"]] == [
            f"DATA_{i}" for i in range(len(TASKS))
        ]
    assert query(
        home / "orchestrator/receipts.sqlite3", "SELECT id, state FROM receipts"
    ) == [(peer.job, state)]
    replies = query(
        db,
        "SELECT session_id, content FROM messages "
        "WHERE role='assistant' AND tool_calls IS NULL",
    )
    assert sorted((s, c) for s, c in replies if s in (a, b)) == sorted(
        [(a, "CI_DONE_A"), (b, "CI_DONE_B")]
    )


class Endpoint:
    def __init__(self, cancel):
        self.cancel = cancel
        self.release = asyncio.Event()
        self.started = []
        self.joins = 0
        self.job = None
        self.last_started = asyncio.Event()
        self.start = 0
        self.error = None

    async def step(self, body):
        assert body["model"] == MODEL
        users = str([m["content"] for m in body["messages"] if m["role"] == "user"])
        for i, task in enumerate(TASKS):
            if task in users:
                self.started.append(i)
                if i == CAP:
                    assert self.release.is_set() and not self.cancel, (
                        "queued item started too early"
                    )
                    self.last_started.set()
                # Keep item zero blocked until the queued item starts. This
                # forces completion order to differ from submission order.
                await self.release.wait()
                if i == 0 and not self.cancel:
                    await self.last_started.wait()
                return f"DATA_{i}"
        if "CI_START_B" in users:
            return "CI_DONE_B"
        assert "CI_START_A" in users
        tools = [m for m in body["messages"] if m["role"] == "tool"]
        if not tools:
            assert not self.start, "duplicate submission"
            self.start = time.monotonic()
            return {"tasks": TASKS}
        receipt = json.loads(tools[-1]["content"])
        if self.job is None:
            self.job = receipt["job_id"]
        assert receipt["job_id"] == self.job
        if receipt["state"] in ("running", "stopping"):
            if not self.release.is_set():
                assert receipt["active"] == CAP and receipt["total"] == len(TASKS)
            self.joins += 1
            assert self.joins <= 8
            return {"job_id": self.job}
        assert self.release.is_set(), "unexpected early terminal receipt"
        return "CI_DONE_A"

    async def respond(self, request):
        body = await request.json()
        stream = body.get("stream")
        try:
            result = await self.step(body)
        except Exception as exc:  # noqa: BLE001 - propagate to the test task via admissions()
            self.error = exc
            result = "CI_FAILED"
        msg = {"role": "assistant", "content": result}
        reason = "stop"
        if isinstance(result, dict):
            fn = {"name": "orch_execute", "arguments": json.dumps(result)}
            call = {"type": "function", "id": f"call_{self.joins}", "function": fn}
            if stream:
                call["index"] = 0
            msg.update(content=None, tool_calls=[call])
            reason = "tool_calls"
        choice = {
            "index": 0,
            "delta" if stream else "message": msg,
            "finish_reason": reason,
        }
        data = {"id": "fixture", "choices": [choice]}
        if stream:
            return web.Response(
                text=f"data: {json.dumps(data)}\n\ndata: [DONE]\n\n",
                content_type="text/event-stream",
            )
        return web.json_response(data)


# Defense in depth for local runs outside the CI network namespace.
GUARD = """
import sys

def guard(event, args):
    if event == 'socket.getaddrinfo':
        host = args[0]
    elif event in ('socket.connect', 'socket.bind') and isinstance(args[1], tuple):
        host = args[1][0]
    else:
        return
    if host not in ('127.0.0.1', 'localhost', '::1'):
        raise PermissionError('loopback only')

sys.addaudithook(guard)
"""


def setup(tmp, home, url):
    plugin = home / "plugins/hermes-orchestrator"
    shutil.copytree("engine", plugin / "engine")
    for file in ("plugin.yaml", "__init__.py"):
        shutil.copy(file, plugin)
    (tmp / "sitecustomize.py").write_text(GUARD)
    (home / "models_dev_cache.json").write_text(
        json.dumps({"offline": {"id": "offline", "env": [], "models": {}}})
    )
    config = {
        "timeouts": {
            "tools": {"sequential_call": DEADLINE, "concurrent_batch": DEADLINE}
        },
        "gateway": {"multiplex_profiles": False, "managed_workers": False},
        "delegation": {"max_concurrent_children": CAP},
        "custom_providers": [
            {
                "name": "Fixture",
                "base_url": url,
                "api_key": "loopback-only",
                "models": {MODEL: {}},
            }
        ],
        "agent": {"reasoning_effort": "high"},
        "model": {
            "provider": PROVIDER,
            "default": MODEL,
            "base_url": url,
            "context_length": 128000,
        },
        "plugins": {"enabled": ["hermes-orchestrator"], "isolation": "in_process"},
        "auxiliary": {"title_generation": {"enabled": False}},
        "platform_toolsets": {"cli": []},
    }
    (home / "config.yaml").write_text(json.dumps(config))


async def run(source, tmp, cancel):
    home, user, work = tmp / "s", tmp / "u", tmp / "w"
    for path in (home, user, work):
        path.mkdir(mode=0o700)
    assert len(os.fsencode(home / "gateway.sock")) <= 100, "Use a shorter TMPDIR"
    peer = Endpoint(cancel)
    app = web.Application()
    app.router.add_post("/v1/chat/completions", peer.respond)
    server = web.AppRunner(app, shutdown_timeout=1)
    await server.setup()
    try:
        await web.TCPSite(server, "127.0.0.1", 0).start()
        setup(tmp, home, f"http://127.0.0.1:{server.addresses[0][1]}/v1")
        env = {
            "PATH": os.defpath,
            "LANG": "C.UTF-8",
            "HOME": str(user),
            "HERMES_HOME": str(home),
            "TMPDIR": str(tmp),
            "PYTHONPATH": os.pathsep.join([str(tmp), str(source)]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HERMES_DISABLE_LAZY_INSTALLS": "1",
        }
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            "-m",
            "gateway.run",
            env=env,
            cwd=work,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            async with asyncio.timeout(60):
                while child.returncode is None:
                    try:
                        desc = await control(home, "identify")
                    except (FileNotFoundError, ConnectionRefusedError):
                        desc = {}
                    if desc.get("state") == "ready":
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError(f"Gateway exited ({child.returncode})")
            await asyncio.wait_for(check(home, work, desc, peer), timeout=90)
            return len(peer.started), peer.joins
        finally:
            peer.release.set()
            peer.last_started.set()
            if child.returncode is None:
                child.terminate()
                try:
                    await asyncio.wait_for(child.wait(), timeout=5)
                except TimeoutError:
                    child.kill()
                    await child.wait()
    finally:
        await server.cleanup()


if __name__ == "__main__":
    source = Path(os.environ["HERMES_SOURCE"])
    if (
        not __debug__
        or not source.is_absolute()
        or not (source / "gateway/run.py").is_file()
    ):
        sys.exit("Use an absolute HERMES_SOURCE checkout and Python without -O")
    if (source / ".env").exists():
        sys.exit("Use a disposable Hermes checkout without a .env file")
    for cancel in (True, False):
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="", dir=os.getenv("TMPDIR")) as folder:
            workers, joins = asyncio.run(run(source, Path(folder).resolve(), cancel))
        label = "cancel" if cancel else "disconnect"
        elapsed = time.monotonic() - start
        print(
            f"PASS gateway {label}: workers={workers}, joins={joins} ({elapsed:.1f}s)",
            flush=True,
        )
