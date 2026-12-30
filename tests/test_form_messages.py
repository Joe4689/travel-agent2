"""The details form in the frontend sends its values as a chat message.

These tests check that our rules accept its wording, so no value is dropped as "not said".
frontend/src/tripNote.test.ts checks that the form still writes these exact messages.
"""

import json
from datetime import date
from pathlib import Path

import pycountry
import pytest

from agents.form_note import form_note
from agents.grounding import tidy_extraction
from agents.merge import merge
from schemas.trip import ALLOWED_CURRENCIES, Extraction, TripSpec

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 11, 21)
CASES = json.loads((ROOT / "tests/golden/form_messages.json").read_text("utf-8"))
OPTIONS = json.loads((ROOT / "frontend/src/options.json").read_text("utf-8"))


def send(message: str, extraction: dict, trip: dict | None = None):
    found = tidy_extraction(Extraction(**extraction), message)
    result = merge(TripSpec(**(trip or {})), found, message, TODAY)
    assert (result.rejected, result.conflicts, result.dropped) == ({}, [], [])
    return result.spec


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_every_value_from_the_form_is_saved(case):
    saved = send(case["message"], case["extraction"], case["trip"]).model_dump(mode="json")
    assert {name: saved[name] for name in case["saved"]} == case["saved"]


def test_the_form_offers_what_the_backend_accepts():
    assert OPTIONS["currencies"] == list(ALLOWED_CURRENCIES)
    assert OPTIONS["nationalities"] == sorted(country.alpha_2 for country in pycountry.countries)


def test_every_offered_currency_and_nationality_is_understood():
    for code in OPTIONS["currencies"]:
        amount = {"budget_amount": 2000, "budget_currency": code, "budget_scope": "total"}
        trip = send(f"My trip budget is 2000 {code} in total.", {"message_type": "trip_info", "updates": amount})
        assert (trip.budget_amount, trip.budget_currency) == (2000, code)
    for code in OPTIONS["nationalities"]:
        trip = send(f"My nationality is {code}.", {"message_type": "trip_info", "updates": {"guest_nationality": code}})
        assert trip.guest_nationality == code


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_form_without_model(case):
    found = form_note(case["message"])
    assert found is not None
    saved = send(case["message"], found.model_dump(), case["trip"]).model_dump(mode="json")
    assert {key: saved[key] for key in case["saved"]} == case["saved"]
