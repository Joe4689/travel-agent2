"""How the chat collects what is missing: everything in one question, nothing twice, nothing lost.

The model's answers are scripted, often with the mistakes that the real model made.
"""

from datetime import date

import pytest

from agents.dates import months_named
from agents.graph import build_graph, run_turn
from agents.grounding import (
    Message,
    answered_nationality,
    correct_message_type,
    simple_rooms,
    stated_days,
    stated_people,
    tidy_extraction,
)
from agents.form_note import form_note
from agents.merge import merge
from agents.reply import FALLBACK
from agents.side_answer import HOTELS_LATER, NO_PRICES, answer_side_question, safe
from core.exceptions import LLMClientError
from schemas.trip import Extraction, TripSpec
from services.chat_service import ONE_DAY_REPLY
from tests.conftest import TODAY
from tests.fakes import FakeLLM, trip
from tests.test_hotel_offers import details, liteapi, offer, rate  # noqa: F401 - liteapi is a fixture

OFF_TOPIC = {"message_type": "off_topic"}
ROME = "Rome, Italy, 10 June 2027, 5 days, 2 people, 2000 EUR total"
ROME_TRIP = trip(region="Rome", country="Italy", start_date="2027-06-10", num_days=5,
                 party_size=2, budget_amount=2000, budget_currency="EUR")
READY = ROME + ", 800 EUR for the hotel, one room, I am Egyptian"
READY_TRIP = trip(**ROME_TRIP["updates"], accommodation_budget_amount=800, guest_nationality="Egyptian",
                  rooms=[{"count": 1, "adults": 2}])
YES = {"message_type": "yes"}


@pytest.fixture
def talk():
    """Play a conversation of (message, model answer) pairs and return every state."""
    async def play(*turns):
        llm = FakeLLM({})
        graph = build_graph(llm, today=lambda: TODAY)
        states = []
        for message, answer in turns:
            llm.answers[message] = answer
            states.append(await run_turn(graph, "session_talk", message))
        return states
    return play


@pytest.fixture
def say(client, fake_llm):
    def send(message, answer=None):
        fake_llm.answers[message] = answer or fake_llm.answers.get(message, YES)
        response = client.post("/chat", json={"session_id": "session_talk", "message": message})
        assert response.status_code == 200
        return response.json()
    return send


@pytest.fixture
def one_hotel(liteapi):  # noqa: F811
    return liteapi(
        {"data": [{"hotelId": "h1", "roomTypes": [offer(rate(1, 300, currency="EUR"), currency="EUR")]}]}, {"h1": details("Hotel One")}
    )


def spec_of(state, *names):
    return tuple(state["spec"][name] for name in names)


# --- Several missing details, partial answers, nothing asked twice ---------------------


async def test_the_paris_example(talk):
    paris, dates, budget = await talk(
        ("I want to travel to Paris.", trip(region="Paris", country="France")),
        # the real model forgot the two people here
        ("From March 10 to March 15, for two people.",
         trip(start_date="2027-03-10", end_date="2027-03-15")),
        ("2000 euros", trip(budget_amount=2000, budget_currency="EUR")),
    )
    assert paris["reply"] == (
        "Sure! To plan your trip, could you tell me your travel dates, "
        "your approximate budget (with the currency) and the number of travellers?"
    )
    assert dates["reply"] == "What is your approximate budget for the trip, and in which currency?"
    assert spec_of(dates, "region", "num_days", "party_size") == ("Paris", 6, 2)
    assert "Here is what I have: France (Paris)" in budget["reply"]


async def test_each_answer_shortens_the_question(talk):
    states = await talk(
        ("I'd like to go to Lisbon", trip(region="Lisbon", country="Portugal")),
        ("starting 5 May 2027", trip(start_date="2027-05-05")),
        ("for a week", trip(num_days=7)),
        ("3 of us", trip(party_size=3)),
    )
    replies = [s["reply"] for s in states]
    assert "your travel dates" in replies[0]
    assert "how many days" in replies[1] and "date" not in replies[1]
    assert "how many days" not in replies[2] and "number of travellers" in replies[2]
    assert "travellers" not in replies[3] and "budget" in replies[3]
    assert not any("where you'd like to go" in r for r in replies)


