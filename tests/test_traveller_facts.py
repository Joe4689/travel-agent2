"""Food and pace, in the words that people really type."""

import pytest

from agents.traveller_facts import traveller_facts
from services.memory import TravelPreferences


@pytest.mark.parametrize(
    ("message", "diets", "cuisines", "pace"),
    [
        ("im vegetarian", ["vegetarian"], [], None),
        ("btw im vegeterian", ["vegetarian"], [], None),
        ("we r both vegitarian and we only eat halal food", ["vegetarian", "halal"], [], None),
        ("i dont eat meat", ["vegetarian"], [], None),
        ("halal food pls", ["halal"], [], None),
        ("I have celiac", ["gluten-free"], [], None),
        ("i love italian food", [], ["italian"], None),
        ("I like sushi and pizza", [], ["sushi", "pizza"], None),
        ("my favourite food is thai food", [], ["thai"], None),
        ("we really like indian and mexican restaurants", [], ["indian", "mexican"], None),
        ("we want a relaxed trip", [], [], "relaxed"),
        ("i hate rushing", [], [], "relaxed"),
        ("nothing too crazy, not too busy", [], [], "relaxed"),
        ("i want to see as much as possible", [], [], "packed"),
        ("btw im vegeterian and my wife loves museums", ["vegetarian"], [], None),
        ("my wife is vegan but i eat halal", ["halal"], [], None),
        ("my wife and i are vegetarian", ["vegetarian"], [], None),
        # not about the traveller, or not a fact
        ("vegan food for my wife", [], [], None),
        ("my wife and kids are vegetarian", [], [], None),
        ("is the food halal there?", [], [], None),
        ("are there vegan restaurants in rome?", [], [], None),
        ("my wife is vegetarian", [], [], None),
        ("i love italian museums", [], [], None),
        ("i dont like sushi", [], [], None),
        ("I want to go to an italian beach", [], [], None),
        ("im japanese", [], [], None),
        ("7 days in Italy from June 10 for 2 people, 1500 euros, 4-star hotels", [], [], None),
    ],
)
def test_facts(message, diets, cuisines, pace):
    facts = traveller_facts(message)
    assert (facts.diets, facts.cuisines, facts.pace) == (diets, cuisines, pace)
    assert facts.no_diets == []


def test_a_diet_can_end():
    facts = traveller_facts("im not vegetarian anymore")
    assert (facts.diets, facts.no_diets) == ([], ["vegetarian"])
    assert facts.changes(TravelPreferences(diets=["vegetarian", "halal"])) == {"diets": ["halal"]}


def test_new_facts_are_added_to_the_old_ones():
    saved = TravelPreferences(diets=["halal"], cuisines=["thai"], pace="packed")
    assert traveller_facts("i love sushi, relaxed trip pls").changes(saved) == {
        "cuisines": ["thai", "sushi"], "pace": "relaxed"}
