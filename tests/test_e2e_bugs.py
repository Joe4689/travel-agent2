"""Seven bugs found by using the finished app in a browser, with the exact messages of that report.

The scripted answers are what qwen3.5:4b really returned, mistakes included. The numbers are those
of the report; bug 7 is about the itinerary and isn't covered here.
"""

from datetime import date

import pytest

from agents.grounding import Message, correct_message_type, only_amount
from tests.fakes import trip
from tests.test_conversation_bugs import OFF_TOPIC, YES, spec_of, talk  # noqa: F401  (talk is a fixture)

PLACE = {"region": "Rome", "country": "Italy"}
EUR = {"budget_currency": "EUR"}
PARIS = ("Paris, France, 10 June to 15 June 2027, 2 adults, 2000 EUR total",
         trip(region="Paris", country="France", start_date="2027-06-10", end_date="2027-06-15",
              party_size=2, budget_amount=2000, **EUR))
FAMILY = (PARIS[0].replace("2 adults", "2 adults and 2 children"),
          trip(region="Paris", country="France", start_date="2027-06-10", end_date="2027-06-15",
               party_size=4, budget_amount=2000, **EUR))
UNCLEAR_START = {"message_type": "trip_info", "unclear": ["start_date"]}


def room(adults, *ages, count=1):
    return {"count": count, "adults": adults, "children_ages": list(ages)}


def rooms_of(state):
    return [(r["adults"], r["children_ages"]) for r in spec_of(state, "rooms") or []]


# --- Bug 1: the amount per person was lost ----------------------------------------------

FOUR = trip(**PLACE, start_date="2027-06-10", num_days=5, party_size=4, budget_amount=4000,
            budget_scope="per_person", **EUR)


@pytest.mark.parametrize("message", [
    "Rome, Italy, 5 days from 10 June 2027, 4 adults, 1000 EUR per person",
    "Rome, Italy, 5 days from 10 June 2027, 4 adults, 1000 EUR each",
    "Rome, 4 adults, 1000 EUR per person, 5 days from 10 June 2027",
])
async def test_bug1_the_model_multiplied_the_amount(talk, message):  # noqa: F811
    state, = await talk((message, FOUR))
    assert spec_of(state, "budget_amount", "budget_scope", "budget_currency") == (1000, "per_person", "EUR")
    assert state["action"] == "confirm" and "1,000 EUR per person" in state["reply"]


async def test_bug1_the_whole_paris_trip_in_one_message(talk):  # noqa: F811
    message = ("Paris, July 10 to 15 2027, 2 adults and 2 children aged 5 and 7, one room, "
               "1000 EUR per person, Egyptian nationality")
    # multiplied by the adults only, and without saying that it is per person
    state, = await talk((message, trip(
        region="Paris", country="France", start_date="2027-07-10", end_date="2027-07-15", party_size=4,
        rooms=[room(2, 5, 7)], budget_amount=2000, guest_nationality="Egyptian", **EUR)))
    assert spec_of(state, "budget_amount", "budget_scope", "party_size") == (1000, "per_person", 4)
    assert rooms_of(state) == [(2, [5, 7])] and spec_of(state, "guest_nationality") == "EG"
    assert state["action"] == "confirm"


async def test_bug1_the_next_budget_asks_for_its_scope(talk):  # noqa: F811
    state = (await talk(("Rome, Italy, 5 days from 10 June 2027, 4 adults, 1000 EUR per person", FOUR),
                        ("Our budget is 5000 EUR.", trip(budget_amount=5000, **EUR))))[-1]
    assert state["action"] == "clarify" and "in total or per person" in state["reply"]
    assert spec_of(state, "budget_amount") == 1000


async def test_bug1_an_amount_that_stays_unknown_leaves_the_scope_open(talk):  # noqa: F811
    message = "Rome, Italy, 5 days from 10 June 2027, 4 adults, 1000 EUR per person and 300 EUR each for flights"
    states = await talk((message, FOUR), ("Our budget is 5000 EUR.", trip(budget_amount=5000, **EUR)),
                        ("in total", trip()))
    assert spec_of(states[0], "budget_amount") is None  # which of the two is not ours to guess
    assert states[1]["action"] == "clarify" and spec_of(states[1], "budget_amount") is None
    assert spec_of(states[2], "budget_amount", "budget_scope") == (5000, "total")