async def test_an_unanswered_question_does_not_forget_what_is_known(talk):
    states = await talk(
        (ROME.replace(", 2000 EUR total", ""), trip(**{
            k: v for k, v in ROME_TRIP["updates"].items() if not k.startswith("budget")})),
        ("I don't know", OFF_TOPIC),
        ("write me a poem", OFF_TOPIC),
    )
    assert states[1]["reply"].startswith("No problem, a rough idea is fine")
    assert states[2]["reply"].startswith("I can only help with planning your trip. What is your approximate budget")
    assert states[2]["spec"] == states[0]["spec"]


# --- Changes and contradictions --------------------------------------------------------


async def test_updates_replace_only_what_changed(talk):
    states = await talk(
        (ROME, ROME_TRIP),
        ("sorry, 6 days and 3 people", trip(num_days=6, party_size=3)),
        ("start on 20 July 2027", trip(start_date="2027-07-20")),
        ("let's go to Barcelona, Spain instead", trip(region="Barcelona", country="Spain")),
    )
    assert "Updated: trip length 5 -> 6, number of travellers 2 -> 3." in states[1]["reply"]
    assert spec_of(states[-1], "region", "country", "start_date", "num_days", "party_size", "budget_amount") == (
        "Barcelona", "Spain", "2027-07-20", 6, 3, 2000)


async def test_model_options_that_are_not_in_the_message_do_not_hide_the_choice(talk):
    answer = trip(region="Rome", country="Italy")
    answer["conflicts"] = [{"field": "budget_amount", "options": ["1500 EUR", "2000 EUR"]}]
    state, = await talk(("Rome, budget 1500 or 2000 EUR", answer))
    assert state["reply"] == "For budget amount you said 1500 and 2000. Which one is right?"
    assert state["spec"]["budget_currency"] == "EUR"


@pytest.mark.parametrize("message", [
    "Greece for 7 to 10 days in 2027, 2 people, 2000 EUR",
    "Greece in July for 10 days, 2 people, 2000 EUR",
    "Greece in July, 10 people, 2000 EUR",
    "Greece in July for a week, 2 people, 2000 EUR",
    "a weekend in Greece, 2 people, 2000 EUR",
])
async def test_a_start_date_is_never_made_up_from_other_numbers(talk, message):
    state, = await talk((message, trip(country="Greece", start_date="2027-07-10")))
    assert state["spec"]["start_date"] is None
    assert "start" in state["reply"] or "date" in state["reply"]


@pytest.mark.parametrize("message", [
    "Greece from 10 July 2027 for 10 days", "Greece, July 10 to 15 2027", "Greece on 10/07/2027",
    "Greece on 2027-07-10, 5 nights", "10 July 2027, 10 people, Greece", "Greece next summer, the 10th of July",
])
async def test_a_stated_start_date_is_kept(talk, message):
    state, = await talk((message, trip(country="Greece", start_date="2027-07-10")))
    assert str(state["spec"]["start_date"]) == "2027-07-10"


async def test_the_day_of_coming_back_is_never_a_new_start(talk):
    rome = ROME_TRIP["updates"]
    states = await talk(
        ("Rome, Italy, 10 June 2027, 5 days, 2 people, 2000 EUR", trip(**rome)),
        ("we come back on 19 June 2027", trip(start_date="2027-06-19")),
    )
    assert str(states[-1]["spec"]["start_date"]) == "2027-06-10"
    assert states[-1]["spec"]["num_days"] == 10


async def test_a_new_country_drops_the_old_city(talk):
    states = await talk((ROME, ROME_TRIP), ("let's do Spain instead", trip(country="Spain")))
    assert spec_of(states[-1], "country", "region") == ("Spain", None)


