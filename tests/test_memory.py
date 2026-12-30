"""The place where Long-Term Memory plugs in. The memory itself doesn't exist yet."""

import asyncio

import pytest

import services.chat_service as chat_module
from agents.graph import build_graph
from schemas.chat import ChatRequest
from services.chat_service import ChatService
from services.memory import TravelPreferences
from tests.conftest import TODAY


class FakeMemory:
    def __init__(self, known=None, wait=0):
        self.known = known or {}
        self.wait = wait
        self.asked = []

    async def retrieve(self, user_id):
        self.asked.append(user_id)
        await asyncio.sleep(self.wait)
        found = self.known.get(user_id)
        if isinstance(found, Exception):
            raise found
        return found

    async def save(self, user_id, preferences):
        self.known[user_id] = preferences

    async def forget(self, user_id):
        self.known.pop(user_id, None)


def service(fake_llm, memory=None):
    return ChatService(build_graph(fake_llm, today=lambda: TODAY), memory=memory)


async def say(chat, message="hi", session="session_12345", user_id="u1"):
    return await chat.handle(ChatRequest(session_id=session, message=message), user_id=user_id)


async def state(chat, user_id="u1", session="session_12345"):
    return (await chat.graph.aget_state({"configurable": {"thread_id": f"{user_id}:{session}"}})).values


async def test_preferences_are_loaded_once_when_a_chat_starts(fake_llm):
    memory = FakeMemory({"u1": TravelPreferences(guest_nationality="EG", interests=["history"])})
    chat = service(fake_llm, memory)
    await say(chat)
    await say(chat, "7 days in Italy, 1500 euros, 4 stars")
    assert memory.asked == ["u1"]
    saved = await state(chat)
    assert saved["user_id"] == "u1"
    assert saved["preferences"]["guest_nationality"] == "EG"
    await say(chat, session="session_67890")
    assert memory.asked == ["u1", "u1"]


async def test_preferences_never_reach_another_user(fake_llm):
    memory = FakeMemory({"u1": TravelPreferences(guest_nationality="EG")})
    chat = service(fake_llm, memory)
    await say(chat, user_id="u2")
    # an ID in the request body is not an identity
    await chat.handle(ChatRequest(session_id="session_12345", message="hi", user_id="u1"), user_id="u3")
    assert memory.asked == ["u2", "u3"]
    assert "preferences" not in await state(chat, "u2")
    assert (await state(chat, "u3"))["user_id"] == "u3"


async def test_the_conversation_is_the_same_with_and_without_memory(fake_llm):
    plain = service(fake_llm)
    known = service(fake_llm, FakeMemory({"u1": TravelPreferences(guest_nationality="EG")}))
    for message in ("hi", "7 days in Italy, 1500 euros, 4 stars", "June 10, 2 people"):
        assert await say(plain, message) == await say(known, message)


@pytest.mark.parametrize("memory", [
    FakeMemory({"u1": RuntimeError("down")}), FakeMemory({"u1": TravelPreferences()}, wait=5)])
async def test_a_broken_or_slow_memory_does_not_stop_the_chat(fake_llm, monkeypatch, memory):
    monkeypatch.setattr(chat_module, "MEMORY_TIMEOUT", 0.05)
    assert (await say(service(fake_llm, memory))).status == "collecting"
