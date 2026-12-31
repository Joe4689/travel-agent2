"""Talking about Long-Term Memory.

The model understands questions about it and answers from what is saved. Turning it on and deleting
everything are orders, so Python reads those: a misread message must never delete anything.
"""

import logging
import re
from typing import Literal

from agents.extract import StructuredLLM
from agents.reply import describe, listed, show_date
from agents.side_answer import MAX_CHARS, first_sentences, write_answer
from agents.traveller_facts import CUISINES, DIETS, _about_the_traveller, traveller_facts
from core.exceptions import LLMClientError
from core.metrics import MEMORY
from schemas.trip import TripSpec
from services.memory import PastTrip, TravelPreferences, trip_preferences

logger = logging.getLogger(__name__)

Command = Literal["remember", "forget"]

_THINGS = r"(?:data|info|information|details|preferences|history|trips|memory|stuff|things)"
_MINE = rf"(?:me|(?:all )?(?:of )?my (?:saved |personal |travel )?{_THINGS})"

# whole messages only, so "forget the beach, we want museums" stays normal chat
COMMANDS: dict[Command, re.Pattern] = {
    "forget": re.compile(
        rf"(?:forget|delete|erase|clear|remove) (?:{_MINE}|everything(?: (?:about me|you know(?: about me)?))?)"
        rf"|stop (?:remembering|saving)(?: {_MINE})?"
        rf"|(?:don't|dont|do not) (?:remember|save|keep|store) (?:{_MINE}|anything(?: about me)?)"
    ),
    "remember": re.compile(
        rf"(?:start |you can )?(?:remember|save|keep)(?:ing)? {_MINE}(?: again)?(?: for (?:next time|later|my next trip))?"
    ),
}
_POLITE_START = re.compile(r"^(?:(?:yes|ok|okay|hi+|he+y+|hello+|so|please|pls|plz|can you|could you|just|and)\s+)+")
_POLITE_END = re.compile(r"(?:\s+(?:please|pls|plz|now|thanks|then))+$")

UNAVAILABLE = "I can't use saved preferences right now, so I only know what's in this chat."
FORGOTTEN = "Done. I deleted everything I remembered about you, and I won't remember anything new."
NOTICE = 'I\'ll remember your preferences and this trip for next time. Don\'t want that? Just say "forget my data".'
IS_OFF = 'I don\'t remember anything about you, as you asked. To change that, say "remember my preferences".'
NOTHING_YET = "I don't know anything about you yet. Tell me what you like, and I'll remember it for your next trips."
ASK_TO_FORGET = 'Do you want me to delete everything I remember about you? Say "forget my data" and I\'ll do it.'
HOW_TO_FORGET = 'Say "forget my data" any time to delete it.'


def memory_command(message: str) -> Command | None:
    text = re.sub(r"[^\w' ]", " ", message.lower().replace("’", "'"))
    text = " ".join({"u": "you", "ur": "your"}.get(word, word) for word in text.split())
    text = _POLITE_END.sub("", _POLITE_START.sub("", text))
    for name, pattern in COMMANDS.items():
        if pattern.fullmatch(text):
            return name
    return None


def place(trip: PastTrip) -> str:
    # "rome" is saved as it was typed
    region = trip.region.title() if trip.region and trip.region.islower() else trip.region
    return f"{region}, {trip.country}" if region and region != trip.country else trip.country


def trip_in_words(trip: PastTrip) -> str:
    details = [show_date(trip.start_date)] if trip.start_date else []
    if trip.num_days:
        details.append(f"{trip.num_days} day{'s' if trip.num_days != 1 else ''}")
    return f"{place(trip)} ({', '.join(details)})" if details else place(trip)


def in_words(preferences: TravelPreferences) -> str:
    parts = list(describe(TripSpec(**trip_preferences(preferences))).values())
    food = [*preferences.diets, *preferences.cuisines]
    if food:
        parts.append(f"food: {', '.join(food)}")
    if preferences.pace:
        parts.append(f"{preferences.pace} days")
    if preferences.notes:
        parts.append(f"you told me: {'; '.join(preferences.notes)}")
    if preferences.trips:
        parts.append(f"trips we planned, newest last: {listed([trip_in_words(t) for t in preferences.trips[-5:]])}")
    return " | ".join(parts)


def for_the_model(preferences: TravelPreferences) -> str:
    """The same facts, spelled out: a small model doesn't see that a planned trip is where they were."""
    facts = in_words(preferences.model_copy(update={"trips": []}))
    trips = [trip_in_words(t) for t in preferences.trips[-5:]]
    if not trips:
        return facts
    travelled = [f"the last trip, so the last country and place you were in: {trips[-1]}"]
    if trips[:-1]:
        travelled.append(f"trips before that: {listed(trips[-2::-1])}")
    return " | ".join(filter(None, [facts, *travelled]))


