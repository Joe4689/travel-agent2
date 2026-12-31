"""Six bugs from real conversations, each played through the whole graph.

The scripted answers are what qwen3.5:4b really returned, mistakes included.
"""

from datetime import date

import pytest

from agents.graph import build_graph, run_turn
from tests.fakes import FakeLLM, trip

WEDNESDAY = date(2026, 12, 30)
PARIS = "Paris, France, 5 days starting June 10 2027, 2 adults, 2000 EUR total"
PARIS_TRIP = trip(region="Paris", country="France", start_date="2027-06-10", num_days=5,
                  party_size=2, budget_amount=2000, budget_currency="EUR")
YES = {"message_type": "yes"}
OFF_TOPIC = {"message_type": "off_topic"}


@pytest.fixture
def talk():
    """Play (message, model answer) pairs and return the state after each."""
    async def play(*turns, today=WEDNESDAY):
        llm = FakeLLM({})
        graph = build_graph(llm, today=lambda: today)
        states = []
        for message, answer in turns:
            llm.answers[message] = answer
            states.append(await run_turn(graph, "session_bugs", message))
        return states
    return play


def spec_of(state, *names):
    values = tuple(state["spec"][name] for name in names)
    return values if len(values) > 1 else values[0]


# --- 1. Relative dates ------------------------------------------------------------------

LISBON = "Lisbon next Friday for 4 nights, just me, 700 EUR"
LISBON_TRIP = trip(country="Portugal", region="Lisbon", start_date="2026-12-30", num_days=4,
                   budget_amount=700, budget_currency="EUR", party_size=1)


async def test_dates_next_friday_asks_which_friday(talk):
    state, = await talk((LISBON, LISBON_TRIP))
    assert spec_of(state, "start_date") is None
    assert "Friday 1 January 2027" in state["reply"] and "Friday 8 January 2027" in state["reply"]
    assert state["reply"].endswith("Which one is right?")
    assert spec_of(state, "region", "num_days", "budget_amount") == ("Lisbon", 5, 700)  # the rest is kept


@pytest.mark.parametrize(("answer", "model", "start"), [
    ("the 8th", trip(start_date="2027-12-08"), "2027-01-08"),
    ("8 January", trip(start_date="2027-01-08"), "2027-01-08"),
    ("the first one", trip(region="Sydney", country="Australia"), "2027-01-01"),
    ("the second one", OFF_TOPIC, "2027-01-08"),
    ("the later one", OFF_TOPIC, "2027-01-08"),
    ("this Friday", trip(start_date="2026-12-30"), "2027-01-01"),
    ("20 January", trip(start_date="2027-01-20"), "2027-01-20"),
])
async def test_dates_the_answer_picks_the_friday(talk, answer, model, start):
    state = (await talk((LISBON, LISBON_TRIP), (answer, model)))[-1]
    assert spec_of(state, "start_date") == start
    assert spec_of(state, "region") == "Lisbon"
    assert state["action"] == "confirm"


async def test_dates_the_friday_question_stays_open(talk):
    states = await talk((PARIS, PARIS_TRIP), ("move it to next Friday", trip(start_date="2027-12-31")),
                        ("yes", YES), ("the 1st", trip(start_date="2027-01-01")))
    assert states[1]["action"] == states[2]["action"] == "clarify"
    assert spec_of(states[2], "start_date") == "2027-06-10"
    assert spec_of(states[3], "start_date") == "2027-01-01"


async def test_dates_another_vague_date_ends_the_friday_question(talk):
    states = await talk((LISBON, LISBON_TRIP), ("rather some time in June", trip(start_date="2027-06-01")),
                        ("the 10th", trip(start_date="2027-01-10")))
    assert states[1]["action"] == "ask" and states[1]["fields"] == ["start_date"]
    assert spec_of(states[2], "start_date") == "2027-06-10"


async def test_dates_never_mind_keeps_the_old_date(talk):
    state = (await talk((PARIS, PARIS_TRIP), ("move it to next Friday", trip(start_date="2027-12-31")),
                        ("never mind", {"message_type": "greeting"})))[-1]
    assert (state["action"], spec_of(state, "start_date")) == ("confirm", "2027-06-10")


