"""The numbers for Prometheus: they count the right things and hold nothing personal."""

import json
import re
import socket
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY, generate_latest

from core.config import Settings
from core.exceptions import LLMClientError
from main import create_app
from schemas.chat import ChatRequest
from services.llm_client import OllamaClient
from tests.fakes import sign_up

MONITORING = Path(__file__).parent.parent / "monitoring"


def value(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0


async def test_chat_messages_and_confirmed_trips_are_counted(chat_service):
    before = value("travel_chat_messages_total", status="collecting"), value("travel_trips_confirmed_total")
    # "yes" again must not count the same trip twice
    for message in ("7 days in Italy, 1500 euros, 4 stars", "June 10, 2 people", "yes", "yes"):
        await chat_service.handle(ChatRequest(session_id="session_12345", message=message))
    assert value("travel_chat_messages_total", status="collecting") == before[0] + 2
    assert value("travel_trips_confirmed_total") == before[1] + 1


@pytest.mark.parametrize(("answer", "result"), [
    (httpx.Response(200, json={"message": {"content": "{}"}, "prompt_eval_count": 30, "eval_count": 7}), "ok"),
    (httpx.Response(500), "error"),
    (httpx.ReadTimeout("slow"), "timeout"),
])
async def test_calls_to_the_model_are_counted(answer, result):
    def reply(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    calls = value("travel_llm_calls_total", task="read_message", result=result)
    tokens = value("travel_llm_tokens_total", kind="written")
    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        llm = OllamaClient(Settings(), client)
        try:
            await llm.chat_structured([], {"title": "Extraction"})
        except LLMClientError:
            assert result != "ok"
    assert value("travel_llm_calls_total", task="read_message", result=result) == calls + 1
    assert value("travel_llm_tokens_total", kind="written") == tokens + (7 if result == "ok" else 0)


def test_api_calls_are_counted_by_route_and_not_by_address(client):
    before = value("travel_http_requests_total", method="GET", route="/health", status="200")
    client.get("/health")
    client.get("/no-such-page")
    assert value("travel_http_requests_total", method="GET", route="/health", status="200") == before + 1
    assert b"no-such-page" not in generate_latest()


def test_nothing_personal_is_in_the_metrics(client):
    sign_up(client, email="secret-person@example.com", full_name="Secret Person")
    client.post("/chat", json={"session_id": "session_secret", "message": "7 days in Italy, 1500 euros, 4 stars"})
    text = generate_latest().decode().lower()
    assert not re.search(r"secret|italy", text)


def test_metrics_have_a_port_of_their_own(chat_service):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    app = create_app(chat_service=chat_service, settings=Settings(METRICS_PORT=port))
    with TestClient(app) as web:
        assert web.get("/metrics").status_code == 404
        assert "travel_chat_messages_total" in httpx.get(f"http://127.0.0.1:{port}/metrics").text
        # a second backend on the same port still starts
        with TestClient(create_app(chat_service=chat_service, settings=Settings(METRICS_PORT=port))) as second:
            assert second.get("/health").status_code == 200


def test_the_dashboard_and_the_alerts_only_use_metrics_that_exist():
    dashboard = (MONITORING / "grafana/dashboards/travel-planner.json").read_text("utf-8")
    json.loads(dashboard)
    used = set(re.findall(r"travel_\w+", dashboard + (MONITORING / "alerts.yml").read_text("utf-8")))
    known = {line.split()[2] for line in generate_latest().decode().splitlines() if line.startswith("# TYPE travel_")}
    assert used and {re.sub(r"_(?:bucket|sum|count)$", "", name) for name in used} <= known