@pytest.mark.parametrize(("text", "amount"), [
    ("4 adults, 1000 EUR per person", 1000), ("3 people, 1,200 EUR pp", 1200), ("1k EUR each, 4 of us", 1000),
    ("July 10 to 15 2027, EUR 1000 per person", 1000), ("€1000 each, 4 adults", 1000), ("1000 EUR, 10 June", 1000),
    ("1000 EUR 10 June 2027", 1000), ("2 rooms, 1000 EUR each", 1000), ("in June 2027, 900 euros per person", 900),
    ("1000 EUR per person and 300 EUR for flights", None), ("EUR 1000, EUR 300", None), ("$1500 and 300 EUR", None),
    ("4 adults, 1000-1500 EUR per person", None), ("4 adults, €1000 to €1500 each", None), ("EUR 1000 EUR 300", None),
    ("1000 EUR per person from 10/06/2027", 1000), ("4 adults paying in EUR", None),
    ("4 adults for 5 days", None), ("1000 EUR for the hotel", None),
])
def test_bug1_only_money_is_money(text, amount):
    assert only_amount(Message(text)) == amount


async def test_bug1_a_total_is_not_touched(talk):  # noqa: F811
    state, = await talk(("Rome, 5 days from 10 June 2027, 4 adults, 4000 EUR total, so 1000 EUR per person", trip(
        **PLACE, start_date="2027-06-10", num_days=5, party_size=4, budget_amount=4000, **EUR)))
    assert spec_of(state, "budget_amount", "budget_scope") == (4000, "total")


# --- Bug 2: "one kid" became the whole group --------------------------------------------

WIFE = ("Rome with my wife, 2000 EUR total, from 10 June 2027",
        trip(**PLACE, party_size=2, start_date="2027-06-10", budget_amount=2000, **EUR))


async def test_bug2_one_kid_joins_the_couple(talk):  # noqa: F811
    states = await talk(WIFE, ("One kid aged 5, 7 days.", trip(party_size=1, num_days=7)), ("one room", trip()))
    assert spec_of(states[1], "party_size", "num_days") == (3, 7)
    assert rooms_of(states[1]) == [] and "3 travellers" in states[1]["reply"]
    assert rooms_of(states[2]) == [(2, [5])]


@pytest.mark.parametrize(("first", "message", "model", "people"), [
    # the model answered 2, 6 and nothing at all for a child who joins two adults
    ("Rome, 2 adults, from 10 June 2027", "one child aged 5, 7 days", 2, 3),
    ("Rome with my wife, from 10 June 2027", "plus two kids", 6, 4),
    ("Rome with my husband, from 10 June 2027", "two children aged 5 and 7", None, 4),
    ("Rome, just me, from 10 June 2027", "one kid aged 5", 1, 2),
    ("Rome, 3 adults, from 10 June 2027", "we have one kid, 5 years old", 4, 4),
])
async def test_bug2_children_are_added_to_known_adults(talk, first, message, model, people):  # noqa: F811
    adults = 1 if "just me" in first else 3 if "3 adults" in first else 2
    state = (await talk((first, trip(**PLACE, party_size=adults, start_date="2027-06-10")),
                        (message, trip(party_size=model))))[-1]
    assert spec_of(state, "party_size") == people


async def test_bug2_unknown_adults_are_asked_for(talk):  # noqa: F811
    """One of the four, or a fifth? The old number stays until we hear."""
    states = await talk(("Rome, 4 travellers, 2000 EUR total, from 10 June 2027", trip(
        **PLACE, party_size=4, start_date="2027-06-10", budget_amount=2000, **EUR)),
        ("One kid aged 5, 7 days.", trip(party_size=1, num_days=7)), ("5", trip(num_days=5)))
    assert spec_of(states[1], "party_size", "num_days") == (4, 7)
    assert states[1]["fields"] == ["party_size"] and "How many people" in states[1]["reply"]
    assert spec_of(states[2], "party_size", "num_days") == (5, 7)


