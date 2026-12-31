"""What is remembered between trips, from the chat to the database and back."""

import asyncio
import sqlite3
from contextlib import asynccontextmanager
from datetime import date

import pytest
from fastapi.testclient import TestClient

from agents.graph import build_graph
from agents.memory import (
    ASK_TO_FORGET,
    FORGOTTEN,
    IS_OFF,
    NOTHING_YET,
    NOTICE,
    UNAVAILABLE,
    is_grounded,
    memory_command,
    welcome,
    worth_remembering,
)
from agents.merge import merge
from core.config import Settings
from main import create_app
from schemas.chat import ChatRequest
from schemas.trip import Extraction, TripSpec
from services.chat_service import ChatService
from services.memory import MAX_TRIPS, TravellerMemory, TravelPreferences, trip_preferences
from services.sqlite_memory import open_memory_store
from tests.conftest import TODAY
from tests.fakes import CHAT, FakeLLM, sign_up, trip

MAYA, SOMEONE_ELSE = "user-maya", "user-other"

ANSWERS = {
    **CHAT,
    "I'm Egyptian, I love history and want reviews above 8": {
        "message_type": "trip_info",
        "updates": {"guest_nationality": "Egyptian", "min_review_score": 8},
        "interests_add": ["history"],
    },
    "5 days in Spain, 1000 euros, from March 1, 2 people": trip(
        country="Spain", num_days=5, budget_amount=1000, budget_currency="EUR",
        start_date="2027-03-01", party_size=2),
    "5 days in Spain, 1000 euros, from March 1": trip(
        country="Spain", num_days=5, budget_amount=1000, budget_currency="EUR", start_date="2027-03-01"),
    "3 stars this time": trip(hotel_stars=3),
    "make it 6 days": trip(num_days=6),
    "any hotel is fine": {"message_type": "off_topic"},
    "btw im vegeterian": {"message_type": "off_topic"},
    "we want a relaxed trip and i love sushi": {"message_type": "trip_info"},
    **{question: {"message_type": "off_topic", "memory": "ask"} for question in (
        "what do you remember?", "where did i go last time", "what do you remember about me?")},
    "wipe what u have on me": {"message_type": "off_topic", "memory": "forget"},
    "i hate noisy places": {"message_type": "off_topic", "about_me": ["hate noisy places", "loves jazz"]},
}
SAYS = {"where did i go last time": "You went to Italy for 7 days."}
FIRST_TRIP = (
    "7 days in Italy, 1500 euros, 4 stars",
    "I'm Egyptian, I love history and want reviews above 8",
    "June 10, 2 people",
    "yes",
)
SECOND_TRIP = "5 days in Spain, 1000 euros, from March 1, 2 people"
ASSUMED = "(assumed from your last trip)"


@pytest.fixture
def url(tmp_path):
    return f"sqlite:///{tmp_path}/chats.db"


@asynccontextmanager
async def chatting(url):
    async with open_memory_store(url) as store:
        # an answer that the facts don't back up, unless a test needs a good one
        llm = FakeLLM(dict(ANSWERS), side_answers={
            **{q: "You love Greece." for q in ANSWERS}, **SAYS})
        chat = ChatService(build_graph(llm, today=lambda: TODAY), memory=store)

        async def say(*messages, session="session_first", user=MAYA):
            for message in messages:
                answer = await chat.handle(ChatRequest(session_id=session, message=message), user_id=user)
            return answer

        async def saved(user=MAYA):
            return trip_preferences(await store.retrieve(user))

        say.saved, say.store, say.chat, say.llm = saved, store, chat, llm
        yield say


@pytest.mark.parametrize(
    ("message", "command"),
    [
        ("forget my data", "forget"),
        ("pls delete all my info", "forget"),
        ("forget everything you know about me", "forget"),
        ("dont save my data", "forget"),
        ("remember my preferences", "remember"),
        ("ok you can remember me again", "remember"),
        # the model understands these
        ("do you remember what i like?", None),
        ("where did i go last time", None),
        # normal chat
        ("I'll always remember my trip to Italy", None),
        ("forget the beach, we want museums", None),
        ("yes", None),
    ],
)
def test_only_orders_are_read_by_python(message, command):
    assert memory_command(message) == command