@pytest.mark.parametrize(("message", "model_said", "start"), [
    ("Rome today for 3 days", "2027-12-30", "2026-12-30"),
    ("Rome tomorrow for 3 days", "2026-12-30", "2026-12-31"),
    ("Rome the day after tomorrow", "2026-12-31", "2027-01-01"),
    ("Rome on Friday", "2026-12-30", "2027-01-01"),
    ("Rome this Friday", "2027-12-31", "2027-01-01"),
    ("Rome on Tuesday", "2026-12-30", "2027-01-05"),
    ("Rome on Friday next week", "2026-12-30", "2027-01-08"),
    ("Rome this weekend, 2 people", None, "2027-01-02"),
    ("Rome in two weeks for 5 days", "2027-12-27", "2027-01-13"),
    ("Rome in 10 days", "2027-12-27", "2027-01-09"),
    ("Rome a week from tomorrow", "2027-12-27", "2027-01-07"),
    ("Greece on Friday 8 January for a week", "2027-01-08", "2027-01-08"),
    ("Greece, Friday the 8th of January", "2027-01-08", "2027-01-08"),
    ("tomorrow until 15 January in Rome", "2026-12-31", "2026-12-31"),
])
async def test_dates_are_calculated_not_taken_from_the_model(talk, message, model_said, start):
    found = trip(country="Italy", start_date=model_said) if model_said else trip(country="Italy")
    state, = await talk((message, found))
    assert spec_of(state, "start_date") == start


@pytest.mark.parametrize("message", [
    "Rome next week for 5 days", "Rome over Christmas for 5 days", "Rome next month, 2 people",
    "maybe Rome next time", "Rome over Easter", "Rome next summer",
])
async def test_dates_without_a_day_are_asked_for(talk, message):
    state, = await talk((message, trip(region="Rome", country="Italy", start_date="2026-12-30")))
    assert spec_of(state, "start_date") is None
    assert state["action"] == "ask" and "start_date" in state["fields"]


async def test_dates_next_friday_is_clear_when_only_one_is_possible(talk):
    saturday = date(2027, 1, 2)
    state, = await talk(("Rome next Friday", trip(country="Italy", start_date="2027-01-02")), today=saturday)
    assert spec_of(state, "start_date") == "2027-01-08"
    friday = date(2027, 1, 1)
    state, = await talk(("Rome next Friday", trip(country="Italy", start_date="2027-01-01")), today=friday)
    assert spec_of(state, "start_date") == "2027-01-08"


async def test_dates_a_range_of_weekdays_gives_the_length(talk):
    state, = await talk(("from Friday to Sunday in Rome", trip(
        country="Italy", start_date="2027-12-31", end_date="2028-01-02")))
    assert spec_of(state, "start_date", "num_days") == ("2027-01-01", 3)
    # both Fridays give the same length, so only the Friday is asked for
    state, = await talk(("from next Friday to Sunday in Rome", trip(
        country="Italy", start_date="2027-12-31", end_date="2028-01-02")))
    assert spec_of(state, "start_date", "num_days") == (None, 3)
    assert state["action"] == "clarify"


async def test_dates_a_remark_with_tomorrow_is_not_a_start_date(talk):
    state = (await talk((PARIS, PARIS_TRIP), ("I'll decide tomorrow", {"message_type": "greeting"})))[-1]
    assert spec_of(state, "start_date") == "2027-06-10"


# --- 2. A month mentioned earlier ---------------------------------------------------------


GREECE = ("we want to go to Greece in June 2027", trip(region="Greece", start_date="2027-06-01"))
PEOPLE = ("2 people, 1500 EUR", trip(party_size=2, budget_amount=1500, budget_currency="EUR"))


async def test_month_said_earlier_is_used_for_the_day(talk):
    states = await talk(GREECE, PEOPLE, ("the 10th, for a week", trip(start_date="2027-12-10", num_days=7)))
    assert spec_of(states[0], "start_date") is None
    assert spec_of(states[-1], "start_date", "num_days") == ("2027-06-10", 7)


async def test_month_said_earlier_is_used_for_a_range(talk):
    state = (await talk(GREECE, ("from the 10th to the 17th", trip(
        start_date="2027-01-10", end_date="2027-01-17"))))[-1]
    assert spec_of(state, "start_date", "num_days") == ("2027-06-10", 8)
    state = (await talk(GREECE, ("from the 28th to the 3rd", trip(
        start_date="2027-01-28", end_date="2027-02-03"))))[-1]
    assert spec_of(state, "start_date", "num_days") == ("2027-06-28", 6)


