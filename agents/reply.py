import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from agents.decide import Decision
from agents.grounding import is_unsure
from agents.merge import AGES_KNOWN, ages_known
from schemas.country import NATIONALITY_ALIASES, normalize_country
from schemas.trip import RoomOccupancy, TripSpec
from schemas.trip import field_label as label


FALLBACK = "Sorry, I didn't catch that. Could you rephrase?"

CONFIRMED = "Great, searching for hotels now..."

STRICT_AFTER = 3


ROOMS_QUESTION = (
    "How should everyone be split into hotel rooms? "
    "For example: 3 rooms with 2 adults each, "
    "or 1 room with 2 adults and children aged 5 and 9."
)


QUESTIONS = {
    "country": "Which country would you like to visit?",

    "region": "Which city or area would you like to stay in?",

    "guest_nationality": (
        "What is your nationality? "
        "For example, Egyptian, British or Indian."
    ),

    "start_date": "What day would you like the trip to start?",

    "num_days": "How many days will the trip be?",

    "budget_amount": "What is your budget for the trip?",

    "accommodation_budget_amount": (
        "How much can you spend on accommodation for the whole stay?"
    ),

    "budget_currency": (
        "Which currency is your budget in? "
        "For example, USD, EUR, EGP, JPY or AED."
    ),

    "party_size": (
        "How many people are travelling, counting children?"
    ),

    "hotel_stars": (
        "How many stars would you like for the hotel (1 to 5)?"
    ),

    "min_review_score": (
        "What is the lowest review score you'd accept (0 to 10)?"
    ),

    "rooms": ROOMS_QUESTION,
}


VAGUE_QUESTIONS = {
    "country": "Which country exactly?",

    "guest_nationality": (
        "Which nationality should I use for the hotel search?"
    ),

    "start_date": "Which exact day? (for example, 10 June)",

    "num_days": "How many days exactly?",

    "budget_amount": (
        "Roughly how much: under 1,000, "
        "1,000 to 2,000, or more?"
    ),

    "budget_currency": (
        "Which currency would you like to use?"
    ),

    "party_size": (
        "Exactly how many people, counting children?"
    ),
}


# the same questions as parts of one sentence, for asking several at once
PHRASES = {
    "country": "where you'd like to go",
    "region": "the city you'd like to stay in",
    "start_date": "your start date",
    "num_days": "how many days you'll stay",
    "budget_amount": "your approximate budget",
    "budget_currency": "the currency of your budget",
    "party_size": "the number of travellers",
    "accommodation_budget_amount": "your accommodation budget for the whole stay",
    "rooms": "how everyone is split into rooms (and the age of any child)",
    "guest_nationality": "your nationality",
    "hotel_stars": "how many hotel stars you'd like (1 to 5)",
    "min_review_score": "the lowest review score you'd accept (0 to 10)",
}

VAGUE_PHRASES = {
    "country": "which country exactly",
    "start_date": "which exact day you'd like to start (for example, 10 June)",
    "num_days": "exactly how many days you'll stay",
    "budget_amount": "roughly how much you'd like to spend",
    "party_size": "exactly how many people are going",
}

# two fields that people give in one go
PAIRS = {
    ("start_date", "num_days"): (
        "your travel dates",
        "What are your travel dates? For example, 10 June to 15 June.",
    ),
    ("budget_amount", "budget_currency"): (
        "your approximate budget (with the currency)",
        "What is your approximate budget for the trip, and in which currency?",
    ),
}

# instead of "I can only help with your trip" when they ask for a hotel we can't show yet
TRIPS_ONLY = "I can only help with planning your trip."
HOTELS_LATER = "I only show real hotels with live prices, once your trip is confirmed."

EXAMPLES = {
    "country": "Italy",
    "start_date": "10 June",
    "num_days": "5 days",
    "budget_amount": "1500 EUR",
    "budget_currency": "EUR",
    "party_size": "2 people",
}


STRICT_HINTS = {
    "country": (
        "Please reply with just the country name, like Italy."
    ),

    "guest_nationality": (
        "Please provide your nationality, "
        "for example, 'I am Egyptian' or 'My citizenship is Canada'."
    ),

    "start_date": (
        "Please reply with a date, like 10 June 2027."
    ),

    "budget_currency": (
        "Please provide a three-letter currency code or a specific "
        "currency name, such as JPY or Japanese yen."
    ),

    "rooms": (
        "Please reply like: 2 rooms, 2 adults each."
    ),
}


NUMBER_HINT = "Please reply with just a number, like {example}."


