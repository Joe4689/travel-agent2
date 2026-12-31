"""Messages from real chats on the website, with the mistakes that the model made in them."""

import json
from datetime import date

import pytest

from agents.grounding import Message, stated_people, tidy_extraction
from agents.merge import merge
from agents.side_answer import answer_side_question, own_question
from schemas.trip import Extraction, TripSpec

NOW = date(2026, 12, 31)
LONG = (
    "hey we wanna stay in taipei and im egyptian btw and we r 3 adults in 2 rooms with 2 adults in one and "
    "1 adult in the other and hotel max 250000 egp and can we make it march 1 instead and i love sushi and i hate rushing"
)


def taiwan(**more):
    return TripSpec(**{
        "country": "Taiwan", "start_date": "2027-01-01", "num_days": 7, "budget_amount": 600000,
        "budget_currency": "EGP", "party_size": 3, **more})


def send(message, spec=None, **updates):
    read = tidy_extraction(Extraction(message_type="trip_info", updates=updates), message)
    return merge(spec or TripSpec(), read, message, NOW).spec


@pytest.mark.parametrize("wrong", [
    {"end_date": "2027-03-01"}, {"num_days": 1}, {},
])
@pytest.mark.parametrize("budget", ["budget_amount", "accommodation_budget_amount"])
@pytest.mark.parametrize("rooms", [
    [{"count": 3, "adults": 2}], [{"count": 2, "adults": 2}, {"count": 1, "adults": 1}], None,
])
def test_everything_in_one_sentence(wrong, budget, rooms):
    spec = send(
        LONG, taiwan(), region="Taipei", guest_nationality="Egyptian", start_date="2027-03-01", party_size=3,
        budget_currency="EGP", **{budget: 250000}, **wrong, **({"rooms": rooms} if rooms else {}))
    assert (spec.start_date, spec.num_days) == (date(2027, 3, 1), 7)
    assert [room.adults for room in spec.rooms] == [2, 1]
    assert (spec.budget_amount, spec.accommodation_budget_amount) == (600000, 250000)
    assert (spec.region, spec.guest_nationality, spec.party_size) == ("Taipei", "EG", 3)


def test_me_and_my_mom_is_two_even_when_the_model_counts_three():
    message = "i want to go to taiwan me and my mom and the budget is 600000 egp we will stay for a week"
    spec = send(message, country="Taiwan", num_days=7, budget_amount=600000, budget_currency="EGP", party_size=3)
    assert (spec.party_size, spec.num_days) == (2, 7)


@pytest.mark.parametrize(("message", "people"), [
    ("me and my mom and my dad", None), ("me and my mom and dad", None), ("me and my friend for a week", 2),
    ("i want to go to rome with my mom for one week", 2), ("a trip to new york with my friends", None),
    ("rome with my mom for a week from march 1", 2), ("staying with my friend for a week", None),
])
def test_who_comes(message, people):
    assert stated_people(Message(message)) == people


def test_a_length_that_was_said_is_kept():
    assert send("make it 6", taiwan(), num_days=6).num_days == 6
    assert send("march 1 for 1 day", taiwan(), start_date="2027-03-01", num_days=1).num_days == 1
    assert send("a day trip on march 1", taiwan(), start_date="2027-03-01", end_date="2027-03-01").num_days == 1
    assert send("june 1 to june 5", taiwan(), start_date="2027-06-01", end_date="2027-06-05").num_days == 5


def test_a_trip_budget_with_hotels_next_to_it_stays_the_trip_budget():
    spec = send("rome 1500 euros with 4 star hotels", budget_amount=1500, budget_currency="EUR", hotel_stars=4)
    assert (spec.budget_amount, spec.accommodation_budget_amount) == (1500, None)


def test_a_nationality_is_not_a_taste():
    assert send("im egyptian food lover", taiwan(), guest_nationality="Egyptian").guest_nationality is None


def test_a_question_without_an_apostrophe():
    read = Extraction(message_type="trip_info", side_question="What is good to do there?")
    assert merge(TripSpec(country="Italy"), read, "whats good to do there for someone like me", NOW).side_question


@pytest.mark.parametrize(("answers", "shown"), [
    (["I need to check if the user is asking about Rome.", "Try the quiet Aventine Hill."], "Try the quiet Aventine Hill."),
    (["The user hates noise.", "I need to think."], None),
])
async def test_the_models_thinking_is_never_shown(answers, shown):
    class Thinking:
        async def chat_structured(self, *args, **kwargs):
            return json.dumps({"answer": answers.pop(0)})

    assert await answer_side_question(Thinking(), "What is good there?") == shown


def test_the_model_cannot_add_to_a_question():
    message = "whats good to do there for someone like me"
    assert own_question("What is good to do there for someone who takes a dog?", message) == message
    assert own_question("Is the food good in Rome?", "is the food good in rome") == "Is the food good in Rome?"


@pytest.mark.parametrize(("message", "country", "region", "place"), [
    ("i want to go to taiwan", "China", "Taiwan", ("Taiwan", None)),
    ("georgia in the usa", "United States", "Georgia", ("United States", "Georgia")),
    ("rome", "Italy", "Rome", ("Italy", "Rome")),
])
def test_the_country_is_the_one_they_typed(message, country, region, place):
    spec = send(message, country=country, region=region)
    assert (spec.country, spec.region) == place