@pytest.mark.parametrize(("first", "start"), [
    ("Greece in June", "2027-06-10"), ("Greece next month", "2027-01-10"), ("Greece in May", "2027-05-10"),
    ("Greece, maybe in June. Actually in July", "2027-01-10"),  # two months: neither is certain
    ("we may go to Greece", "2027-01-10"),  # not a month
])
async def test_month_without_a_year_and_unclear_months(talk, first, start):
    state = (await talk((first, trip(country="Greece")), ("the 10th", trip(start_date="2027-12-10"))))[-1]
    assert spec_of(state, "start_date") == start


async def test_month_the_latest_one_wins(talk):
    state = (await talk(GREECE, ("rather in July", trip(start_date="2027-07-01")),
                        ("the 10th", trip(start_date="2027-06-10"))))[-1]
    assert spec_of(state, "start_date") == "2027-07-10"


async def test_month_a_full_date_beats_the_remembered_month(talk):
    states = await talk(GREECE, ("10 August", trip(start_date="2027-08-10")),
                        ("make it the 12th", trip(start_date="2027-01-12")))
    assert spec_of(states[1], "start_date") == "2027-08-10"
    assert spec_of(states[2], "start_date") == "2027-08-12"  # the month of the date we have


async def test_month_without_that_day_is_asked_again(talk):
    state = (await talk(GREECE, ("the 31st", trip(start_date="2027-12-31"))))[-1]
    assert spec_of(state, "start_date") is None
    assert "start_date" in state["fields"]


async def test_month_in_a_question_is_not_remembered(talk):
    state = (await talk(("Greece please", trip(country="Greece")),
                        ("is June nice?", {"message_type": "trip_info", "side_question": "Is June nice?"}),
                        ("the 10th", trip(start_date="2027-12-10"))))[-1]
    assert spec_of(state, "start_date") == "2027-01-10"


# --- 3. A question about another place ------------------------------------------------------


def about(question, **updates):
    return {"message_type": "trip_info", "updates": updates, "side_question": question}


ROME_QUESTION = ("is Rome nice in winter?", about("Is Rome nice in winter?", region="Rome", country="Italy"))


async def test_question_about_another_city_keeps_the_confirmed_trip(talk):
    states = await talk((PARIS, PARIS_TRIP), ("yes", YES), ROME_QUESTION)
    assert spec_of(states[-1], "country", "region") == ("France", "Paris")
    assert states[-1]["confirmed"] is True and states[-1]["spec"] == states[1]["spec"]
    assert states[-1]["side_answer"] == "It's lovely that time of year."


async def test_question_before_confirming_keeps_the_destination(talk):
    state = (await talk((PARIS, PARIS_TRIP), ROME_QUESTION))[-1]
    assert spec_of(state, "country", "region") == ("France", "Paris")
    assert state["action"] == "confirm"


@pytest.mark.parametrize(("message", "answer"), [
    ("is Lyon far from Paris?", about("Is Lyon far from Paris?", region="Lyon", country="France")),
    ("is rome nice in winter", about("Is Rome nice in winter?", region="Rome", country="Italy")),
    ("Is Rome or Milan nicer?", {**about("Is Rome or Milan nicer?"),
                                 "conflicts": [{"field": "region", "options": ["Rome", "Milan"]}]}),
])
async def test_question_forms_that_change_nothing(talk, message, answer):
    state = (await talk((PARIS, PARIS_TRIP), ("yes", YES), (message, answer)))[-1]
    assert spec_of(state, "country", "region") == ("France", "Paris")
    assert state["confirmed"] is True


@pytest.mark.parametrize(("message", "question"), [
    ("what about Rome instead?", None),
    ("how about Rome?", None),
    ("can we go to Rome instead?", "Can we go to Rome instead?"),
    ("what about Rome?", "What about Rome?"),
    ("Make it Rome. Is it nice in winter?", "Is Rome nice in winter?"),
    ("let's go to Rome, is it nice in winter?", "Is Rome nice in winter?"),
])
async def test_question_that_asks_for_a_change_still_changes(talk, message, question):
    found = about(question, region="Rome", country="Italy")
    state = (await talk((PARIS, PARIS_TRIP), ("yes", YES), (message, found)))[-1]
    assert spec_of(state, "country", "region") == ("Italy", "Rome")
    assert state["action"] == "confirm"


async def test_question_can_still_fill_an_open_destination(talk):
    state, = await talk(ROME_QUESTION)
    assert spec_of(state, "country", "region") == ("Italy", "Rome")
    state = (await talk(("7 days in Italy", trip(country="Italy", num_days=7)), ROME_QUESTION))[-1]
    assert spec_of(state, "country", "region") == ("Italy", "Rome")
    state = (await talk(("7 days in France", trip(country="France", num_days=7)), ROME_QUESTION))[-1]
    assert spec_of(state, "country", "region") == ("France", None)