@pytest.mark.parametrize(
    ("message", "answer", "question"),
    [
        # the model reported the dates and kept quiet about the 5 days
        ("Rome for 5 days, from 10 June 2027 to 20 June 2027",
         trip(region="Rome", country="Italy", start_date="2027-06-10", end_date="2027-06-20"),
         "The dates you gave cover 11 days, but you said 5. Which one is right?"),
        ("The trip is 5 days. The trip is 7 days.", trip(num_days=7),
         "For trip length you said 5 and 7. Which one is right?"),
    ],
)
async def test_contradictions_are_asked_about(talk, message, answer, question):
    state, = await talk((message, answer))
    assert state["reply"] == question
    assert state["spec"]["num_days"] is None


@pytest.mark.parametrize("amount", [1500, None])  # the model picks one, or leaves both out
async def test_an_open_amount_keeps_its_currency(talk, amount):
    states = await talk(
        ("Rome, Italy, 10 June 2027, 5 days, 2 people, 1500 or 2000 EUR",
         trip(**{**ROME_TRIP["updates"], "budget_amount": amount, "budget_currency": amount and "EUR"})),
        ("2000", trip(budget_amount=2000)),
    )
    assert "you said 1500 and 2000" in states[0]["reply"]
    assert spec_of(states[1], "budget_amount", "budget_currency") == (2000, "EUR")


# --- Required and optional -------------------------------------------------------------


def test_hotel_details_are_optional_and_asked_together(say):
    summary = say(ROME, ROME_TRIP)
    assert "You can add that now or after confirming." in summary["reply"]
    assert summary["reply"].endswith("Is this right?")

    confirmed = say("yes")
    assert confirmed["status"] == "confirmed"
    assert confirmed["reply"].startswith("Trip confirmed. To search for hotels, I still need to know")
    for detail in ("accommodation budget", "split into rooms", "nationality"):
        assert detail in confirmed["reply"]


def test_hotel_details_in_parts_need_no_second_confirmation(say, one_hotel):
    say(ROME, ROME_TRIP)
    say("yes")
    body = say("800 euros", trip(budget_amount=800, budget_currency="EUR"))
    assert body["status"] == "confirmed" and "Is this right?" not in body["reply"]
    assert body["reply"].startswith("Noted: 800 EUR for accommodation. To search for hotels, I still need to know how")
    assert "accommodation budget" not in body["reply"]

    body = say("one room", trip())
    assert body["trip_spec"]["rooms"] == [{"adults": 2, "children_ages": []}]
    assert "Before I search for hotels: What is your nationality?" in body["reply"]

    # an answer to our question, not a new destination
    body = say("Egypt", trip(country="Egypt"))
    assert body["trip_spec"]["country"] == "Italy"
    assert body["trip_spec"]["guest_nationality"] == "EG"
    assert [h["name"] for h in body["hotels"]] == ["Hotel One"]


def test_the_form_adds_hotel_details_one_by_one_without_losing_any(say, one_hotel):
    """The exact sentences of frontend/src/tripNote.ts, which need no AI."""
    say(ROME, ROME_TRIP)
    say("yes")
    body = say("My nationality is EG.")
    assert (body["status"], body["trip_spec"]["guest_nationality"]) == ("confirmed", "EG")
    assert "nationality." not in body["reply"].split("I still need")[1]
    body = say("Room 1: 2 adults.")
    assert body["reply"].endswith("How much can you spend on accommodation for the whole stay?")
    body = say("My accommodation budget is 800 EUR for the full stay.")
    spec = body["trip_spec"]
    assert body["status"] == "confirmed" and body["hotels"]
    assert (spec["region"], spec["guest_nationality"], spec["num_days"], spec["party_size"]) == ("Rome", "EG", 5, 2)
    assert (spec["accommodation_budget_amount"], len(spec["rooms"])) == (800, 1)


def test_all_hotel_details_in_one_answer(say, one_hotel):
    say(ROME, ROME_TRIP)
    say("yes")
    body = say("800 EUR for the hotel, one room, Egyptian",
               trip(accommodation_budget_amount=800, budget_currency="EUR"))
    assert len(body["hotels"]) == 1


def test_children_are_never_counted_as_adults(say):
    message = ROME.replace("2 people", "2 adults and 2 kids")
    say(message, trip(**{**ROME_TRIP["updates"], "party_size": 4}))
    say("yes")
    body = say("one room", trip())
    assert body["trip_spec"]["rooms"] is None
    assert "split into rooms" in body["reply"]