NUMBER_EXAMPLES = {
    "num_days": "7",
    "budget_amount": "1500",
    "accommodation_budget_amount": "800",
    "party_size": "2",
    "hotel_stars": "4",
    "min_review_score": "8",
}


# Build readable nationality names from existing aliases
NATIONALITY_DISPLAY: dict[str, str] = {}

for nationality, code in NATIONALITY_ALIASES.items():
    NATIONALITY_DISPLAY.setdefault(
        code,
        nationality.title()
    )


@dataclass
class Reply:
    text: str
    ask_counts: dict[str, int]


def listed(items: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


def show_number(value: float) -> str:
    return (
        f"{value:,.0f}"
        if float(value).is_integer()
        else f"{value:,.2f}"
    )


def show_date(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


def describe_nationality(code: str) -> str:
    """Convert a nationality code into a readable description."""

    code = code.strip().upper()

    if code in NATIONALITY_DISPLAY:
        return f"{NATIONALITY_DISPLAY[code]} nationality"

    try:
        country = normalize_country(code)

        return f"citizenship: {country}"

    except ValueError:
        return f"nationality: {code}"


def describe_room(room: RoomOccupancy) -> str:
    text = (
        f"{room.adults} "
        f"adult{'s' if room.adults != 1 else ''}"
    )

    ages = room.children_ages

    if ages:
        listed = (
            ", ".join(map(str, ages[:-1]))
            + f" and {ages[-1]}"
            if len(ages) > 1
            else str(ages[0])
        )

        text += (
            f" and {'a child' if len(ages) == 1 else 'children'} "
            f"aged {listed}"
        )

    return text


def describe_rooms(rooms: list[RoomOccupancy]) -> str:
    count = (
        f"{len(rooms)} "
        f"room{'s' if len(rooms) != 1 else ''}"
    )

    texts = [
        describe_room(room)
        for room in rooms
    ]

    if len(set(texts)) == 1:
        return (
            f"{count}, {texts[0]}"
            f"{' each' if len(rooms) > 1 else ''}"
        )

    return f"{count}: {'; '.join(texts)}"


def show_value(value) -> str:
    if (
        isinstance(value, list)
        and value
        and isinstance(value[0], RoomOccupancy)
    ):
        return describe_rooms(value)

    if isinstance(value, date):
        return show_date(value)

    if isinstance(value, (int, float)):
        return show_number(value)

    return str(value).replace("_", " ")


def question(
    name: str,
    times_asked: int,
    vague: bool
) -> str:

    if times_asked > STRICT_AFTER:

        if name in NUMBER_EXAMPLES:
            return NUMBER_HINT.format(
                example=NUMBER_EXAMPLES[name]
            )

        if name in STRICT_HINTS:
            return STRICT_HINTS[name]

    if vague and name in VAGUE_QUESTIONS:
        return VAGUE_QUESTIONS[name]

    return QUESTIONS.get(
        name,
        f"Could you tell me your preferred {label(name)}?"
    )


def ask_for(
    fields: list[str],
    counts: dict[str, int],
    vague: list[str] = (),
    opener: str = "To plan your trip, could you tell me",
    region: str | None = None,
) -> str:
    """One question for everything that is still open."""
    if fields == ["country"] and region:
        return f"Which country is {region} in?"

    if len(fields) == 1:
        return question(fields[0], counts.get(fields[0], 0), fields[0] in vague)

    parts, left = [], list(fields)

    for pair in PAIRS:
        if set(pair) <= set(fields) and not set(pair) & set(vague):
            at = min(left.index(name) for name in pair)
            left = [name for name in left if name not in pair]
            left.insert(at, pair)

    for item in left:
        if isinstance(item, tuple):
            parts.append(PAIRS[item][0])
        elif item == "country" and region:
            parts.append(f"which country {region} is in")
        elif item in vague and item in VAGUE_PHRASES:
            parts.append(VAGUE_PHRASES[item])
        else:
            parts.append(PHRASES.get(item, f"your preferred {label(item)}"))

    if "budget_amount" in vague and {"budget_amount", "budget_currency"} <= set(left):
        parts.remove(PHRASES["budget_currency"])
        parts[parts.index(VAGUE_PHRASES["budget_amount"])] += " (with the currency)"

    if len(left) == 1:
        text = PAIRS[left[0]][1]
    else:
        text = f"{opener} {listed(parts)}?"

    # they keep missing the question, so show what an answer looks like
    if max(counts.get(name, 0) for name in fields) > STRICT_AFTER:
        shown = [
            EXAMPLES[name] for name in fields
            if name in EXAMPLES and not (name == "budget_currency" and "budget_amount" in fields)
        ]
        if shown:
            text += f" You can answer in one line, like: {', '.join(shown)}."

    return text


def hotel_question(
    fields: list[str], country: str | None, first: bool = True, child_ages: Sequence[int] = ()
) -> str:
    """Ask a confirmed trip for everything the hotel search still needs."""
    confirmed = "Trip confirmed. " if first else ""
    known = f" {ages_known(child_ages)}." if child_ages and "rooms" in fields else ""

    if len(fields) == 1:
        text = (
            f"Which city in {country} would you like to stay in?"
            if fields[0] == "region"
            else QUESTIONS[fields[0]]
        )
        return f"{confirmed}Before I search for hotels: {text}{known}"

    phrases = [PHRASES[f].split(" (")[0] if f == "rooms" and known else PHRASES[f] for f in fields]

    return (
        f"{confirmed}To search for hotels, I still need to know {listed(phrases)}.{known} "
        "You can send it all in one message."
    )


def itinerary_line(message: str) -> str | None:
    if not re.search(r"\bitinerary\b|\bday[- ]by[- ]day\b|\bdaily plan\b", message.lower()):
        return None

    return (
        "The day-by-day itinerary is built on the Itinerary page, from your interests, "
        "once the trip is confirmed and you have picked a hotel."
    )


def confirmed_lead(
    before: TripSpec,
    after: TripSpec,
    user_message: str,
    side_answer: str | None = None,
) -> str:
    """What to say before the hotels of a confirmed trip: answers, and what was just added."""
    old, new = describe(before), describe(after)
    added = [text for name, text in new.items() if name not in old]

    return " ".join(filter(None, [
        greeting_line(user_message),
        side_answer,
        itinerary_line(user_message),
        f"Noted: {'; '.join(added)}." if added else None,
    ]))


def greeting_line(message: str) -> str | None:
    words = set(
        re.findall(r"[a-z]+", message.lower())
    )

    if (
        words & {"hi", "hello", "hey", "hiya"}
        or re.search(
            r"\bgood (morning|afternoon|evening)\b",
            message.lower()
        )
    ):
        return "Hello!"

    if words & {"thanks", "thank", "thx", "ty"}:
        return "You're welcome!"

    return None


def scope_words(spec: TripSpec) -> str:
    return "per person" if spec.budget_scope == "per_person" else "in total"


def change_note(
    before: TripSpec,
    after: TripSpec
) -> str | None:

    changes = []

    for name in QUESTIONS:
        old = getattr(before, name)
        new = getattr(after, name)

        if (
            name in ("hotel_stars", "min_review_score")
            and old is not None
            and new is None
        ):
            changes.append(f"{label(name)} {show_value(old)} -> any")

        if (
            old is not None
            and new is not None
            and old != new
        ):
            if name == "guest_nationality":
                changes.append(
                    f"{describe_nationality(old)} "
                    f"-> {describe_nationality(new)}"
                )

            elif name == "budget_amount" and before.budget_scope != after.budget_scope:
                changes.append(
                    f"{label(name)} "
                    f"{show_value(old)} {scope_words(before)} -> {show_value(new)} {scope_words(after)}"
                )

            else:
                changes.append(
                    f"{label(name)} "
                    f"{show_value(old)} -> {show_value(new)}"
                )

    return (
        f"Updated: {', '.join(changes)}."
        if changes
        else None
    )


def describe(spec: TripSpec) -> dict[str, str]:
    """Every known detail in words."""
    assumed = " (assumed from your last trip)"

    def mark(text: str, name: str) -> str:
        return (
            text + assumed
            if name in spec.from_memory
            else text
        )

    parts = {}

    # Destination
    if spec.country:
        parts["country"] = (
            f"{spec.country} ({spec.region})"
            if spec.region
            else spec.country
        )

    # Guest nationality
    if spec.guest_nationality:
        parts["guest_nationality"] = (
            mark(
                describe_nationality(
                    spec.guest_nationality
                ),
                "guest_nationality"
            )
        )

    # Trip duration and start date
    if spec.num_days:
        days = (
            f"{spec.num_days} "
            f"day{'s' if spec.num_days != 1 else ''}"
        )

        parts["num_days"] = (
            f"{days} from {show_date(spec.start_date)}"
            if spec.start_date
            else days
        )

    # Total trip budget
    if spec.budget_amount:
        parts["budget_amount"] = (
            (
                f"{show_number(spec.budget_amount)} "
                f"{spec.budget_currency or ''} "
                f"{scope_words(spec)}"
            ).replace("  ", " ")
        )

    # Accommodation budget
    if spec.accommodation_budget_amount is not None:
        hotel_budget = show_number(
            spec.accommodation_budget_amount
        )

        currency = spec.budget_currency or ""

        parts["accommodation_budget_amount"] = (
            f"{hotel_budget} {currency} "
            f"{'per person ' if spec.accommodation_budget_scope == 'per_person' else ''}"
            "for accommodation"
            .replace("  ", " ")
            .strip()
        )

    # Number of travellers
    if spec.party_size:
        parts["party_size"] = (
            f"{spec.party_size} "
            f"traveller{'s' if spec.party_size != 1 else ''}"
        )

    # Room configuration
    if spec.rooms:
        parts["rooms"] = (
            describe_rooms(spec.rooms)
        )

    # Hotel star preferences
    if spec.hotel_stars:
        parts["hotel_stars"] = (
            mark(
                f"{spec.hotel_stars}-star hotels",
                "hotel_stars"
            )
        )

    # Minimum guest review score
    if spec.min_review_score is not None:
        parts["min_review_score"] = (
            mark(
                f"reviews {spec.min_review_score:g}+",
                "min_review_score"
            )
        )

    # Traveller interests
    if spec.interests:
        parts["interests"] = (
            mark(
                f"interests: {', '.join(spec.interests)}",
                "interests"
            )
        )

    return parts


def summary(spec: TripSpec) -> str:
    # The frontend shows its confirm button for a reply with this start and this end.
    missing = spec.missing_for_hotels()

    # optional, so it never stands in the way of confirming
    hint = (
        f"(To find hotels I'll also need to know {listed([PHRASES[f].split(' (')[0] for f in missing])}. "
        "You can add that now or after confirming.) "
        if missing
        else ""
    )

    return (
        f"Here is what I have: "
        f"{' | '.join(describe(spec).values())}. {hint}Is this right?"
    )


def build_reply(
    decision: Decision,
    before: TripSpec,
    message_type: str,
    ask_counts: dict[str, int],
    unclear: list[str] = (),
    side_answer: str | None = None,
    user_message: str = "",
    count_asks: bool = True,
) -> Reply:

    if decision.action == "confirmed":
        return Reply(CONFIRMED, {})

    asked = (
        decision.fields
        if decision.action in ("ask", "redirect")
        else []
    )

    # Counts are for consecutive questions
    counts = {
        name: ask_counts.get(name, 0) + count_asks
        for name in asked
    }

    learned = decision.spec != before
    parts = []

    greeting = greeting_line(user_message)

    if greeting:
        parts.append(greeting)

    if side_answer:
        parts.append(side_answer)

    note = change_note(before, decision.spec)

    if note:
        parts.append(note)

    parts.extend(decision.rejected.values())

    plan_line = itinerary_line(user_message)

    if plan_line:
        parts.append(plan_line)

    opener = "To plan your trip, could you tell me"

    if decision.action == "redirect":
        opener = "Could you tell me"

    elif learned and not parts and decision.action == "ask":
        opener = (
            "Thanks! Could you also tell me"
            if any(getattr(before, name) is not None for name in EXAMPLES)
            else f"Sure! {opener}"
        )

    # that note already asks who sleeps where, and asking for the ages again would contradict it
    if decision.rejected.get("rooms", "").startswith(AGES_KNOWN):
        asked = [name for name in asked if name != "rooms"]

    # what was wrong with a detail is said already, such as "Moving the trip to July 2027."
    unclear = [name for name in unclear if name not in decision.rejected]

    questions = [ask_for(asked, counts, unclear, opener, decision.spec.region)] if asked else []

    if decision.action == "redirect":

        if message_type == "non_english":
            parts.append(
                "For now I can only chat in English."
            )

        elif re.search(r"\b(?:hotels?|accommodation|hostels?|resorts?)\b", user_message.lower()):
            parts.append(HOTELS_LATER)

        else:
            parts.append(
                "I can only help with planning your trip."
            )

        parts.extend(questions)

        # a side remark must not hide the confirmation we were waiting for
        if decision.awaiting_confirmation and not questions:
            parts.append(summary(decision.spec))

    elif decision.action == "clarify":
        parts.extend(decision.conflicts)
        parts.append("Which one is right?")

    elif decision.action == "ask_change":
        parts.append("What would you like to change?")

    elif decision.action == "ask":
        if is_unsure(user_message):
            parts.append("No problem, a rough idea is fine and you can change it later.")

        parts.extend(questions)

    else:
        parts.append(
            summary(decision.spec)
        )

    return Reply(
        " ".join(parts),
        counts
    )