@pytest.mark.parametrize(("message", "model", "people"), [
    ("one kid is 5 and the other is 7", 4, 4),  # says more about the two we know
    ("one kid aged 5", 1, 4),
    ("only one kid is coming, so 3 people", 3, 3),
    ("make it 2 adults and 1 kid", 3, 3),
])
async def test_bug2_children_we_know_are_not_added_again(talk, message, model, people):  # noqa: F811
    state = (await talk(FAMILY, (message, trip(party_size=model))))[-1]
    assert spec_of(state, "party_size") == people


@pytest.mark.parametrize(("message", "model", "people"), [
    ("we need one child seat", None, 2), ("we are leaving our two kids at home", 2, 2), ("do two kids get a discount?", None, 2),
    ("my parents and one kid are joining us", 5, 5), ("6 people, two kids among them", 6, 6),
])
async def test_bug2_other_messages_about_kids(talk, message, model, people):  # noqa: F811
    state = (await talk(WIFE, (message, trip(party_size=model))))[-1]
    assert spec_of(state, "party_size") == people


# --- Bug 3: "Paris, Italy" --------------------------------------------------------------

ROME = ("What about Rome instead?", trip(**PLACE))
KEEP = ("no, keep Paris", trip(region="Paris"))


@pytest.mark.parametrize("confirmed", [False, True])
async def test_bug3_back_to_the_first_city(talk, confirmed):  # noqa: F811
    state = (await talk(PARIS, *[("yes", YES)] * confirmed, ROME, KEEP))[-1]
    assert spec_of(state, "country", "region") == ("France", "Paris")
    assert "country Italy -> France, city Rome -> Paris" in state["reply"]
    assert state["action"] == "confirm" and state["confirmed"] is False


async def test_bug3_back_and_forth(talk):  # noqa: F811
    states = await talk(PARIS, ROME, ("What about Madrid?", trip(region="Madrid", country="Spain")),
                        ("go back to Rome", trip(region="Rome")), ("no, keep paris", trip(region="Paris")))
    assert [spec_of(s, "country", "region") for s in states[2:]] == [
        ("Spain", "Madrid"), ("Italy", "Rome"), ("France", "Paris")]


async def test_bug3_another_city_of_the_same_country(talk):  # noqa: F811
    states = await talk(PARIS, ("Lyon instead", trip(region="Lyon", country="France")), KEEP)
    assert [spec_of(s, "country", "region") for s in states[1:]] == [("France", "Lyon"), ("France", "Paris")]


@pytest.mark.parametrize("message", ["keep Barcelona", "no, keep Barcelona"])
async def test_bug3_an_unknown_city_never_gets_the_old_country(talk, message):  # noqa: F811
    """The model leaves the country out here; it gives one for "Barcelona instead"."""
    states = await talk(PARIS, (message, trip(region="Barcelona")), ("Spain", trip(country="Spain")))
    assert spec_of(states[1], "country", "region") == (None, "Barcelona")
    assert states[1]["fields"] == ["country"] and "Barcelona" in states[1]["reply"]
    assert spec_of(states[2], "country", "region") == ("Spain", "Barcelona")


async def test_bug3_the_model_repeats_the_current_country(talk):  # noqa: F811
    state = (await talk(PARIS, ROME, ("no, keep Paris", trip(region="Paris", country="Italy"))))[-1]
    assert spec_of(state, "country", "region") == ("France", "Paris")


async def test_bug3_the_same_city_in_other_words(talk):  # noqa: F811
    first = ("New York, 2 adults", trip(region="New York", country="United States", party_size=2))
    state = (await talk(first, ("keep New York City", trip(region="New York City"))))[-1]
    assert spec_of(state, "country", "region") == ("United States", "New York City")
    state = (await talk(first, ("keep York", trip(region="York"))))[-1]
    assert spec_of(state, "country", "region") == (None, "York")