def test_one_day_trip_is_not_asked_for_hotel_details(say):
    body = say(ROME.replace("5 days", "1 day"), trip(**{**ROME_TRIP["updates"], "num_days": 1}))
    assert "hotels" not in body["reply"]
    assert say("yes")["reply"] == ONE_DAY_REPLY


# --- After confirming ------------------------------------------------------------------


def test_unrelated_messages_keep_the_confirmed_trip_and_its_hotels(say, one_hotel):
    say(READY, READY_TRIP)
    first = say("yes")
    assert len(first["hotels"]) == 1
    searches = len(one_hotel.calls)

    body = say("what is 17 times 23?", OFF_TOPIC)
    assert (body["status"], body["hotels"]) == ("confirmed", first["hotels"])
    assert body["reply"] == "I can only help with planning your trip."
    assert len(one_hotel.calls) == searches


def test_unrelated_messages_repeat_what_the_hotel_search_needs(say):
    say(ROME, ROME_TRIP)
    say("yes")
    body = say("write me a poem", OFF_TOPIC)
    assert body["status"] == "confirmed"
    assert body["reply"].startswith("I can only help with planning your trip. To search for hotels, I still need")
    # and a bare amount still answers that
    assert say("800", trip(budget_amount=800))["trip_spec"]["accommodation_budget_amount"] == 800


def test_a_message_the_ai_could_not_read_is_not_answered_with_trip_confirmed(say, one_hotel):
    say(READY, READY_TRIP)
    first = say("yes")
    body = say("make it 3 days", LLMClientError("down"))
    assert body["reply"] == FALLBACK
    assert (body["status"], body["hotels"], body["trip_spec"]) == (
        "confirmed", first["hotels"], first["trip_spec"])


def test_a_question_after_confirming_gets_an_answer(say, one_hotel):
    say(READY, READY_TRIP)
    say("yes")
    body = say("is Rome nice in winter?")
    assert body["reply"].startswith("It's lovely that time of year. ")
    assert body["status"] == "confirmed" and len(body["hotels"]) == 1


def test_a_change_after_confirming_is_checked_first(say, one_hotel):
    say(READY, READY_TRIP)
    say("yes")
    body = say("make it 3 days instead", trip(num_days=3))
    assert body["status"] == "collecting"
    assert body["reply"].endswith("Is this right?")
    assert body["hotels"] == []


def test_nothing_found_suggests_what_to_change(say, liteapi):  # noqa: F811
    liteapi({"data": [{"hotelId": "h1", "roomTypes": [offer(rate(1, 9000, currency="EUR"), currency="EUR")]}]}, {"h1": details("Dear")})
    say(READY, READY_TRIP)
    body = say("yes")
    assert body["hotels"] == []
    assert body["reply"].endswith("You could try an accommodation budget above 800 EUR or other dates.")


# --- Reading plain statements the model missed ------------------------------------------


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("Rome, 10 June 2027, 5 days, 2 people", 5), ("ten days in Bali", 10), ("a 3-day trip", 3),
        ("for a week", 7), ("two weeks in Japan", 14), ("4 nights in Vienna", 5), ("5 days and 4 nights", 5),
        ("5 or 7 days", None), ("7 to 10 days", None), ("in 5 days", None), ("500 EUR a week", None),
        ("add 2 more days", None), ("is 5 days enough?", None), ("2 day trips", None),
        ("not 5 days, 7 days", 7), ("June 10, 2 people", None),
        ("June 10 - 5 days", 5), ("7 - 10 days", None), ("1 week and 2 days", 9), ("a week and a day", 8),
    ],
)
def test_stated_days(text, days):
    assert stated_days(Message(text)) == days


