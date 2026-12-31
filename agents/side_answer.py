import logging
import re

from pydantic import BaseModel, ValidationError

from agents.extract import StructuredLLM
from agents.reply import HOTELS_LATER, TRIPS_ONLY
from core.exceptions import LLMClientError
from schemas.trip import TripSpec

logger = logging.getLogger(__name__)

SYSTEM = (
    "You are a travel assistant helping someone plan a trip. Answer their question in one "
    "or two short sentences of plain English. Never mention prices, costs or amounts of "
    "money; live prices are checked later. Don't offer to look anything up or do anything "
    "else. Never name a specific hotel; real hotels come from a live search. If they ask where "
    "to go, suggest two or three places that fit what they said. Never send them to other "
    "websites. Write only the answer, speaking to them as \"you\", never your thinking. If you're not sure, say so briefly. If the question has nothing to do with "
    "travel, answer only: OFF TOPIC"
)
SAFE_FALLBACK = "I'll check live prices and details when I build your plan."
NO_PRICES = "I don't guess prices. You'll see live hotel prices once your trip is confirmed."
MAX_CHARS = 400
MAX_TOKENS = 200  # without a cap the model can ramble until the request times out

PRICE = re.compile(
    r"[$€£]|\b(eur|usd|egp|gbp|euros?|dollars?|pounds?|bucks)\b",
    re.IGNORECASE,
)


# "Hotel Artemide", "The Ritz-Carlton Hotel": the model would be making it up
HOTEL_NAME = re.compile(
    r"\bHotel (?!in\b|and\b)[A-Z]\w+|\b(?!The |A )[A-Z][\w'’-]+ (?:Hotel|Resort|Inn|Suites|Hostel)\b"
)


class SideAnswer(BaseModel):
    answer: str


# asking for JSON stops the thinking model from writing out its reasoning
SCHEMA = SideAnswer.model_json_schema()


def first_sentences(text: str, count: int = 2) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = sentences[:count]
    # drop a half sentence left by the token limit, unless it's all we have
    if len(kept) > 1 and not kept[-1].endswith((".", "!", "?")):
        kept = kept[:-1]
    return " ".join(kept)


def safe(answer: str) -> str | None:
    answer = first_sentences(answer)
    if not answer:
        return None
    if re.search(r"off topic|nothing to do with travel", answer, re.IGNORECASE):
        return TRIPS_ONLY
    kept = [s for s in re.split(r"(?<=[.!?])\s+", answer) if not OTHER_SITES.search(s)]
    if not kept:
        return SAFE_FALLBACK
    answer = " ".join(kept)
    if PRICE.search(answer) or len(answer) > MAX_CHARS:
        return SAFE_FALLBACK
    if HOTEL_NAME.search(answer):
        return HOTELS_LATER
    return answer


def read_answer(raw: str) -> str | None:
    try:
        return SideAnswer.model_validate_json(raw).answer
    except ValidationError:
        # cut off by the token limit: keep what was written so far
        match = re.search(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)', raw)
        return match.group(1).replace('\\"', '"') if match else None


ASKS_PRICE = re.compile(r"\b(?:how much|prices?|costs?|rates?)\b", re.IGNORECASE)


ASKS_FOR_HOTEL = re.compile(
    r"\b(?:recommend|suggest|best|good|nice|cheap|which|any|find|book|example)\b.*"
    r"\b(?:hotels?|hostels?|resorts?|accommodation|places? to stay)\b",
    re.IGNORECASE,
)

# the model likes to send people elsewhere for hotels and prices
OTHER_SITES = re.compile(
    r"\b(?:web ?sites?|(?:booking|travel|review) (?:sites?|platforms?|apps?)|booking\.com|expedia|airbnb|tripadvisor)\b",
    re.IGNORECASE,
)


def known_trip(spec: TripSpec | None) -> str:
    if spec is None:
        return ""
    known = spec.model_dump(
        mode="json", exclude_none=True, exclude_defaults=True,
        include={"country", "region", "start_date", "num_days", "party_size", "interests"},
    )
    return "; ".join(f"{name.replace('_', ' ')}: {value}" for name, value in known.items())


def own_question(question: str, message: str) -> str:
    """The question as the model rewrote it, or the message itself if the model added something."""
    said = message.lower()
    added = [w for w in re.findall(r"[^\W\d_]{4,}", question.lower()) if w[:4] not in said]
    return message[:300] if added and set(added) - {"what", "there", "good", "does", "have"} else question


# "I need to check if the user is asking about Rome": the model's notes to itself
THINKING = re.compile(
    r"\bthe (?:user|travell?er)(?:'s)?\b|^(?:okay, |so, |hmm, )?(?:i need to|let me|let's see|first, i)\b", re.IGNORECASE
)


async def write_answer(llm: StructuredLLM, messages: list[dict[str, str]]) -> str | None:
    """The model's answer, asked a second time when it wrote down its thinking instead."""
    for _ in range(2):
        answer = read_answer(await llm.chat_structured(messages, SCHEMA, max_tokens=MAX_TOKENS))
        if not answer or not THINKING.search(answer):
            return answer
        messages = [*messages, {
            "role": "system", "content": "Write only the final answer, speaking to the traveller as \"you\"."}]
    return None


async def answer_side_question(
    llm: StructuredLLM, question: str, spec: TripSpec | None = None, earlier: str | None = None,
    about_me: str | None = None,
) -> str | None:
    """`earlier` is the traveller's previous message: "somewhere in Europe" may be only there."""
    if ASKS_PRICE.search(question):
        return NO_PRICES
    if ASKS_FOR_HOTEL.search(question):
        return HOTELS_LATER

    # the question and the trip go in as user messages, never into the system prompt
    messages = [{"role": "system", "content": SYSTEM}]
    trip = known_trip(spec)
    context = [f"My trip so far - {trip}"] if trip else []
    if about_me:
        context.append(f"My tastes, for your suggestions - {about_me}")
    if earlier:
        context.append(f"I said before: {earlier[:300]}")
    if spec is not None and (place := spec.region or spec.country):
        context.append(f"My next question is about {place}, also when I say \"there\".")
    if context:
        messages.append({"role": "user", "content": "\n".join(context)})
    messages.append({"role": "user", "content": question})
    try:
        answer = await write_answer(llm, messages)
    except LLMClientError as exc:
        logger.warning("side answer failed: %s", exc)
        return None
    return safe(answer) if answer else None
