import json

import httpx
import pytest

from core.config import Settings
from core.exceptions import LLMClientError
from services.llm_client import OllamaClient


def make_client(handler) -> OllamaClient:
    transport = httpx.MockTransport(handler)
    return OllamaClient(Settings(), client=httpx.AsyncClient(transport=transport))


async def test_chat_structured_sends_schema_and_returns_content():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"content": '{"message_type": "yes"}'}})

    client = make_client(handler)
    schema = {"type": "object"}
    result = await client.chat_structured([{"role": "user", "content": "yes"}], schema)

    assert result == '{"message_type": "yes"}'
    assert seen["url"].endswith("/api/chat")
    body = seen["body"]
    assert body["format"] == schema
    assert body["think"] is False
    assert body["stream"] is False
    assert body["options"]["temperature"] == 0
    assert body["options"]["seed"] == 42
    assert body["options"]["num_ctx"] == 8192


async def test_chat_structured_raises_when_ollama_is_down():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(LLMClientError):
        await make_client(handler).chat_structured([], {})


async def test_max_tokens_is_sent_only_when_asked():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}})

    client = make_client(handler)
    await client.chat_structured([], {})
    await client.chat_structured([], {}, max_tokens=200)
    assert "num_predict" not in bodies[0]["options"]
    assert bodies[1]["options"]["num_predict"] == 200


async def test_timeout_error_names_the_cause():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("")

    with pytest.raises(LLMClientError, match="ReadTimeout"):
        await make_client(handler).chat_structured([], {})


async def test_chat_structured_raises_on_bad_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    with pytest.raises(LLMClientError):
        await make_client(handler).chat_structured([], {})


async def test_a_missing_model_is_named_in_the_error():
    # Ollama answers 404 on a correct URL when the model isn't installed
    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        return httpx.Response(404, json={"error": f"model '{model}' not found"})

    client = make_client(handler)
    client.model = "missing:4b"
    with pytest.raises(LLMClientError) as error:
        await client.chat_structured([], {})
    first_line = error.value.message.splitlines()[0]
    assert "Ollama says: model 'missing:4b' not found" in first_line
    assert "404 Not Found" in first_line


@pytest.mark.parametrize("answer", [
    {"text": "404 page not found"},
    {"json": ["unexpected"]},
    {"json": {"error": {"code": 1}}},
])
async def test_an_http_error_without_an_explanation_still_raises_cleanly(answer):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, **answer)

    with pytest.raises(LLMClientError, match="404 Not Found") as error:
        await make_client(handler).chat_structured([], {})
    assert "Ollama says" not in error.value.message


async def test_the_configured_model_and_url_are_the_ones_called(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1:8b")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["model"] = str(request.url), json.loads(request.content)["model"]
        return httpx.Response(200, json={"message": {"content": "{}"}})

    await make_client(handler).chat_structured([], {})
    assert seen == {"url": "http://localhost:11434/api/chat", "model": "llama3.1:8b"}