@pytest.mark.parametrize(
    ("text", "people"),
    [
        ("for two people", 2), ("3 of us", 3), ("2 adults and 2 kids aged 6 and 9", 4), ("a family of five", 5),
        ("for my wife and me", 2), ("travelling alone", 1), ("2 adults in one room", 2),
        ("3 rooms with 2 adults each", None), ("2 adults and our kids", None), ("2 or 3 people", None),
        ("me, my wife and our two kids", None), ("1000 EUR per person", None), ("4 days", None),
        ("ok now i want spain 5 days from march 1, 1000 euros for me and my friend", 2),
        ("me n my best friend", 2), ("my mom and i", 2), ("me & a friend", 2), ("im going with my sister", 2),
        ("me and my friend and we need 1 room", 2),
        ("me and my friends", None), ("me and my friend and my mom", None), ("me and my friend sara and ali", None),
        ("me, my wife and my dad", None), ("me and my friend's family", None), ("me and my family", None),
        ("my friend told me about rome", None), ("just me, a friend told me about it", None),
        ("me and my friend went to rome last year", None), ("me and my friend love sushi", None),
        ("900 euros for me, 700 euros for my friend", None),
    ],
)
def test_stated_people(text, people):
    assert stated_people(Message(text)) == people


@pytest.mark.parametrize(
    ("text", "people", "rooms"),
    [
        ("one room", 2, [(1, 2)]), ("1 double room", 2, [(1, 2)]), ("separate rooms", 2, [(2, 1)]),
        ("3 rooms", 3, [(3, 1)]), ("2 rooms", 4, None), ("one room", None, None), ("10 June", 1, None),
    ],
)
def test_simple_rooms(text, people, rooms):
    plan = simple_rooms(Message(text), people)
    assert (plan and [(r["count"], r["adults"]) for r in plan]) == rooms


@pytest.mark.parametrize(
    ("text", "code"),
    [("800 EUR, one room, Egyptian", "EG"), ("Egypt", "EG"), ("we're British", "GB"),
     ("one room", None), ("Egyptian and Italian", None)],
)
def test_answered_nationality(text, code):
    assert answered_nationality(Message(text)) == code


def test_nationality_words_only_count_when_we_asked():
    found = Extraction(**trip(guest_nationality="Egyptian"))
    message = "800 EUR, one room, Egyptian"
    assert merge(TripSpec(), found, message, TODAY).spec.guest_nationality is None
    assert merge(TripSpec(), found, message, TODAY, asked=["guest_nationality"]).spec.guest_nationality == "EG"


@pytest.mark.parametrize(
    ("asked", "text", "saved"),
    [
        (["num_days"], "800", {"num_days": 800}),  # refused later, but never the budget
        (["num_days", "budget_amount"], "800", {"budget_amount": 800}),
        (["num_days", "budget_amount"], "5", {"num_days": 5}),
        (["num_days", "party_size"], "2", {}),  # could be either
        (["party_size"], "two", {"party_size": 2}),
    ],
)
def test_a_bare_number_answers_what_we_asked(asked, text, saved):
    found = Extraction(**(trip(budget_amount=800) if text == "800" else trip()))
    tidied = tidy_extraction(found, text, asked=asked)
    assert tidied.updates.model_dump(exclude_none=True) == saved


@pytest.mark.parametrize(
    ("message", "model", "kind"),
    [
        ("no, that's not right", "non_english", "no"), ("that’s wrong", "off_topic", "no"),
        ("yes, that's right", "greeting", "yes"), ("I don't know", "non_english", "trip_info"),
        ("not sure yet", "off_topic", "trip_info"), ("no quiero", "non_english", "off_topic"),
    ],
)
def test_short_replies_are_understood(message, model, kind):
    assert correct_message_type(model, message) == kind


def test_a_multiplied_budget_is_put_back():
    found = Extraction(**trip(party_size=4, budget_amount=8000, budget_scope="per_person"))
    spec = merge(TripSpec(), tidy_extraction(found, "four of us, around 2k each"), "four of us, around 2k each", TODAY).spec
    assert (spec.budget_amount, spec.budget_scope) == (2000, "per_person")


def test_a_country_reported_as_the_city():
    def place(name):
        tidied = tidy_extraction(Extraction(**trip(region=name)), f"I want to visit {name}")
        return tidied.updates.region, tidied.updates.country

    assert place("Switzerland") == (None, "Switzerland")
    assert place("Singapore") == ("Singapore", None)


