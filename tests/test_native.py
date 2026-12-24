"""Exercise real child construction and lifecycle; replace only inference, prohibit network."""

import socket

import yaml

from engine import native, routes


def test_native_worker(tmp_path, monkeypatch):
    def offline(*a, **kw):
        raise AssertionError("unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    from run_agent import AIAgent

    model = "qwen4-demo"
    config = {
        "custom_providers": [
            {
                "name": "Example",
                "base_url": "http://127.0.0.1:18993/v1",
                "api_key": "fixture-only",
                "models": {model: {}},
            }
        ]
    }
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
    assert routes.resolve("qwen") == ("custom:example", model)
    seen = []

    restricted = []

    def no_inference(self, *a, **kw):
        if seen:
            from agent.tool_snapshot import refresh_agent_mcp_tools

            initial = self.valid_tool_names.copy()
            refresh_agent_mcp_tools(self, content_aware=True)
            restricted.append(
                (
                    initial,
                    self.session_id,
                    native.reader_denied(self.session_id, "write_file"),
                    native.reader_denied(self.session_id, "read_file"),
                )
            )

        seen.append(
            (
                self.model,
                self.provider,
                getattr(self, "requested_provider", None),
                self.reasoning_config,
                self.base_url,
            )
        )
        return {"completed": True, "final_response": "fixture-complete", "messages": []}

    monkeypatch.setattr(AIAgent, "run_conversation", no_inference)
    parent = AIAgent(
        provider="custom",
        api_key="other-fixture",
        model="test-root",
        base_url="http://127.0.0.1:18992/v1",
        quiet_mode=True,
        enabled_toolsets=["file"],
        skip_memory=True,
        skip_context_files=True,
        load_soul_identity=False,
        reasoning_config={"enabled": True, "effort": "high"},
    )
    try:
        answer = native.execute(parent, "contract-test", "qwen", "low")
        assert answer.get("ok") and "fixture-complete" in answer["output"], (
            answer,
            seen,
        )
        assert (
            len(seen) == 1 and seen[0][3]["effort"] == "low" and ":18993" in seen[0][-1]
        )
        batch = native.execute(parent, "analysis", "qwen", "low", readers=True)
        assert batch.get("ok") and restricted, batch
        names, sid, deny, allow = restricted[0]
        assert names == {"read_file", "search_files"} and deny and not allow
        assert not native.reader_denied(sid, "write_file")
        assert parent.reasoning_config["effort"] == "high"
    finally:
        parent.close()