def remember_reply(preferences: TravelPreferences) -> str:
    saved = in_words(preferences)
    if saved:
        return f"Okay, I'll remember this for your next trip: {saved}. {HOW_TO_FORGET}"
    return (
        "Okay. When you confirm a trip, I'll remember where you went and what you like, "
        f"such as your hotel stars, interests and food. {HOW_TO_FORGET}"
    )


def memory_status(preferences: TravelPreferences | None) -> dict:
    """What the model may use to answer; None when memory can't be read."""
    if preferences is None:
        return {"instead": UNAVAILABLE}
    if not preferences.enabled:
        return {"instead": IS_OFF}
    # an earlier trip next to this one confuses a small model, so travel questions only get the tastes
    tastes = in_words(preferences.model_copy(update={"trips": [], "guest_nationality": None}))
    return {"facts": for_the_model(preferences), "tastes": tastes} if not preferences.is_empty() else {"instead": NOTHING_YET}


SYSTEM = (
    "You are a friendly travel assistant. The traveller asks what you remember about them. Answer in one "
    "or two short, natural sentences, speaking to them as \"you\". Answer exactly what they asked, and leave "
    "out facts that they didn't ask about. The trips are where they were or went before, the last one is "
    "their last trip. Their nationality is where they are from. The foods are their favourites. Use only the facts you are given. If the facts don't say it, "
    "tell them you don't know that yet. Never guess or add anything, and don't ask questions."
)
# words that would be made up if the facts don't have them
_CHECKED = re.compile(
    r"\b(?:" + "|".join(sorted({*CUISINES, *DIETS, "museums", "beach", "beaches", "history", "nature", "shopping",
                                "adventure", "relaxed", "packed", "alone", "family"}, key=len, reverse=True)) + r"|\d+)\b"
)


def _names(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"(?<![.!?] )(?<!^)\b[A-Z]\w+", text)}


def is_grounded(answer: str, facts: str, question: str) -> bool:
    """Whether every place, number and taste in the answer comes from the facts or the question."""
    known = set(re.findall(r"\w[\w-]*", f"{facts} {question}".lower()))
    said = set(_CHECKED.findall(answer.lower())) | _names(answer)
    return all(w in known or w.rstrip("s") in known or f"{w}s" in known for w in said - {"i", "i'm", "i've"})


async def answer_about_memory(llm: StructuredLLM, question: str, status: dict) -> str:
    if "instead" in status:
        return status["instead"]

    MEMORY.labels("question").inc()
    facts = status["facts"]
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "Facts about me:\n- " + facts.replace(" | ", "\n- ")},
        {"role": "user", "content": question},
    ]
    try:
        answer = await write_answer(llm, messages)
    except LLMClientError as exc:
        logger.warning("memory answer failed: %s", exc)
        answer = None

    answer = first_sentences(answer or "")
    if answer and len(answer) <= MAX_CHARS and is_grounded(answer, facts, question):
        return answer
    if answer:
        MEMORY.labels("made_up_answer").inc()
    return f"I remember this about you: {facts.replace('the last trip, so the last country and place you were in', 'last trip')}."


def welcome(preferences: dict | None) -> str:
    """For the first answer of a new chat."""
    trips = TravelPreferences(**preferences).trips if preferences else []
    return f"Welcome back! Last time we planned {place(trips[-1])}." if trips else ""


_QUESTION = re.compile(r"(?:am|are|is|was|do|does|did|can|could|should|will|would|what|wat|where|when|which|who|why|how)\b")
_SMALL_WORDS = {"always", "never", "the", "and", "with", "that", "loves", "likes", "hates", "wants", "needs"}


def worth_remembering(notes: list[str], message: str, spec: TripSpec) -> list[str]:
    """The notes that the message really says about the traveller, and that aren't about this trip."""
    said = _about_the_traveller(message.lower().replace("’", "'"))
    trip = {w.lower() for name in (spec.country, spec.region) if name for w in re.findall(r"\w+", name)}
    kept = []

    for note in notes:
        note = " ".join(note.split())[:80]
        words = [w for w in re.findall(r"[^\W\d_]{3,}", note.lower()) if w not in _SMALL_WORDS]
        found = [w for w in words if w[:4] in said]

        if "?" in message or _QUESTION.match(note.lower()) or not words or len(found) < 0.6 * len(words):
            continue
        if re.search(r"\d", note) or trip & set(words):
            continue
        # food and pace have a place of their own
        if traveller_facts(f"i like {note}") or traveller_facts(note):
            continue
        kept.append(note)

    return list(dict.fromkeys(kept))


_NOTED = "Noted, and I'll remember it: "


def with_notes(reply: str, notes: list[str]) -> str:
    said = "; ".join(notes)
    if _NOTED in reply:
        return reply.replace(_NOTED, f"{_NOTED}{said}, ", 1)
    return f"{_NOTED}{said}. {reply}"