# --- 4. "No children" ------------------------------------------------------------------------


ONE_DOUBLE = [{"adults": 2, "children_ages": []}]


@pytest.mark.parametrize(("message", "answer"), [
    ("2 adults, no children, one room", trip(party_size=2, rooms=[{"adults": 2}])),
    ("no kids, one room", trip(party_size=2, rooms=[{"adults": 2}])),
    ("one room, we don't have children", trip(rooms=[{"adults": 2}])),
    ("one room, we don’t have any kids", trip()),
    ("one room without children", trip()),
    ("just adults, 0 children, one room", trip()),
])
async def test_no_children_fills_the_room(talk, message, answer):
    state = (await talk((PARIS, PARIS_TRIP), ("yes", YES), (message, answer)))[-1]
    assert spec_of(state, "rooms", "party_size") == (ONE_DOUBLE, 2)
    assert state["rejected"] == {} and state["children"] is False


async def test_no_children_does_not_block_a_later_room(talk):
    state = (await talk((PARIS, PARIS_TRIP), ("we have no children", trip()),
                        ("1 room", trip(rooms=[{"count": 1}]))))[-1]
    assert spec_of(state, "rooms") == ONE_DOUBLE


async def test_no_children_answers_the_question_about_a_family(talk):
    state = (await talk((PARIS.replace("2 adults", "a family of 4"), trip(**{**PARIS_TRIP["updates"], "party_size": 4})),
                        ("no children, one room", trip(party_size=2, rooms=[{"adults": 2}]))))[-1]
    assert spec_of(state, "party_size") == 4  # nobody said 2
    assert spec_of(state, "rooms") == [{"adults": 4, "children_ages": []}]


async def test_no_children_after_all_leaves_the_adults(talk):
    kids = ("2 adults and 2 kids aged 5 and 7 to Rome, Italy", trip(party_size=4, region="Rome", country="Italy"))
    state = (await talk(kids, ("actually no kids", {"message_type": "no"})))[-1]
    assert spec_of(state, "party_size") == 2
    # without the ages, only the traveller knows how many are left
    no_ages = ("4 of us with our kids to Rome", trip(party_size=4, region="Rome", country="Italy"))
    state = (await talk(no_ages, ("actually no kids", trip())))[-1]
    assert spec_of(state, "party_size") is None and "party_size" in state["fields"]


@pytest.mark.parametrize("message", [
    "one room for 2 adults and a child", "no, kids are coming too, one room", "one room, no children under 5",
    "one room, no other children",
])
async def test_children_who_do_come_still_need_their_ages(talk, message):
    state = (await talk((PARIS, PARIS_TRIP), (message, trip(rooms=[{"adults": 2}]))))[-1]
    assert spec_of(state, "rooms") is None and state["children"] is True


# --- 5. Children's ages before the rooms -------------------------------------------------------


KIDS = ("2 adults and 2 kids aged 5 and 7 to Rome, Italy", trip(party_size=4, region="Rome", country="Italy"))
FAMILY_ROOM = [{"adults": 2, "children_ages": [5, 7]}]


@pytest.mark.parametrize(("message", "answer"), [
    # the model copied 4 and 8 from an example in the prompt
    ("one room for all of us", trip(rooms=[{"adults": 4, "children_ages": [4, 8]}])),
    ("one room for all of us", trip(rooms=[{"adults": 2}])),
    ("one room for 4 people", trip(rooms=[{"adults": 4}])),
    ("one room for 2 adults and the kids", trip(rooms=[{"adults": 2}])),
    ("1 room", trip()),
])
async def test_ages_given_first_are_used_for_one_room(talk, message, answer):
    state = (await talk(KIDS, ("2000 EUR", trip(budget_amount=2000, budget_currency="EUR")), (message, answer)))[-1]
    assert spec_of(state, "rooms", "party_size") == (FAMILY_ROOM, 4)
    assert "rooms" not in state["rejected"]


