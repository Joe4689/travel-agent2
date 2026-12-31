from datetime import date

import pytest

from agents.graph import build_graph, run_turn
from agents.grounding import tidy_extraction
from agents.merge import merge
from schemas.trip import Extraction, TripSpec
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 21)
MESSAGE = "7 days in Italy from June 10 for 2 people, 1500 euros, 4-star hotels, I love history"
FACTS = {"country": "Italy", "num_days": 7, "start_date": "2027-06-10", "party_size": 2,
         "hotel_stars": 4, "budget_currency": "EUR"}


def form(message, updates, spec=None):
    found = Extraction(message_type="trip_info", updates=updates)
    return merge(spec or TripSpec(), tidy_extraction(found, message), message, TODAY)


# from a real chat: the bot asked "What is your budget for the trip?" after this message
@pytest.mark.parametrize("wrong", [{"accommodation_budget_amount": 1500}, {}])
async def test_a_trip_budget_next_to_hotels_is_not_lost(wrong):
    llm = FakeLLM({MESSAGE: {"message_type": "trip_info", "updates": {**FACTS, **wrong},
                             "interests_add": ["history"]}})
    s = await run_turn(build_graph(llm, today=lambda: TODAY), "s", MESSAGE)
    assert s["spec"]["budget_amount"] == 1500
    assert s["spec"]["accommodation_budget_amount"] is None
    assert s["reply"].startswith("Here is what I have: Italy")


@pytest.mark.parametrize(
    ("message", "amount"),
    [
        ("My hotel budget is 2500 AED", 2500),
        ("1200 euros for the hotel", 1200),
        ("for accommodation, 800 USD", 800),
        ("a 4-star hotel in Vienna, up to 1200 euros for the hotel", 1200),
        ("Accommodation: 900 EUR", 900),
    ],
)
@pytest.mark.parametrize("reported", [True, False])
def test_a_real_hotel_budget_stays_one(message, amount, reported):
    spec = form(message, {"accommodation_budget_amount": amount} if reported else {}).spec
    assert (spec.accommodation_budget_amount, spec.budget_amount) == (amount, None)


def test_the_model_is_trusted_once_the_trip_budget_is_known():
    spec = form("500 euros, 4-star hotels", {"accommodation_budget_amount": 500},
                TripSpec(budget_amount=1500, budget_currency="EUR")).spec
    assert (spec.budget_amount, spec.accommodation_budget_amount) == (1500, 500)


def test_a_missing_amount_does_not_replace_a_known_budget():
    spec = form("the museum costs 20 euros", {}, TripSpec(budget_amount=1500, budget_currency="EUR")).spec
    assert spec.budget_amount == 1500


@pytest.mark.parametrize(
    ("message", "want"),
    [
        ("Spain, 1,500 euros", 1500),
        ("Spain, EUR 2k", 2000),
        ("Spain, €900", 900),
        ("Spain, 1500 dollars", None),           # which dollars?
        ("Spain, is 1500 euros enough?", None),
        ("Spain, 90 euros per night", None),
        ("Spain, 5 days, 4-star hotels", None),
        ("Spain, 900 euros for me, 700 euros for my friend", None),
    ],
)
def test_reading_the_amount_when_the_model_left_it_out(message, want):
    assert form(message, {"country": "Spain"}).spec.budget_amount == want


def test_two_amounts_become_a_question():
    result = form("1500 or 2000 euros, I'm not sure yet", {})
    assert result.spec.budget_amount is None
    assert result.conflicts == ["For budget amount you said 1500 and 2000."]


def test_per_person_is_kept():
    spec = form("Spain, 700 euros per person, 4 people", {"country": "Spain", "party_size": 4}).spec
    assert (spec.budget_amount, spec.budget_scope) == (700, "per_person")
