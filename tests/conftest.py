import pytest


def inventory(*args, **kw):
    return {
        "providers": [
            {"slug": "openai-codex", "name": "Codex", "models": ["gpt-6.3-astra"]},
            {
                "slug": "claude-subscription-directsdk-experimental",
                "name": "Claude Code (subscription)",
                "models": ["claude-opus-5-6[1m]"],
            },
            {
                "slug": "anthropic",
                "name": "Anthropic",
                "models": ["claude-opus-5-6[1m]"],
            },
            {
                "slug": "custom:studio",
                "name": "Local Models",
                "models": ["Qwen4-Demo", "other"],
            },
        ]
    }


@pytest.fixture(autouse=True)
def offline_picker(request, monkeypatch):
    if request.module.__name__.endswith("test_native"):
        return
    from hermes_cli import inventory as picker

    monkeypatch.setattr(picker, "build_models_payload", inventory)