@pytest.mark.parametrize(("text", "ages"), [
    ("our kids are 5 and 7 years old", [5, 7]), ("a 5-year-old and a 7 year old", [5, 7]),
    ("children: ages 3, 6 and 9", [3, 6, 9]), ("my son is aged five", [5]), ("two kids (5 and 7)", [5, 7]),
    ("two kids both aged 6", [6, 6]), ("a baby 6 months old", [0]), ("5yo and 7yo kids", [5, 7]),
    ("the kids are 5 and 7", [5, 7]),
    # not certain, or not children
    ("3 kids aged 5 and 7", []), ("kids aged 5 to 9", []), ("two 5-year-olds", []), ("kids under 5", []),
    ("we are aged 30 and 35", []), ("2 kids, 5 days", []), ("kids aged 5 and 18", []), ("no kids aged 5", []),
    ("2 kids and 7 days in June", []), ("5 adults and 2 kids", []),
])
def test_ages_read_from_the_message(text, ages):
    from agents.grounding import Message, stated_child_ages
    assert stated_child_ages(Message(text)) == ages


async def test_ages_several_rooms_are_never_guessed(talk):
    state = (await talk(KIDS, ("2 rooms, one adult and one child in each", trip(
        rooms=[{"adults": 1}, {"adults": 1}]))))[-1]
    assert spec_of(state, "rooms") is None
    assert "5 and 7" in state["reply"] and "which room" in state["reply"]
    assert "the age of any child" not in state["reply"]  # we have just said that we know them
    state = (await talk(KIDS, ("Room 1: 1 adult and a child aged 5, room 2: 1 adult and a child aged 7", trip(
        rooms=[{"adults": 1, "children_ages": [5]}, {"adults": 1, "children_ages": [7]}]))))[-1]
    assert spec_of(state, "rooms") == [{"adults": 1, "children_ages": [5]}, {"adults": 1, "children_ages": [7]}]


async def test_ages_alone_do_not_start_a_question_about_rooms(talk):
    message, answer = KIDS
    made_up = trip(**answer["updates"], rooms=[{"adults": 2, "children_ages": [5, 7]}])
    state, = await talk((message, made_up))
    assert spec_of(state, "rooms") is None and state["rejected"] == {}


async def test_ages_can_be_corrected(talk):
    state = (await talk(KIDS, ("sorry, the kids are 6 and 7", trip()), ("one room", trip())))[-1]
    assert spec_of(state, "rooms") == [{"adults": 2, "children_ages": [6, 7]}]


async def test_ages_are_not_invented(talk):
    state = (await talk(("2 adults and 2 kids to Rome", trip(party_size=4, country="Italy")),
                        ("one room for all of us", trip(rooms=[{"adults": 2, "children_ages": [4, 8]}]))))[-1]
    assert spec_of(state, "rooms") is None


# --- 6. A new budget after a per-person one ------------------------------------------------------


EACH = ("Rome, 1000 EUR each, 4 people", trip(
    region="Rome", country="Italy", budget_amount=4000, budget_currency="EUR", budget_scope="per_person", party_size=4))
NEW_BUDGET = ("actually our budget is 5000", trip(budget_amount=5000))


async def test_budget_scope_is_asked_for_a_new_amount(talk):
    state = (await talk(EACH, NEW_BUDGET))[-1]
    assert spec_of(state, "budget_amount", "budget_scope") == (1000, "per_person")  # nothing saved yet
    assert state["action"] == "clarify"
    assert "5,000 EUR" in state["reply"] and "in total" in state["reply"] and "per person" in state["reply"]


@pytest.mark.parametrize(("answer", "model", "amount", "scope"), [
    ("in total", trip(budget_scope="total"), 5000, "total"),
    ("total", OFF_TOPIC, 5000, "total"),
    ("for all of us", OFF_TOPIC, 5000, "total"),
    ("for the whole group", {"message_type": "greeting"}, 5000, "total"),
    ("per person", trip(budget_scope="per_person"), 5000, "per_person"),
    ("each", OFF_TOPIC, 5000, "per_person"),
    ("not per person, in total", trip(budget_scope="per_person"), 5000, "total"),
    ("the first one", OFF_TOPIC, 5000, "total"),
    ("5000 in total", trip(budget_amount=5000, budget_scope="total"), 5000, "total"),
    ("1200 each", trip(budget_amount=1200, budget_scope="per_person"), 1200, "per_person"),
    ("never mind", {"message_type": "greeting"}, 1000, "per_person"),
])
async def test_budget_scope_answers(talk, answer, model, amount, scope):
    state = (await talk(EACH, NEW_BUDGET, (answer, model)))[-1]
    assert spec_of(state, "budget_amount", "budget_scope") == (amount, scope)
    assert state["action"] == "ask"  # on to the dates