# --- The form's sentences ---------------------------------------------------------------


def test_only_names_are_read_as_the_city_without_the_model():
    end = ", Italy for 5 days from 10 June 2027, 2 travelers, 2000 EUR total"
    assert form_note("Rome" + end).updates.region == "Rome"
    assert form_note("Reggio di Calabria" + end).updates.region == "Reggio di Calabria"
    assert form_note("I want to go to Rome" + end) is None
    assert form_note("The destination is Washington, D.C., United States.").updates.region == "Washington, D.C."


# --- Answers to side questions -----------------------------------------------------------


async def test_prices_and_hotel_names_are_never_made_up():
    llm = FakeLLM({})
    assert await answer_side_question(llm, "How much is a hotel in Rome?") == NO_PRICES
    assert await answer_side_question(llm, "Can you recommend a good hotel in Rome?") == HOTELS_LATER
    assert llm.side_calls == []
    assert safe("Try Hotel Artemide near the station.") == HOTELS_LATER
    assert safe("OFF TOPIC") == "I can only help with planning your trip."
    assert safe("Rome is lively. Check booking websites for more.") == "Rome is lively."


async def test_the_side_answer_knows_the_trip():
    llm = FakeLLM({})
    await answer_side_question(llm, "Is it hot?", TripSpec(country="Italy", region="Rome"), "somewhere warm")
    context = llm.side_calls[0][1]
    assert context["role"] == "user"
    assert "region: Rome" in context["content"] and "somewhere warm" in context["content"]


# --- Short answers are not mistaken for money ------------------------------------------

UNCLEAR_ROOMS = {"message_type": "trip_info", "unclear": ["rooms"]}


@pytest.mark.parametrize(
    ("message", "answer", "changed"),
    [
        ("1 room", UNCLEAR_ROOMS, "rooms"), ("12 June", trip(start_date="2027-06-12"), "start_date"),
        ("May 12", trip(start_date="2027-05-12"), "start_date"), ("3 guests", trip(party_size=3), "party_size"),
    ],
)
async def test_a_short_answer_after_the_summary_is_no_hotel_budget(talk, message, answer, changed):
    before, after = await talk((ROME, ROME_TRIP), (message, answer))
    assert "your accommodation budget" in before["reply"]
    assert after["spec"]["accommodation_budget_amount"] is None
    assert after["spec"][changed] != before["spec"][changed]


@pytest.mark.parametrize("message", ["800", "800 EUR", "about 800 euros", "EUR 800", "800 euros in total", "0.8k"])
async def test_an_amount_after_the_summary_still_is(talk, message):
    states = await talk((ROME, ROME_TRIP), (message, trip(budget_amount=800)))
    assert spec_of(states[-1], "budget_amount", "accommodation_budget_amount") == (2000, 800)


async def test_the_trip_budget_can_be_changed_while_we_ask_for_the_hotel_budget(talk):
    states = await talk(
        (ROME, ROME_TRIP), ("yes", YES),
        ("change my budget to 1800 EUR", trip(budget_amount=1800, budget_currency="EUR")),
    )
    assert spec_of(states[-1], "budget_amount", "accommodation_budget_amount") == (1800, None)


@pytest.mark.parametrize(
    ("message", "currencies"),
    [
        ("we are 4 all adults, budget 3000 EUR", {"EUR"}), ("3 top museums, 1500 EUR", {"EUR"}),
        ("2 mad kids", set()), ("budget 3000 try", {"TRY"}), ("3000 try for hotels", {"TRY"}), ("3000 ALL", {"ALL"}),
    ],
)
def test_ordinary_words_after_a_number_are_no_currency(message, currencies):
    assert Message(message).mentioned_currencies() == currencies


async def test_a_dot_can_separate_thousands(talk):
    message = "Rome, Italy, budget 1.500 EUR"
    states = await talk((message, trip(region="Rome", country="Italy", budget_amount=1500, budget_currency="EUR")))
    assert spec_of(states[-1], "budget_amount") == (1500,)
    assert Message("a score of 8.5, 450.50 EUR").text == "a score of 8.5, 450.50 eur"