async def test_bug3_a_country_in_the_message_wins(talk):  # noqa: F811
    state = (await talk(PARIS, ROME, ("Paris in the United States", trip(region="Paris", country="United States"))))[-1]
    assert spec_of(state, "country", "region") == ("United States", "Paris")


# --- Bug 4: ages said without "kids" ----------------------------------------------------

AGES = trip(rooms=[room(2, 5, 7)])


@pytest.mark.parametrize("message", ["they are 5 and 7", "their ages are 5 and 7", "she is 5 and he is 7", "ages: 5 and 7"])
async def test_bug4_ages_in_the_next_message(talk, message):  # noqa: F811
    states = await talk(FAMILY, (message, AGES), ("yes", YES),
                        ("one room for all of us", trip(rooms=[room(4, 4, 8)])))
    assert states[1]["notes"]["child_ages"] == [5, 7]
    assert spec_of(states[1], "party_size", "num_days") == (4, 6)
    assert rooms_of(states[3]) == [(2, [5, 7])]


@pytest.mark.parametrize(("message", "model"), [
    ("5 and 7", trip(num_days=5, start_date="2027-01-19")),
    ("5, 7", {"message_type": "trip_info", "unclear": ["country", "region"], "conflicts": [
        {"field": "num_days", "options": ["5", "7"]}, {"field": "start_date", "options": ["5", "7"]}]}),
    ("5 and 7 years", trip(rooms=[room(2, 4, 8)])),
    ("5 and 7", OFF_TOPIC),
])
async def test_bug4_bare_ages_change_nothing_else(talk, message, model):  # noqa: F811
    states = await talk(FAMILY, ("yes", YES), (message, model))
    assert states[2]["notes"]["child_ages"] == [5, 7]
    assert states[2]["spec"] == states[1]["spec"]
    assert states[2]["confirmed"] is True


async def test_bug4_the_ages_said_twice(talk):  # noqa: F811
    states = await talk(FAMILY, ("they are 5 and 7", AGES), ("yes", YES),
                        ("5 and 7", trip(num_days=5, start_date="2027-01-19")))
    assert states[3]["spec"] == states[2]["spec"] and states[3]["action"] == "confirmed"


async def test_bug4_numbers_we_asked_for_are_not_ages(talk):  # noqa: F811
    states = await talk(("Rome from 10 June 2027, 2 adults and 1 child", trip(
        **PLACE, start_date="2027-06-10", party_size=3)), ("5", trip(num_days=5)))
    assert spec_of(states[1], "num_days") == 5 and states[1]["notes"]["child_ages"] == []


async def test_bug4_one_child(talk):  # noqa: F811
    first = (PARIS[0].replace("2 adults", "2 adults and 1 child"), trip(
        region="Paris", country="France", start_date="2027-06-10", end_date="2027-06-15", party_size=3,
        budget_amount=2000, **EUR))
    state = (await talk(first, ("yes", YES), ("5", trip(num_days=5))))[-1]
    assert spec_of(state, "num_days") == 6 and state["notes"]["child_ages"] == [5]


@pytest.mark.parametrize("message", ["they're 5 and 7, one room", "5 and 7, one room"])
async def test_bug4_ages_and_a_room_together(talk, message):  # noqa: F811
    state = (await talk(FAMILY, (message, AGES)))[-1]
    assert rooms_of(state) == [(2, [5, 7])]


@pytest.mark.parametrize(("message", "model"), [
    ("one room for all of us", trip(rooms=[room(4, 4, 8)])),  # made up
    ("they are 5, 7 and 9", trip(rooms=[room(2, 5, 7, 9)])),  # three ages for two children
    ("5 and 7 June", trip(rooms=[room(2, 5, 7)])),
    ("2 rooms for 5 or 7 days", trip(rooms=[room(2, 5, 7)])),
])
async def test_bug4_other_numbers_are_not_ages(talk, message, model):  # noqa: F811
    state = (await talk(FAMILY, (message, model)))[-1]
    assert state["notes"]["child_ages"] == []


