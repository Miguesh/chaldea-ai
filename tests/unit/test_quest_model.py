import json

import httpx
import pytest

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.infrastructure.quest_model import ConfiguredQuestModel, QuestModelConfig

_REPLY = json.dumps(
    {"summary": "Use the recorded opening.", "priorities": ["Check evasion."], "option": 1}
)


def test_ollama_only_requests_an_installed_model() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "example:local"}]})
        assert request.url.path == "/api/chat"
        payload = json.loads(request.content)
        assert payload["format"]["properties"]["option"]["type"] == "integer"
        return httpx.Response(200, json={"message": {"content": _REPLY}})

    gateway = ConfiguredQuestModel(
        QuestModelConfig("ollama"), transport=httpx.MockTransport(handler)
    )
    assert gateway.explain(gateway.require_access("example:local", False), "{}").option == 1
    with pytest.raises(ApplicationError, match="installed"):
        gateway.explain("another:local", "{}")
    with pytest.raises(ApplicationError, match="local model"):
        gateway.require_access("example:cloud", False)


def test_external_provider_checks_consent_and_rejects_malformed_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer fixture"
        payload = json.loads(request.content)
        assert payload["model"] == "chosen"
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": "invalid"}}]})

    gateway = ConfiguredQuestModel(
        QuestModelConfig("openai", "https://api.example.invalid/v1", "default", "fixture"),
        transport=httpx.MockTransport(handler),
    )
    assert gateway.status().external and "fixture" not in repr(gateway.config)
    with pytest.raises(ApplicationError, match="Confirm sending"):
        gateway.require_access("chosen", False)
    selected = gateway.require_access("chosen", True)
    with pytest.raises(ApplicationError, match="valid analysis"):
        gateway.explain(selected, "{}")