async def test_budget_scope_question_stays_open(talk):
    dates = ("from June 10 to June 14, 2 rooms with 2 adults each", trip(
        start_date="2027-06-10", end_date="2027-06-14", rooms=[{"count": 2, "adults": 2}]))
    states = await talk(EACH, NEW_BUDGET, dates, ("yes", YES), ("in total", trip(budget_scope="total")))
    assert states[2]["action"] == states[3]["action"] == "clarify"
    assert spec_of(states[2], "num_days", "budget_amount") == (5, 1000)  # "each" was about the rooms
    assert spec_of(states[4], "budget_amount", "budget_scope") == (5000, "total")
    assert "budget amount 1,000 per person -> 5,000 in total" in states[4]["reply"]


async def test_budget_answer_is_not_taken_as_the_hotel_budget(talk):
    # the summary before had asked for the accommodation budget too
    paris = (PARIS.replace("2000 EUR total", "2000 EUR each"),
             trip(**{**PARIS_TRIP["updates"], "budget_scope": "per_person"}))
    state = (await talk(paris, NEW_BUDGET, ("5000 in total", trip(budget_amount=5000, budget_scope="total"))))[-1]
    assert spec_of(state, "budget_amount", "budget_scope", "accommodation_budget_amount") == (5000, "total", None)


async def test_budget_scope_after_a_new_currency_is_asked_too(talk):
    states = await talk(EACH, ("change my currency to USD", trip(budget_currency="USD")),
                        ("1200", trip(budget_amount=1200)), ("per person", trip(budget_scope="per_person")))
    assert states[2]["action"] == "clarify"
    assert spec_of(states[3], "budget_amount", "budget_currency", "budget_scope") == (1200, "USD", "per_person")


@pytest.mark.parametrize(("message", "answer", "amount", "scope"), [
    ("make it 1200 each", trip(budget_amount=1200, budget_scope="per_person"), 1200, "per_person"),
    ("make it 1200 each", trip(budget_amount=1200), 1200, "per_person"),  # the model missed "each"
    ("our budget is 5000 in total", trip(budget_amount=5000, budget_scope="total"), 5000, "total"),
    ("our budget is 5000 in total", trip(budget_amount=5000), 5000, "total"),
    ("yes, 1000", trip(budget_amount=1000), 1000, "per_person"),  # the same amount again
])
async def test_budget_with_a_clear_scope_is_not_questioned(talk, message, answer, amount, scope):
    state = (await talk(EACH, (message, answer)))[-1]
    assert spec_of(state, "budget_amount", "budget_scope") == (amount, scope)
    assert state["action"] == "ask"


async def test_budget_after_a_total_is_not_questioned(talk):
    state = (await talk((PARIS, PARIS_TRIP), ("make it 3000", trip(budget_amount=3000))))[-1]
    assert spec_of(state, "budget_amount", "budget_scope") == (3000, "total")
    assert state["action"] == "confirm"


async def test_budget_scope_said_before_the_first_amount_counts(talk):
    state = (await talk(("the budget is per person", trip(budget_scope="per_person")),
                        ("1000 EUR", trip(budget_amount=1000, budget_currency="EUR"))))[-1]
    assert spec_of(state, "budget_amount", "budget_scope") == (1000, "per_person")


# --- 7. A new month for a trip that has a start date ------------------------------------------------


UNCLEAR_START = {"message_type": "trip_info", "unclear": ["start_date"]}


@pytest.mark.parametrize(("message", "answer", "month"), [
    ("Let's go in July instead", {**trip(start_date="2027-07-01"), "unclear": ["start_date"]}, "July 2027"),
    ("actually July", trip(start_date="2027-07-15"), "July 2027"),
    ("change it to July", UNCLEAR_START, "July 2027"),
    ("next month instead", UNCLEAR_START, "January 2027"),
    ("move it from June to July", UNCLEAR_START, "July 2027"),
])
async def test_new_month_asks_for_the_day(talk, message, answer, month):
    states = await talk((PARIS, PARIS_TRIP), ("yes", YES), (message, answer),
                        ("the 10th", trip(start_date="2027-06-10")))
    assert spec_of(states[2], "start_date", "num_days") == (None, 5)  # the old day is gone, the rest is kept
    assert states[2]["confirmed"] is False
    assert month in states[2]["reply"] and states[2]["reply"].endswith("?")
    assert states[2]["fields"] == ["start_date"]
    assert states[3]["spec"]["start_date"] == ("2027-01-10" if "January" in month else "2027-07-10")
    assert states[3]["action"] == "confirm"