async def test_the_next_trip_starts_with_what_was_learned_without_being_asked(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        answer = await say(SECOND_TRIP, session="session_second")
    spec = answer.trip_spec
    assert (spec.hotel_stars, spec.min_review_score, spec.interests, spec.guest_nationality) == (
        4, 8, ["history"], "EG")
    assert answer.reply.startswith("Welcome back! Last time we planned Italy. Here is what I have:")
    assert f"4-star hotels {ASSUMED}" in answer.reply
    assert f"Egyptian nationality {ASSUMED}" in answer.reply
    # this trip's own details, not the last one's
    assert (spec.country, spec.budget_amount, spec.num_days) == ("Spain", 1000, 5)


async def test_the_traveller_hears_about_it_once(url):
    async with chatting(url) as say:
        assert (await say(*FIRST_TRIP)).reply.endswith(NOTICE)
        assert NOTICE not in (await say("yes")).reply
        assert NOTICE not in (await say(SECOND_TRIP, "yes", session="session_second")).reply
    # the notice must name a command that works
    assert memory_command(NOTICE.split('"')[1]) == "forget"


async def test_the_welcome_comes_once_per_chat(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        assert (await say("hi", session="session_second")).reply.startswith(
            "Hello! Welcome back! Last time we planned Italy.")
        assert "Welcome back" not in (await say(SECOND_TRIP, session="session_second")).reply


async def test_the_model_never_sees_the_assumed_values_as_news(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        await say(SECOND_TRIP, session="session_second")
        assert "nothing yet" in say.llm.calls[-1][0]["content"]


async def test_it_survives_a_restart(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
    async with chatting(url) as say:
        assert (await say(SECOND_TRIP, session="session_second")).trip_spec.hotel_stars == 4


async def test_an_unconfirmed_trip_is_not_remembered(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP[:-1])
        assert await say.store.retrieve(MAYA) is None


# ---- travel history


async def test_travel_history(url):
    async with chatting(url) as say:
        assert (await say("where did i go last time", session="session_zero")).reply.startswith(NOTHING_YET)
        await say(*FIRST_TRIP)
        await say(SECOND_TRIP, "yes", session="session_second")
        reply = (await say("where did i go last time", session="session_third")).reply
        assert reply.startswith("You went to Italy for 7 days.") and "Welcome back" not in reply
        facts = say.llm.side_calls[-1][1]["content"]
        assert "you were in: Spain (1 March 2027, 5 days)\n- trips before that: Italy (10 June 2027, 7 days)" in facts


async def test_an_answer_with_made_up_facts_is_replaced(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        reply = (await say("what do you remember?", session="session_second")).reply
        assert "Greece" not in reply
        assert reply.startswith("I remember this about you: ") and "4-star hotels" in reply


@pytest.mark.parametrize(("answer", "good"), [
    ("You love sushi and quiet places.", True),
    ("You're Egyptian, and last time you went to Rome.", True),
    ("You love pizza.", False),
    ("You went to Paris.", False),
    ("You stayed for 9 days.", False),
])
def test_an_answer_must_come_from_the_facts(answer, good):
    facts = "Egyptian nationality | food: sushi | you told me: quiet places | trips: Rome, Italy (7 days)"
    assert is_grounded(answer, facts, "what do i like?") == good


async def test_anything_about_the_traveller_is_kept(url):
    async with chatting(url) as say:
        reply = (await say("i hate noisy places")).reply
        # "loves jazz" was not in the message
        assert reply.startswith("Noted, and I'll remember it: hate noisy places. ") and "jazz" not in reply
        assert (await say.store.retrieve(MAYA)).notes == ["hate noisy places"]
        assert "Noted" not in (await say("i hate noisy places")).reply


@pytest.mark.parametrize(("message", "notes", "kept"), [
    ("im scared of flying", ["scared of flying"], ["scared of flying"]),
    ("my wife loves jazz", ["loves jazz"], []),
    ("am i picky lol", ["am i picky lol"], []),
    ("i love taiwan", ["love taiwan"], []),
    ("i love sushi", ["love sushi"], []),
    ("yes", ["always takes a dog"], []),
])
def test_what_is_worth_remembering(message, notes, kept):
    assert worth_remembering(notes, message, TripSpec(country="Taiwan")) == kept


async def test_deleting_in_other_words_asks_first(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        assert (await say("wipe what u have on me")).reply.startswith(ASK_TO_FORGET)
        assert (await say.saved())["hotel_stars"] == 4
    assert memory_command(ASK_TO_FORGET.split('"')[1]) == "forget"


def test_a_place_typed_in_lowercase_reads_well():
    known = TravelPreferences(trips=[{"country": "Italy", "region": "rome"}])
    assert welcome(known.model_dump(mode="json")) == "Welcome back! Last time we planned Rome, Italy."


async def test_changing_a_confirmed_trip_does_not_make_it_two_trips(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP, "yes", "make it 6 days", "yes")
        trips = (await say.store.retrieve(MAYA)).trips
        assert [(t.country, t.start_date, t.num_days) for t in trips] == [("Italy", date(2027, 6, 10), 6)]


async def test_history_never_holds_the_budget_or_the_group(url, tmp_path):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
    with sqlite3.connect(tmp_path / "chats.db") as db:
        row = db.execute("SELECT preferences FROM memories").fetchone()[0]
    assert "1500" not in row and "party" not in row and "session_first" not in row


async def test_old_trips_make_room_for_new_ones(url):
    async with open_memory_store(url) as store:
        memory = TravellerMemory(store)
        for day in range(1, MAX_TRIPS + 6):
            await memory.learn(MAYA, TripSpec(country="Italy", start_date=date(2027, 1, day)), (), f"chat{day}")
        trips = (await store.retrieve(MAYA)).trips
        assert len(trips) == MAX_TRIPS and trips[-1].start_date == date(2027, 1, MAX_TRIPS + 5)


# ---- food and pace


async def test_food_is_noted_and_used_next_time(url):
    async with chatting(url) as say:
        reply = (await say("btw im vegeterian")).reply
        assert reply.startswith("Noted, and I'll remember it: vegetarian food.")
        assert "only help with planning" not in reply
        await say("we want a relaxed trip and i love sushi")
        saved = await say.store.retrieve(MAYA)
        assert (saved.diets, saved.cuisines, saved.pace) == (["vegetarian"], ["sushi"], "relaxed")
        shown = (await say("what do you remember about me?", session="session_second")).reply
        assert "food: vegetarian, sushi | relaxed days" in shown


async def test_food_after_confirming_keeps_the_trip_confirmed(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        answer = await say("btw im vegeterian")
        assert answer.status == "confirmed" and answer.reply.startswith("Noted, and I'll remember it")


# ---- control


async def test_another_traveller_sees_nothing(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        answer = await say(SECOND_TRIP, user=SOMEONE_ELSE)
        assert answer.trip_spec.hotel_stars is None and answer.trip_spec.from_memory == []
        assert "Welcome back" not in answer.reply
        for question in ("what do you remember?", "where did i go last time"):
            reply = (await say(question, user=SOMEONE_ELSE)).reply
            assert "4-star" not in reply and "Italy" not in reply
        await say("forget my data", user=SOMEONE_ELSE)
        assert (await say.saved())["hotel_stars"] == 4


async def test_what_they_say_now_wins_and_replaces_the_old_value(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        answer = await say(SECOND_TRIP, "3 stars this time", session="session_second")
        assert answer.trip_spec.hotel_stars == 3
        assert "hotel_stars" not in answer.trip_spec.from_memory
        assert (await say.saved())["hotel_stars"] == 4
        await say("yes", session="session_second")
        assert (await say.saved())["hotel_stars"] == 3


async def test_any_hotel_drops_a_remembered_value(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        answer = await say(SECOND_TRIP, "any hotel is fine", session="session_second")
        assert answer.trip_spec.hotel_stars is None and answer.trip_spec.min_review_score is None
        assert "hotel stars 4 -> any" in answer.reply and "-star hotels" not in answer.reply
        await say("yes", session="session_second")
        assert await say.saved() == {"guest_nationality": "EG", "interests": ["history"]}


async def test_forgetting_deletes_everything_and_keeps_it_off(url, tmp_path):
    async with chatting(url) as say:
        await say(*FIRST_TRIP, "btw im vegeterian")
        await say(SECOND_TRIP, session="session_second")
        answer = await say("forget my data", session="session_second")
        # the website shows its confirm button under a reply that ends with the summary
        assert answer.reply.startswith(FORGOTTEN) and answer.reply.endswith("Is this right?")
        assert "4-star" not in answer.reply and ASSUMED not in answer.reply
        assert answer.trip_spec.hotel_stars is None and answer.trip_spec.interests == []
        assert answer.trip_spec.country == "Spain"

        answer = await say("yes", session="session_second")
        assert answer.status == "confirmed" and NOTICE not in answer.reply
        assert "remember" not in (await say("btw im vegeterian", session="session_second")).reply
        assert await say.store.retrieve(MAYA) == TravelPreferences(enabled=False)
        assert IS_OFF in (await say("what do you remember?")).reply

        # and on again
        await say("remember my preferences", session="session_second")
        assert (await say.store.retrieve(MAYA)).trips[0].country == "Spain"

    raw = b"".join(p.read_bytes() for p in tmp_path.glob("chats.db*"))
    assert b"vegetarian" not in raw


async def test_forgetting_keeps_a_trip_that_was_confirmed(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        await say(SECOND_TRIP, "yes", session="session_second")
        answer = await say("forget my data", session="session_second")
        assert answer.status == "confirmed" and answer.trip_spec.hotel_stars == 4


async def test_a_question_about_memory_keeps_our_own_question_open(url):
    async with chatting(url) as say:
        await say("5 days in Spain, 1000 euros, from March 1")
        await say("what do you remember?")
        assert (await say("two")).trip_spec.party_size == 2


async def test_a_chat_can_open_with_a_question_about_memory(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        answer = await say("what do you remember?", session="session_second")
        assert "4-star hotels" in answer.reply
        answer = await say(SECOND_TRIP, session="session_second")
        assert answer.trip_spec.hotel_stars == 4


async def test_a_broken_store_never_breaks_the_chat(url):
    async with chatting(url) as say:
        await say.store._conn.execute("DROP TABLE memories")
        assert (await say(*FIRST_TRIP)).status == "confirmed"
        assert "remember" not in (await say("btw im vegeterian")).reply
        assert (await say("what do you remember?", session="session_third")).reply.startswith(UNAVAILABLE)


async def test_a_saved_value_that_is_no_longer_valid_is_skipped(url):
    async with chatting(url) as say:
        await say(*FIRST_TRIP)
        await say.store._conn.execute(
            "UPDATE memories SET preferences = replace(preferences, '\"hotel_stars\":4', '\"hotel_stars\":9')")
        assert await say.saved() == {"guest_nationality": "EG", "min_review_score": 8, "interests": ["history"]}


async def test_changes_at_the_same_time_are_all_kept(url):
    async with open_memory_store(url) as store:
        memory = TravellerMemory(store)
        await asyncio.gather(
            memory.change(MAYA, {"hotel_stars": 4}),
            memory.change(MAYA, {"min_review_score": 8}),
            memory.learn(MAYA, TripSpec(country="Italy", interests=["food"])),
        )
        saved = await store.retrieve(MAYA)
        assert set(trip_preferences(saved)) == {"hotel_stars", "min_review_score", "interests"}
        assert len(saved.trips) == 1


def test_a_currency_is_never_assumed():
    assert trip_preferences(TravelPreferences(budget_currency="EUR", hotel_stars=4)) == {"hotel_stars": 4}


@pytest.mark.parametrize(
    ("message", "left"),
    [
        ("any hotel is fine", (None, None)),
        ("stars don’t matter", (None, 8)),
        ("I don't care about reviews", (4, None)),
        ("is any hotel fine?", (4, 8)),
        ("a hotel near the beach", (4, 8)),
    ],
)
def test_dropping_a_preference(message, left):
    spec = TripSpec(hotel_stars=4, min_review_score=8, from_memory=["hotel_stars"])
    new = merge(spec, Extraction(message_type="trip_info"), message, TODAY).spec
    assert (new.hotel_stars, new.min_review_score) == left
    assert ("hotel_stars" in new.from_memory) == (left[0] is not None)


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("im egyptian, 1 room, hotel max 900 euro", "EG"),
        ("i told u im egyptian", "EG"),
        ("btw im egyptian n i love sushi", "EG"),
        ("we r both tired but we r egyptian", "EG"),
        ("Im from egypt", "EG"),
        ("im going to an egyptian museum", None),
        ("if im egyptian do i need a visa", None),
    ],
)
def test_a_nationality_without_apostrophes(message, code):
    read = Extraction(message_type="trip_info", updates={"guest_nationality": "Egyptian"})
    new = merge(TripSpec(country="Italy"), read, message, TODAY, asked=["guest_nationality"]).spec
    assert new.guest_nationality == code


async def test_chat_without_memory_says_so(chat_service):
    answer = await chat_service.handle(
        ChatRequest(session_id="session_12345", message="forget my data"), user_id=MAYA)
    assert (answer.reply, answer.status) == (UNAVAILABLE, "collecting")


# ---- through the API


@pytest.fixture
def app(url, monkeypatch):
    def fake_service(settings, store, memory):
        graph = build_graph(FakeLLM(dict(ANSWERS)), store.saver, today=lambda: TODAY)
        return ChatService(graph, store, memory=memory)

    monkeypatch.setattr("main.build_chat_service", fake_service)
    return create_app(settings=Settings(DATABASE_URL=url))


def post(client, message, session="session_12345", **extra):
    r = client.post("/chat", json={"session_id": session, "message": message, **extra})
    assert r.status_code == 200, r.text
    return r.json()


NOTHING = {"guest_nationality": None, "hotel_stars": None, "min_review_score": None, "interests": [],
           "diets": [], "cuisines": [], "pace": None, "notes": []}


def test_memory_through_the_api(app):
    with TestClient(app) as client:
        assert client.get("/memory").status_code == 401
        sign_up(client)
        assert client.get("/memory").json() == {"enabled": True, "preferences": NOTHING, "trips": []}

        for message in (*FIRST_TRIP, "btw im vegeterian", "i hate noisy places"):
            post(client, message)
        body = client.get("/memory").json()
        assert body["trips"] == [
            {"country": "Italy", "region": None, "start_date": "2027-06-10", "num_days": 7}]
        assert body["preferences"]["diets"] == ["vegetarian"] and body["preferences"]["hotel_stars"] == 4

        # only what is sent changes, and null removes
        body = client.patch("/memory", json={
            "preferences": {"guest_nationality": None, "cuisines": ["Pasta"], "pace": "relaxed"}}).json()
        assert body["preferences"] == {
            "guest_nationality": None, "hotel_stars": 4, "min_review_score": 8, "interests": ["history"],
            "diets": ["vegetarian"], "cuisines": ["italian"], "pace": "relaxed", "notes": ["hate noisy places"]}
        assert len(body["trips"]) == 1

        assert client.delete("/memory").status_code == 204
        assert client.get("/memory").json() == {"enabled": False, "preferences": NOTHING, "trips": []}
        assert client.patch("/memory", json={"preferences": {"hotel_stars": 4}}).status_code == 409
        assert client.patch("/memory", json={"enabled": True}).json()["enabled"] is True


@pytest.mark.parametrize(
    "bad", [{"hotel_stars": 6}, {"budget_amount": 5}, {"interests": ["golf"]}, {"diets": ["keto"]},
            {"cuisines": ["<b>"]}, {"trips": []}])
def test_the_api_refuses_what_is_not_a_preference(app, bad):
    with TestClient(app) as client:
        sign_up(client)
        assert client.patch("/memory", json={"preferences": bad}).status_code == 422
        assert client.get("/memory").json()["preferences"] == NOTHING


def test_memory_follows_the_account_and_nobody_else(app):
    with TestClient(app) as client:
        maya = sign_up(client)
        for message in FIRST_TRIP:
            post(client, message)

        client.cookies.clear()
        sign_up(client, email="other@example.com")
        # an ID in the request body is not an identity
        other = post(client, SECOND_TRIP, session="session_67890", user_id=maya["user_id"])
        assert other["trip_spec"]["hotel_stars"] is None
        assert client.get("/memory").json()["trips"] == []

        # another browser of the same account
        client.cookies.clear()
        client.post("/auth/login", json={"email": "maya@example.com", "password": "blue-ferry-42"})
        assert post(client, SECOND_TRIP, session="session_24680")["trip_spec"]["hotel_stars"] == 4


def test_without_a_database_the_api_says_so(client):
    assert client.get("/memory").status_code == 503