# --- Names and dates in other forms ----------------------------------------------------


@pytest.mark.parametrize(
    ("city", "country"),
    [("Rio de Janeiro", "Brazil"), ("New York City", "United States"), ("ho chi minh city", "Vietnam")],
)
async def test_a_long_city_name_is_an_answer(talk, city, country):
    states = await talk(
        ("5 days", trip(num_days=5, country=country)),
        (f"{country}, 10 June 2027, 2 people, 2000 EUR", trip(
            country=country, start_date="2027-06-10", party_size=2, budget_amount=2000, budget_currency="EUR")),
        (city, trip(region=city)),
    )
    assert states[-1]["spec"]["region"] == city


def test_a_whole_sentence_is_still_no_city():
    for message, asked in (("not sure about that", ["region"]), ("we want some sun", []), ("i have no idea", ["region"])):
        found = Extraction(message_type="trip_info", updates={"region": message})
        assert merge(TripSpec(), found, message, TODAY, asked=asked).spec.region is None


@pytest.mark.parametrize(
    "country",
    ["Saint Kitts and Nevis", "Saint Vincent and the Grenadines", "Côte d'Ivoire", "Timor-Leste", "Guinea-Bissau"],
)
def test_long_country_names(country):
    found = Extraction(message_type="trip_info", updates={"country": country})
    assert merge(TripSpec(), found, f"I want to visit {country}", TODAY).spec.country


def test_a_date_followed_by_a_length():
    found = Extraction(message_type="trip_info", updates={"start_date": "2027-06-10", "num_days": 5})
    for message in ("June 10 - 5 days", "Rome, 10 June - 5 days"):
        spec = merge(TripSpec(), found, message, TODAY).spec
        assert (str(spec.start_date), spec.num_days) == ("2027-06-10", 5)


def test_a_huge_group_is_refused_before_it_costs_time():
    many = Extraction(message_type="trip_info", updates={"party_size": 1_000_000})
    result = merge(TripSpec(), many, "1000000 people", TODAY)
    assert result.spec.party_size is None and "up to 50 people" in result.rejected["party_size"]
    rooms = Extraction(message_type="trip_info", updates={"rooms": [{"count": 1_000_000, "adults": 1}]})
    assert merge(TripSpec(party_size=2), rooms, "1000000 rooms, 1 adult each", TODAY).spec.rooms is None


def test_logs_name_the_dropped_fields_but_not_their_values(caplog):
    with caplog.at_level("INFO"):
        merge(TripSpec(), Extraction(message_type="trip_info", updates={"guest_nationality": "Egyptian"}), "hello", TODAY)
    assert "guest_nationality" in caplog.text and "Egyptian" not in caplog.text


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("greece 5 days from may 3, 2000 euro", date(2027, 5, 3)),
        ("greece from may 3, $2000", date(2027, 5, 3)),
        ("greece from may 3, 2000 for all of us", date(2027, 5, 3)),
        ("greece from may 3, budget 2025", date(2027, 5, 3)),
        ("greece from may 3 2026", None),
        ("greece from may 3, 2026, 2000 euro", None),
    ],
)
def test_a_budget_is_not_the_year(text, start):
    read = Extraction(message_type="trip_info", updates={"country": "Greece", "start_date": "2026-05-03"})
    assert merge(TripSpec(), read, text, date(2026, 12, 31)).spec.start_date == start


@pytest.mark.parametrize("guess", ["2000-05-03", "2024-05-03", "2026-05-03", "2027-05-03"])
def test_a_date_without_a_year_is_its_next_time(guess):
    read = Extraction(message_type="trip_info", updates={"start_date": guess})
    message = "greece 5 days from may 3, 2000 euro"
    assert merge(TripSpec(), read, message, date(2026, 12, 31)).spec.start_date == date(2027, 5, 3)


def test_a_month_next_to_a_budget():
    assert months_named(Message("greece in june, 2000 euro"), date(2026, 12, 31)) == {date(2027, 6, 1)}