@pytest.mark.parametrize(("message", "answer"), [
    ("June is perfect", UNCLEAR_START),  # the month we have
    ("is July too hot?", {"message_type": "trip_info", "side_question": "Is July too hot?"}),
    ("my birthday is in July", OFF_TOPIC),
    ("I was in Rome in July last year", UNCLEAR_START),
    ("until July 5", trip(end_date="2027-07-05")),
    ("one of us turns 40 in July", {"message_type": "trip_info"}),
])
async def test_new_month_only_when_the_trip_moves(talk, message, answer):
    state = (await talk((PARIS, PARIS_TRIP), (message, answer)))[-1]
    assert spec_of(state, "start_date") == "2027-06-10"


async def test_new_month_with_a_day_is_just_a_new_date(talk):
    state = (await talk((PARIS, PARIS_TRIP), ("July 3 instead", trip(start_date="2027-07-03"))))[-1]
    assert spec_of(state, "start_date") == "2027-07-03"


# --- 8. Known ages are not asked for again after confirming --------------------------------------------


@pytest.fixture
def say(client, fake_llm):
    def send(message, answer):
        fake_llm.answers[message] = answer
        response = client.post("/chat", json={"session_id": "session_bugs", "message": message})
        assert response.status_code == 200
        return response.json()
    return send


def family_trip(people, **extra):
    message = f"Rome, Italy, 10 June 2027, 5 days, {people}, 2000 EUR total"
    return message, trip(region="Rome", country="Italy", start_date="2027-06-10", num_days=5, party_size=4,
                         budget_amount=2000, budget_currency="EUR", **extra)


def test_hotel_question_does_not_ask_for_known_ages(say):
    say(*family_trip("2 adults and 2 kids aged 5 and 7"))
    reply = say("yes", YES)["reply"]
    assert reply.startswith("Trip confirmed. To search for hotels, I still need to know")
    assert "how everyone is split into rooms" in reply and "the age of any child" not in reply
    assert "I have the children's ages (5 and 7)" in reply
    # the same after an unrelated message
    assert "the age of any child" not in say("write me a poem", OFF_TOPIC)["reply"]
    # and when the rooms are all that is missing
    reply = say("800 EUR for the hotel, I am Egyptian", trip(
        accommodation_budget_amount=800, guest_nationality="Egyptian"))["reply"]
    assert "How should everyone be split into hotel rooms?" in reply
    assert "I have the children's ages (5 and 7)" in reply


def test_hotel_question_still_asks_for_unknown_ages(say):
    say(*family_trip("2 adults and 2 kids"))
    assert "(and the age of any child)" in say("yes", YES)["reply"]


# --- Found while reviewing the fixes ----------------------------------------------------------------------


async def test_review_the_form_can_remove_children(talk):
    # exact sentences of frontend/src/tripNote.ts, which are read without the model
    state = (await talk(KIDS, ("one room", trip()), ("Room 1: 2 adults. Room 2: 2 adults.", None)))[-1]
    assert spec_of(state, "rooms") == ONE_DOUBLE * 2 and state["rejected"] == {}
    state = (await talk(KIDS, ("There are 3 travelers. Room 1: 3 adults.", None)))[-1]
    assert spec_of(state, "rooms", "party_size") == ([{"adults": 3, "children_ages": []}], 3)
    assert state["rejected"] == {}


async def test_review_the_form_can_split_children_over_rooms(talk):
    message = "Room 1: 1 adult and a child aged 5. Room 2: 1 adult and a child aged 7."
    state = (await talk(KIDS, (message, None)))[-1]
    assert spec_of(state, "rooms") == [{"adults": 1, "children_ages": [5]}, {"adults": 1, "children_ages": [7]}]


async def test_review_a_question_about_kids_does_not_bring_kids(talk):
    state = (await talk((PARIS, PARIS_TRIP), ("do kids get a discount?", about("Do kids get a discount?")),
                        ("we have no kids, one room", trip())))[-1]
    assert spec_of(state, "party_size", "rooms") == (2, ONE_DOUBLE)


@pytest.mark.parametrize("message", [
    "do kids stay free of charge?", "the hotel has no kids pool", "no kids club needed", "no children's menu needed",
])
async def test_review_these_do_not_mean_no_children(talk, message):
    state = (await talk(KIDS, (message, {"message_type": "trip_info"})))[-1]
    assert spec_of(state, "party_size") == 4
    assert state["children"] is True and state["notes"]["child_ages"] == [5, 7]