async def test_bug4_without_children_numbers_mean_what_they_did(talk):  # noqa: F811
    states = await talk(PARIS, ("they are 5 and 7", AGES), ("5 days", trip(num_days=5)))
    assert states[1]["notes"]["child_ages"] == [] and states[1]["notes"]["kids"] is False
    assert spec_of(states[2], "num_days") == 5


# --- Bug 5: "next week instead" was ignored ---------------------------------------------

@pytest.mark.parametrize(("message", "says"), [
    ("Next week instead", "next week"), ("over Christmas instead", "Christmas"),
    ("Can we go next week instead?", "next week"), ("what about next week?", "next week"),
    ("actually next week", "next week"), ("in summer instead", "summer"),
])
@pytest.mark.parametrize("confirmed", [False, True])
async def test_bug5_asks_for_the_new_day(talk, message, says, confirmed):  # noqa: F811
    state = (await talk(PARIS, *[("yes", YES)] * confirmed, (message, UNCLEAR_START)))[-1]
    assert spec_of(state, "start_date", "num_days") == (None, 6)
    assert (state["action"], state["fields"], state["confirmed"]) == ("ask", ["start_date"], False)
    assert says in state["reply"] and state["reply"].endswith("?")


async def test_bug5_a_day_we_can_work_out(talk):  # noqa: F811
    state = (await talk(PARIS, ("tomorrow instead", UNCLEAR_START)))[-1]
    assert spec_of(state, "start_date", "num_days") == ("2026-12-31", 6)
    state = (await talk(PARIS, ("next weekend instead", UNCLEAR_START)))[-1]
    assert state["action"] == "clarify" and "Saturday 2 January 2027" in state["reply"]


@pytest.mark.parametrize(("today", "answer", "start"), [
    (date(2026, 12, 31), "Tuesday", "2027-01-05"), (date(2026, 12, 31), "the 7th", "2027-01-07"),
    # on a Monday, "Friday" alone would be this week's
    (date(2027, 1, 4), "Friday", "2027-01-15"), (date(2027, 1, 4), "15 January", "2027-01-15"),
])
async def test_bug5_the_day_falls_in_that_week(talk, today, answer, start):  # noqa: F811
    state = (await talk(PARIS, ("Next week instead", UNCLEAR_START), (answer, UNCLEAR_START | (
        trip(start_date=start) if "the" in answer or "January" in answer else {})), today=today))[-1]
    assert spec_of(state, "start_date", "num_days") == (start, 6)
    assert state["action"] == "confirm"


async def test_bug5_the_24th_after_christmas(talk):  # noqa: F811
    state = (await talk(PARIS, ("over Christmas instead", UNCLEAR_START), ("the 24th", trip(start_date="2027-01-24"))))[-1]
    assert spec_of(state, "start_date") == "2027-12-24"


@pytest.mark.parametrize(("message", "model"), [
    ("no, keep the old date", trip(start_date="2027-01-15", end_date="2027-01-19")), ("never mind", OFF_TOPIC),
])
async def test_bug5_the_old_date_can_come_back(talk, message, model):  # noqa: F811
    states = await talk(PARIS, ("Next week instead", UNCLEAR_START), (message, model))
    assert states[2]["spec"] == states[0]["spec"] and states[2]["action"] == "confirm"


async def test_bug5_a_day_without_its_month(talk):  # noqa: F811
    states = await talk(PARIS, ("in summer instead", UNCLEAR_START), ("the 10th", trip(start_date="2027-01-10")),
                        ("10 July", trip(start_date="2027-07-10")))
    assert spec_of(states[2], "start_date") is None and "month" in states[2]["reply"]
    assert spec_of(states[3], "start_date") == "2027-07-10"


