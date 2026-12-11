import io
import json
from threading import Event

import pytest

from graphmind.agent import provider
from graphmind.agent.provider import ChatProvider, ProviderError, model_call


def test_chat_adapter_sends_bearer_only_in_header_and_requests_json(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append((request, timeout))
            return io.BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')

    monkeypatch.setenv("GRAPHMIND_LLM_API_KEY", "fixture-credential")
    monkeypatch.setenv("GRAPHMIND_LLM_MODEL", "fixture-model")
    monkeypatch.setenv("GRAPHMIND_LLM_BASE_URL", "https://example.invalid/v1/")
    monkeypatch.setattr(provider, "build_opener", lambda handler: Opener())
    configured = ChatProvider.from_environment()
    assert configured is not None and "fixture-credential" not in repr(configured)
    assert configured.plan({"question": "Impact of A05", "snapshot_id": "baseline-v1"}) == "{}"
    request, timeout = calls[0]
    assert request.full_url == "https://example.invalid/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer fixture-credential"
    assert timeout == 30
    body = json.loads(request.data)
    assert body["model"] == "fixture-model" and body["response_format"] == {"type": "json_object"}
    assert "fixture-credential" not in request.data.decode()


def test_model_wall_time_is_bounded_even_if_provider_stalls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(provider, "MODEL_TIMEOUT_SECONDS", 0.02)
    release = Event()

    def stall(_):
        release.wait(5)
        return "{}"

    try:
        with pytest.raises(ProviderError) as raised:
            model_call(stall, {})
        assert raised.value.code == "PROVIDER_TIMEOUT"
    finally:
        release.set()