async def test_review_kids_who_are_not_coming(talk):
    state = (await talk(KIDS, ("the kids are not coming", trip()), ("one room", trip())))[-1]
    assert spec_of(state, "party_size", "rooms") == (2, ONE_DOUBLE)


@pytest.mark.parametrize(("text", "ages"), [
    ("one kid aged 5, 7 days", [5]), ("kids aged 5 and 7, 10 days", [5, 7]), ("kids aged 5 and 7 and 2 adults", [5, 7]),
    ("kids aged 5 and 7, 10 June", [5, 7]), ("kids aged 5 and 7, one double room", [5, 7]),
    ("the kids are 3, 5 and 9.", [3, 5, 9]), ("kids aged 5 and 7. One room.", [5, 7]),
    ("kids aged 5, 7 and 9 to Rome", [5, 7, 9]), ("a 10-year-old hotel", []),
])
def test_review_other_numbers_are_not_ages(text, ages):
    from agents.grounding import Message, stated_child_ages
    assert stated_child_ages(Message(text)) == ages


async def test_review_ages_said_twice_or_added(talk):
    state = (await talk(KIDS, ("also, the kids are 5 and 7", trip())))[-1]
    assert state["notes"]["child_ages"] == [5, 7]
    state = (await talk(KIDS, ("and another child aged 9", trip())))[-1]
    assert state["notes"]["child_ages"] == [5, 7, 9]


@pytest.mark.parametrize("message", ["one room is not enough", "one more room please"])
async def test_review_not_everyone_in_one_room(talk, message):
    state = (await talk(KIDS, (message, trip())))[-1]
    assert spec_of(state, "rooms") is None


@pytest.mark.parametrize("message", ["Rome on Friday or Saturday", "next Friday or Saturday, Rome", "Rome in a week or two"])
async def test_review_two_days_are_not_a_choice_for_us(talk, message):
    state, = await talk((message, trip(country="Italy", start_date="2026-12-30")))
    assert spec_of(state, "start_date") is None and "start_date" in state["fields"]


async def test_review_a_weekday_about_something_else(talk):
    state = (await talk(("I get paid on Friday, trip to Rome in June", trip(country="Italy", start_date="2027-06-01")),
                        ("the 10th", trip(start_date="2027-01-10"))))
    assert spec_of(state[0], "start_date") is None
    assert spec_of(state[1], "start_date") == "2027-06-10"


async def test_review_an_amount_does_not_pick_the_friday(talk):
    state = (await talk((LISBON, LISBON_TRIP), ("8k EUR", trip(budget_amount=8000, budget_currency="EUR"))))[-1]
    assert spec_of(state, "start_date", "budget_amount") == (None, 8000)
    assert state["action"] == "clarify"


@pytest.mark.parametrize(("answer", "model", "scope"), [
    ("it's 5000 for the group", trip(budget_amount=5000), "total"), ("for all 4 of us", trip(party_size=4), "total"),
    ("for the 4 people", trip(party_size=4), "total"), ("for the whole trip", OFF_TOPIC, "total"),
    ("for the family", OFF_TOPIC, "total"), ("per traveller", OFF_TOPIC, "per_person"),
    ("for one person", OFF_TOPIC, "per_person"), ("5000 for each of us", trip(budget_amount=5000), "per_person"),
])
async def test_review_more_ways_to_answer_the_scope(talk, answer, model, scope):
    state = (await talk(EACH, NEW_BUDGET, (answer, model)))[-1]
    assert spec_of(state, "budget_amount", "budget_scope") == (5000, scope)


@pytest.mark.parametrize("message", [
    "is the change of season nice in Rome?", "would you rather recommend Rome?", "I hear Rome is cheaper, is that true?",
])
async def test_review_questions_with_change_words_change_nothing(talk, message):
    state = (await talk((PARIS, PARIS_TRIP), (message, about(message, region="Rome", country="Italy"))))[-1]
    assert spec_of(state, "region") == "Paris"


@pytest.mark.parametrize("message", ["can we change to Rome?", "is it possible to move the trip to Rome?"])
async def test_review_a_change_put_as_a_question(talk, message):
    state = (await talk((PARIS, PARIS_TRIP), (message, about(message, region="Rome", country="Italy"))))[-1]
    assert spec_of(state, "region") == "Rome"