@pytest.mark.parametrize("message", [
    "what about Christmas markets?", "actually, is Paris nice in winter?", "let's not go next week", "a hotel with a spring instead",
    "summer or winter instead", "we go every summer", "we return next week", "can we book it next week?",
])
def test_bug5_these_do_not_move_the_trip(message):
    from agents.dates import moved_to
    assert moved_to(Message(message)) is None


@pytest.mark.parametrize(("message", "model"), [
    ("I start a new job next week", UNCLEAR_START), ("is it crowded at Christmas?", UNCLEAR_START),
    ("not next week", UNCLEAR_START), ("June is perfect", UNCLEAR_START),
    ("is Paris nicer in winter instead of summer?", UNCLEAR_START),
])
async def test_bug5_the_date_stays_otherwise(talk, message, model):  # noqa: F811
    state = (await talk(PARIS, (message, model)))[-1]
    assert spec_of(state, "start_date") == "2027-06-10"


# --- Bug 6: "Egyptian" at the end of the trip -------------------------------------------

async def test_bug6_the_nationality_in_a_list(talk):  # noqa: F811
    message = ("Rome, Italy, 5 days from 10 June 2027, 4 adults, 4000 EUR total, 2 rooms with 2 adults each, "
               "1500 EUR for the hotel, Egyptian")
    state, = await talk((message, trip(
        **PLACE, start_date="2027-06-10", num_days=5, party_size=4, budget_amount=4000,
        accommodation_budget_amount=1500, rooms=[room(2, count=2)], guest_nationality="Egyptian", **EUR)))
    assert spec_of(state, "guest_nationality", "budget_amount", "accommodation_budget_amount") == ("EG", 4000, 1500)
    assert "nationality." not in state["reply"] and state["reply"].endswith("Is this right?")


@pytest.mark.parametrize(("message", "model", "code"), [
    ("Rome, Egyptian, 5 days from 10 June 2027", "Egyptian", "EG"),
    ("Rome, 5 days, 2 adults, British", "British", "GB"),
    ("Rome, 5 days, Egyptian nationality, 2 adults", "Egyptian", "EG"),
    ("Rome, Italy, 5 days, 2 adults", "Italian", None),  # the destination
    ("Rome, 5 days, Italian, French and sushi restaurants", "Italian", None),
    ("Rome, 5 days, we love Italian food", "Italian", None),
    ("is the food there French, Italian?", "Italian", None),
    ("Rome, 5 days, Egyptian and British", "Egyptian", None),
])
async def test_bug6_only_a_nationality_of_its_own(talk, message, model, code):  # noqa: F811
    state, = await talk((message, trip(**PLACE, guest_nationality=model)))
    assert spec_of(state, "guest_nationality") == code


# --- Bug 8: "No children." was a no -----------------------------------------------------

NO_KIDS = trip(party_size=2, rooms=[room(2)])


@pytest.mark.parametrize("message", ["No children.", "No kids", "no children, thanks"])
async def test_bug8_the_trip_stays_ready(talk, message):  # noqa: F811
    states = await talk(PARIS, (message, NO_KIDS), ("yes", YES))
    assert states[1]["action"] == "confirm" and states[1]["reply"].endswith("Is this right?")
    assert states[1]["spec"] == states[0]["spec"]
    assert states[2]["action"] == "confirmed"


async def test_bug8_a_confirmed_trip_stays_confirmed(talk):  # noqa: F811
    state = (await talk(PARIS, ("yes", YES), ("No children.", NO_KIDS)))[-1]
    assert state["action"] == "confirmed" and state["confirmed"] is True


async def test_bug8_the_guess_of_the_model_is_not_saved(talk):  # noqa: F811
    four = (PARIS[0].replace("2 adults", "4 adults"), trip(**PLACE, party_size=4))
    state = (await talk(four, ("No kids", NO_KIDS)))[-1]
    assert spec_of(state, "party_size", "rooms") == (4, None)


@pytest.mark.parametrize("message", ["no", "No.", "no, that's wrong", "nope", "No, children aged 5 and 7", "no, 3 adults"])
def test_bug8_a_real_no_is_still_a_no(message):
    assert correct_message_type("trip_info", message) == "no"
