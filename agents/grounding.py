import re
import unicodedata
from collections.abc import Sequence
from datetime import date

from schemas.country import (
    COUNTRY_ALIASES,
    NATIONALITY_ALIASES,
    normalize_country,
    normalize_nationality,
)

from schemas.trip import ALLOWED_CURRENCIES, CURRENCY_WORDS, Conflict, Extraction, RoomRequest


NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "twenty": 20, "thirty": 30,
    "solo": 1, "alone": 1, "couple": 2, "pair": 2, "both": 2,
}


PEOPLE_WORDS = {
    "me", "myself", "wife", "husband", "partner", "girlfriend",
    "boyfriend", "kid", "kids", "child", "children", "son",
    "sons", "daughter", "daughters", "baby", "friend", "friends",
    "family", "adult", "adults", "people", "person", "persons",
    "traveller", "travellers", "traveler", "travelers", "parents",
    "mom", "dad", "mother", "father", "brother", "sister", "group",
}


CHILD_WORDS = {
    "kid", "kids", "child", "children", "childern", "son",
    "sons", "daughter", "daughters", "baby", "babies", "toddler",
    "toddlers", "infant", "infants", "teen", "teens",
    "teenager", "teenagers", "boy", "boys", "girl", "girls",
}


FAMILY_WORDS = {"family", "families"}

_CHILD = rf"(?:{'|'.join(sorted(CHILD_WORDS, key=len, reverse=True))})"

# "no children under 5", "no other kids" and "no kids club" don't say that no children come,
# so only an end or one of these words may follow
NO_CHILDREN = re.compile(
    r"\b(?:no|without|zero|0|(?:don't|do not|dont) (?:have|bring)|haven't got|not (?:bringing|taking|with|any))"
    rf"(?: (?:any|the|our|my|small|young|little))* {_CHILD}\b(?:,? (?:or|and|nor) (?:no )?{_CHILD}\b)*"
    r"(?=\s*(?:$|[.,;:!?)–—-]|(?:with|and|or|in|on|for|at|this|coming|travell?ing|joining|so|just|only|here|but|"
    r"please|one|two|three|\d+|we|to|going|is|are)\b))"
    rf"|(?:\bthe |\bour |\bmy )?\b{_CHILD} (?:are not|aren't|won't be|not) (?:coming|joining|travell?ing)\b"
    r"|\b(?:child|kid)-?free\b"
)

ROOM_WORDS = {"room", "rooms"}


PER_PERSON_PHRASES = (
    "each", "per person", "pp", "a head", "per head", "apiece"
)


PER_NIGHT_PHRASES = ("per night", "a night", "each night", "every night", "nightly", "/night")


ACCOMMODATION_WORDS = ("hotel", "hotels", "accommodation", "lodging")


# in an answer about accommodation, these mean the amount is for the trip after all
WHOLE_TRIP_PHRASES = ("trip", "whole budget", "total budget", "overall budget")

# "raise my budget to 1800" is about the budget we already have, which is the trip's
BUDGET_CHANGE = re.compile(
    r"\b(?:change|increase|raise|update|reduce|lower|decrease|set|adjust|cut|make)\b[^.;!?]{0,20}\bbudget\b"
)


TOTAL_PHRASES = (
    "total", "altogether", "overall", "for all of us", "for everyone"
)


REVIEW_WORDS = (
    "review", "rating", "rated", "score"
)


# "10 days", "7 to 10 days" and "10 people" are not the 10th of a month
NOT_A_DAY = re.compile(
    r"(?<![\w./-])(?:(?P<first>\d+) ?(?:to|or|-|–|—) ?)?(?P<count>\d+)(?: |-)?"
    r"(?:days?|nights?|weeks?|months?|hours?|people|persons?|pax|adults?|kids?|child(?:ren)?|"
    r"travell?ers?|friends?|guests?|rooms?|of us|stars?)\b"
)


INTEREST_WORDS = {
    "history": {
        "history", "historic", "historical", "museum", "museums",
        "ruins", "castle", "castles", "ancient", "heritage",
        "culture", "cultural"
    },
    "food": {
        "food", "foodie", "eat", "eating", "cuisine",
        "restaurant", "restaurants", "dining", "wine"
    },
    "nature": {
        "nature", "hike", "hiking", "mountain", "mountains",
        "park", "parks", "forest", "lake", "lakes",
        "outdoors", "wildlife"
    },
    "shopping": {
        "shopping", "shop", "shops", "mall", "malls",
        "market", "markets", "boutiques"
    },
    "adventure": {
        "adventure", "adventures", "adventurous", "diving",
        "rafting", "climbing", "skydiving", "safari"
    },
    "beaches": {
        "beach", "beaches", "seaside", "coast",
        "island", "islands", "swimming"
    },
}


NOT_MONEY = (
    "stars?|days?|nights?|weeks?|people|persons?|adults?|kids?|children|"
    "travell?ers?|of us|am|pm|th|st|nd|rd"
)


QUESTION_WORDS = {
    "is", "are", "what", "how", "can", "do", "does",
    "should", "when", "where", "which", "why", "will",
    "would", "could"
}


STOP_WORDS = {
    "the", "a", "an", "is", "are", "it", "in", "on",
    "to", "for", "of", "and", "or", "do", "does",
    "can", "what", "how", "there", "this", "that", "with"
}


# Currency codes that can also appear as ordinary English words
AMBIGUOUS_CURRENCY_CODES = {
    "ALL", "TRY", "MAD", "TOP", "PEN", "COP",
    "GEL", "BOB", "BAM", "MOP", "RUB", "SOS",
    "ANG", "ARS", "BBD", "BND", "CAD", "CUP",
    "DOP", "ERN", "KES", "KID", "LAK", "LIT",
    "LOT", "MUR", "NAD", "NIO", "RAN", "RON",
    "SLL", "SOM", "TND", "WON", "ZAR",
}


CURRENCY_CODES = frozenset(ALLOWED_CURRENCIES)


CURRENCY_NAME_PATTERNS = {
    word: re.compile(
        rf"(?<!\w){re.escape(word).replace(chr(92) + ' ', chr(92) + 's+')}(?!\w)",
        re.IGNORECASE
    )
    for word in CURRENCY_WORDS
    if word != "€"
}


class Message:
    def __init__(self, text: str) -> None:
        self.raw = text

        # "1,500" -> "1500", but leave "Rome, Italy" alone
        self.text = re.sub(
            r"(?<=\d),(?=\d{3})",
            "",
            text.lower()
        )

        # "1.500" is 1500 where the comma is the decimal sign; no price has three decimals
        self.text = re.sub(
            r"(?<![\w.])[1-9]\d{0,2}(?:\.\d{3})+(?![\w.]*\d)",
            lambda number: number[0].replace(".", ""),
            self.text
        )

        self.words = set(
            re.findall(r"[\w€£$]+", self.text)
        )

        self.raw_words = re.findall(r"[\w]+", text)

        # the words without "no children", which mentions them only to rule them out
        plain = self.text.replace("’", "'")
        self.people_words = set(re.findall(r"\w+", NO_CHILDREN.sub(" ", plain)))
        self.says_no_children = bool(NO_CHILDREN.search(plain)) and not self.mentions_children()

        self._currencies: set[str] | None = None

    def mentions_children(self) -> bool:
        return bool(self.people_words & CHILD_WORDS)

    def is_question(self) -> bool:
        first = next(
            iter(re.findall(r"\w+", self.text)),
            ""
        )
        # "whats good there", "wat can we do"
        first = re.sub(r"^(what|where|how|who|when)s$", r"\1", "what" if first in ("wat", "wats", "wut") else first)

        return "?" in self.text or first in QUESTION_WORDS

    def has(self, *phrases: str) -> bool:
        return any(
            re.search(
                rf"(?<!\w){re.escape(p)}(?!\w)",
                self.text
            )
            for p in phrases
        )

    def contains(self, *pieces: str) -> bool:
        return any(
            p in self.text
            for p in pieces
        )

    def mentions_amount(self, value: float) -> bool:
        # "4-star" or "10 days" isn't money
        n = int(value) if float(value).is_integer() else value

        for match in re.finditer(
            rf"(?<![\w.]){re.escape(str(n))}(?![\w.])",
            self.text
        ):
            if not re.match(
                rf"\s*-?\s*({NOT_MONEY})\b",
                self.text[match.end():]
            ):
                return True

        # Support amounts directly attached to currency codes
        amount = re.escape(str(n))

        for code in self.mentioned_currencies():
            pattern = (
                rf"(?<![\w.])"
                rf"(?:{code}{amount}|{amount}{code})"
                rf"(?![\w.])"
            )

            if re.search(pattern, self.text, re.IGNORECASE):
                return True

        thousands = f"{value / 1000:g}"

        return self.has(
            f"{thousands}k",
            f"{thousands} k",
            f"{thousands} grand",
            f"{thousands} thousand"
        )

    def mentions_number(self, value: float) -> bool:
        n = int(value) if float(value).is_integer() else value

        if str(n) in self.words or any(
            NUMBER_WORDS.get(w) == n
            for w in self.words
        ):
            return True

        thousands = f"{value / 1000:g}"

        return self.has(
            f"{thousands}k",
            f"{thousands} k",
            f"{thousands} grand",
            f"{thousands} thousand"
        )

    def mentioned_currencies(self) -> set[str]:
        if self._currencies is None:
            self._currencies = detect_currencies(self)

        return self._currencies


# --- Currency detection ------------------------------------------------------


def detect_currencies(msg: Message) -> set[str]:
    currencies = set()

    # Recognize currency names
    for word, pattern in CURRENCY_NAME_PATTERNS.items():
        code = CURRENCY_WORDS[word]

        if code in CURRENCY_CODES and pattern.search(msg.text):
            currencies.add(code)

    # The euro symbol is unambiguous
    if "€" in msg.raw:
        currencies.add("EUR")

    # Recognize three-letter currency codes
    for match in re.finditer(
        r"(?<![A-Za-z_])([A-Za-z]{3})(?![A-Za-z_])",
        msg.raw
    ):
        token = match.group(1)
        code = token.upper()

        if code not in CURRENCY_CODES:
            continue

        if code in AMBIGUOUS_CURRENCY_CODES:
            before = msg.raw[:match.start()]
            after = msg.raw[match.end():]

            # "3000 try" is money, but "4 all adults" and "3 top museums" are not
            amount_before = re.search(
                r"\d(?:[.,]\d+)?(?:[kK])?\s*$",
                before
            ) and (
                token.isupper()
                or re.match(r"\s*(?:$|[^\w\s]|(?:for|per|in|total|each|max|and)\b)", after, re.IGNORECASE)
            )

            amount_after = re.match(
                r"\s*\d[\d,.]*(?:[kK])?(?!\w)",
                after
            )

            explicit_currency = re.search(
                r"\b(?:currency|currency is|currency code|priced in|currency\s+to)"
                r"\s*[:=]?\s*$",
                before,
                re.IGNORECASE
            )

            standalone = (
                msg.raw.strip().strip(".!?").strip() == token
            )

            if amount_before:
                currencies.add(code)

            elif explicit_currency:
                currencies.add(code)

            elif token.isupper() and standalone:
                currencies.add(code)

            elif token.isupper() and amount_after:
                if not re.match(
                    rf"\s*\d[\d,.]*\s*-?\s*({NOT_MONEY})\b",
                    after,
                    re.IGNORECASE
                ):
                    currencies.add(code)

            continue

        currencies.add(code)

    return currencies


# --- Guest nationality detection ---------------------------------------------


_NATIONALITY_WORDS = "|".join(
    re.escape(name)
    for name in sorted(
        NATIONALITY_ALIASES,
        key=len,
        reverse=True
    )
)


_SELF_DESCRIPTION = re.compile(
    rf"\b(?:i am|i'm|we are|we're) "
    rf"(?:an? )?({_NATIONALITY_WORDS})"
    r"(?=$|[.,;!]| (?:citizens?|nationals?|passport holders?|"
    r"and|n|but|visiting|travell?ing|going|planning|from|living|"
    r"btw|by the way|so|because|cause|cuz|we|i|i'm|tho|though|too|lol)\b)",
    re.IGNORECASE,
)


_CITIZENSHIP = re.compile(
    r"(?:(?:^|\bmy |\bour |^guest )"
    r"(?:nationality|citizenship|country of citizenship)"
    r"(?: is | are | *[:=])"
    r"|\b(?:i am|i'm) a citizen of "
    r"|\b(?:we are|we're) citizens of )"
    r" *(?P<name>.+?)"
    r"(?=$|[,;!]|\.(?: |$)| "
    r"(?:and|but|visiting|travell?ing|going|planning|living)\b)",
    re.IGNORECASE,
)


def _with_apostrophes(text: str) -> str:
    """"im egyptian" and "we r egyptian", as most people type them."""
    text = re.sub(r"\bim (?=\w)", "i'm ", text.replace("’", "'"), flags=re.IGNORECASE)
    return re.sub(r"\bwe r\b", "we are", text, flags=re.IGNORECASE)


def answered_nationality(msg: Message) -> str | None:
    """The nationality in an answer to our question, such as "800 EUR, one room, Egyptian"."""
    codes = set()

    for part in re.split(r"[,;.!\n]+| and ", _with_apostrophes(msg.raw)):
        name = re.sub(
            r"^(?:(?:i am|i'm|we are|we're|it's|from|an?|my nationality is|nationality:?) )+",
            "",
            " ".join(part.split()).casefold(),
        )

        if name in NATIONALITY_ALIASES:
            codes.add(NATIONALITY_ALIASES[name])

        elif len(name) > 3:
            try:
                codes.add(normalize_nationality(name))
            except ValueError:
                continue

    return codes.pop() if len(codes) == 1 else None


_FOOD = re.compile(rf"\b(?:{'|'.join(sorted(INTEREST_WORDS['food']))}|cuisines|sushi)\b", re.IGNORECASE)


def _listed_nationality(text: str, destination_known: bool) -> str | None:
    """The nationality in "Rome, 4 adults, 4000 EUR, Egyptian", as a detail of its own.

    Without a destination, "Egyptian" could be about where to go, unless "nationality" follows.
    """
    # "Italian, French and sushi restaurants" lists something else
    if "?" in text or len(re.findall(rf"\b(?:{_NATIONALITY_WORDS})\b", text, re.IGNORECASE)) != 1:
        return None

    before = ""

    for part in re.split(r"[,;]|[.!](?: |$)", text):
        name, said_so = re.subn(r" (?:nationality|citizens?|nationals?|passports?)$", "", part.strip().casefold())

        if name in NATIONALITY_ALIASES:
            certain = said_so or (destination_known and not _FOOD.search(before))
            return NATIONALITY_ALIASES[name] if certain else None

        before = part

    return None


def nationality_mentioned(
    value: str, msg: Message, asked: bool = False, destination_known: bool = False
) -> bool:
    """Match a stated nationality independently of destination and currency."""

    try:
        expected = normalize_nationality(value)

    except ValueError:
        return False

    if asked and answered_nationality(msg) == expected:
        return True

    text = " ".join(
        _with_apostrophes(msg.raw).split()
    )

    if not text:
        return False

    # Avoid hypothetical nationality statements
    if re.search(
        r"\b(?:if|suppose|imagine|pretend)\b",
        text,
        re.IGNORECASE
    ):
        return False

    # A standalone nationality can be a short answer
    answer = text.rstrip(".!").casefold()

    if answer in NATIONALITY_ALIASES:
        return NATIONALITY_ALIASES[answer] == expected

    if _listed_nationality(text, destination_known) == expected:
        return True

    # Avoid choosing between multiple nationalities
    if re.search(
        rf"\b(?:and|or) (?:{_NATIONALITY_WORDS})(?:$|[.,;!])",
        text,
        re.IGNORECASE
    ):
        return False

    codes = set()

    for clause in re.split(r"(?<=[.!?]) +", text):

        if "?" in clause:
            continue

        for match in _SELF_DESCRIPTION.finditer(clause):
            nationality = match.group(1).casefold()

            codes.add(
                NATIONALITY_ALIASES[nationality]
            )

        for match in _CITIZENSHIP.finditer(clause):
            name = match.group("name").strip()

            if len(name) <= 3 and not name.isupper():
                continue

            try:
                codes.add(
                    normalize_nationality(name)
                )

            except ValueError:
                continue

    return codes == {expected}


# --- Destination country detection -------------------------------------------


def _plain_words(text: str) -> str:
    """The words in small letters and without accents: "Côte d'Ivoire" -> " cote d ivoire "."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return f" {' '.join(re.findall(r'[^\W_]+', text.lower()))} "


def _country_mentioned(country: str, msg: Message) -> bool:
    # names of any length, such as "Saint Vincent and the Grenadines"
    if _plain_words(country) in _plain_words(msg.raw):
        return True

    words = msg.raw_words

    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            chunk = " ".join(words[i:i + size])

            # Codes only in capitals to avoid ordinary English words
            if (
                chunk.lower() not in COUNTRY_ALIASES
                and len(chunk) <= 3
                and not chunk.isupper()
            ):
                continue

            try:
                if normalize_country(chunk) == country:
                    return True

            except ValueError:
                pass

    return False


MONTH_NAMES = [
    date(2000, m, 1).strftime("%B").lower()
    for m in range(1, 13)
]


_MONTH_BEFORE = re.compile(
    rf"\b(?:{'|'.join(MONTH_NAMES)}|{'|'.join(m[:3] for m in MONTH_NAMES)})\.? $"
)


def _is_range(first: str, last: str, before: str) -> bool:
    """Whether "7 - 10 days" is meant, and not the end of "June 10 - 5 days"."""
    return _number(first) < _number(last) and not _MONTH_BEFORE.search(before)


def date_mentioned(value: date, msg: Message) -> bool:
    """Whether the day is written in the message; agents/dates.py reads "next Friday"."""
    named = {
        i
        for i, name in enumerate(MONTH_NAMES, start=1)
        if msg.has(name, name[:3])
    }

    # "June 10 - 5 days" is a day and a length, but "7 - 10 days" is only a length
    text = NOT_A_DAY.sub(
        lambda m: f" {m['first']} " if m["first"] and not _is_range(m["first"], m["count"], msg.text[:m.start()]) else " ",
        msg.text
    )

    # without a month, "7 to 10" is more likely a number of days than two dates
    if not named:
        text = re.sub(r"(?<!from )(?<!the )(?<![\d./-])\b\d+ ?(?:to|or) ?\d+\b", " ", text)

    if not re.search(
        rf"(?<!\d){value.day}(?:st|nd|rd|th)?(?!\d)",
        text
    ):
        return False

    return not named or value.month in named


# --- Validate extracted values against the user's message --------------------


def is_grounded(
    field: str,
    value,
    msg: Message,
    region_kept: bool = False,
    pending: str | None = None,
    asked: Sequence[str] = (),
    destination_known: bool = False
) -> bool:

    if field == "guest_nationality":
        return nationality_mentioned(value, msg, "guest_nationality" in asked, destination_known or region_kept)

    if field == "country":
        try:
            country = normalize_country(value)

        except ValueError:
            return True

        return region_kept or _country_mentioned(country, msg)

    if field == "region":
        return not (is_whole_message(value, msg) and not _is_place_name(msg, "region" in asked)) and all(
            w in msg.words
            for w in re.findall(r"\w+", value.lower())
        )

    if field == "party_size":
        return (
            msg.mentions_number(value)
            or bool(msg.people_words & PEOPLE_WORDS)
        )

    if field == "num_days":
        return (
            msg.mentions_number(value)
            or (value % 7 == 0 and msg.contains("week"))
            or (value == 14 and msg.has("fortnight"))
            or (value in (2, 3) and msg.has("weekend"))
            or stated_days(msg) == value
        )

    if field == "budget_amount":
        return msg.mentions_amount(value)

    if field == "accommodation_budget_amount":
        # "800" is enough when we have just asked for this amount
        return msg.mentions_amount(value) and (
            pending == "accommodation_budget_amount"
            or msg.has(*ACCOMMODATION_WORDS)
        )

    if field == "budget_currency":
        text = " ".join(
            str(value).strip().lower().split()
        )

        code = CURRENCY_WORDS.get(
            text,
            text.upper()
        )

        if code not in CURRENCY_CODES:
            return msg.has(text)

        return code in msg.mentioned_currencies()

    if field == "budget_scope":
        return (
            msg.has(*PER_PERSON_PHRASES)
            if value == "per_person"
            else msg.has(*TOTAL_PHRASES)
        )

    if field == "hotel_stars":
        return (
            msg.contains("star")
            and msg.mentions_number(value)
        )

    if field == "rooms":
        return rooms_grounded(value, msg)

    if field == "min_review_score":
        scores = re.findall(
            r"(?<![\w.-])-?\d+(?:\.\d+)?(?!\w|\.\d)",
            msg.text
        )

        return msg.contains(*REVIEW_WORDS) and any(
            float(score) == value
            for score in scores
        )

    return True


# --- Accommodation budget -----------------------------------------------------


# "800 euros" and "EUR 800", but not "1 room" or "12 June"
BARE_AMOUNT = re.compile(
    r"(?:(?:about|around|roughly|maybe|up to|max|maximum|at most|no more than|under|say|"
    r"i can spend|we can spend|it's|its) )*"
    r"(?P<before>[a-z]{0,3}) ?[$€£¥]? ?(?P<number>\d+(?:\.\d+)?) ?(?P<thousands>k\b)?"
    r" ?(?:[$€£¥]|(?P<after>(?!max|total|each|per |in )[a-z]{3,}(?: [a-z]+)?))?"
    r"(?: (?:max|maximum|total|in total|each|per person|pp))?"
)


def _is_currency(words: str) -> bool:
    return any(w in CURRENCY_WORDS or w.upper() in CURRENCY_CODES for w in (words, words.split()[0]))


def bare_amount(msg: Message) -> float | None:
    """The amount in a message that is only an amount: "800", "about 800 USD", "1.5k"."""
    text = " ".join(msg.text.split()).strip(" .!")
    match = BARE_AMOUNT.fullmatch(text)

    if not match or any(match[side] and not _is_currency(match[side]) for side in ("before", "after")):
        return None

    value = float(match["number"]) * (1000 if match["thousands"] else 1)

    return value if value > 0 and msg.mentions_amount(value) else None


def answer_accommodation(extraction, msg: Message):
    """Read an amount as the accommodation budget when that is what we just asked for.

    The model often files a bare "800" under the trip budget, or finds nothing in it.
    """
    updates = extraction.updates

    if BUDGET_CHANGE.search(msg.text) and not msg.has(*ACCOMMODATION_WORDS):
        return extraction

    if msg.has(*WHOLE_TRIP_PHRASES) or updates.accommodation_budget_amount is not None:
        # with both reported, a repeated number is one answer, not two budgets
        if (
            updates.budget_amount is not None
            and updates.budget_amount == updates.accommodation_budget_amount
            and not msg.has(*WHOLE_TRIP_PHRASES)
        ):
            return extraction.model_copy(update={
                "updates": updates.model_copy(update={"budget_amount": None})
            })
        return extraction

    amount = updates.budget_amount or bare_amount(msg)

    if amount is None:
        return extraction

    return extraction.model_copy(update={
        "message_type": "trip_info",
        "updates": updates.model_copy(update={
            "accommodation_budget_amount": amount,
            "budget_amount": None,
        }),
        "unclear": [f for f in extraction.unclear if f != "budget_amount"],
    })


def stated_amount(msg: Message) -> float | None:
    """The only sum of money in the message, such as "1500 euros" or "EUR 2k"."""
    currencies = msg.mentioned_currencies()

    if "?" in msg.raw or msg.has(*PER_NIGHT_PHRASES) or len(currencies) != 1:
        return None

    code = next(iter(currencies))
    names = [code.lower(), *(w for w, c in CURRENCY_WORDS.items() if c == code)]
    name = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    number = r"(\d+(?:\.\d+)?) ?(k\b)?"
    amount_first = rf"(?<![\w.]){number} ?(?:{name})(?!\w)"
    currency_first = rf"(?<!\w)(?:{name}) ?{number}"

    found = [
        float(m[1]) * (1000 if m[2] else 1)
        for m in (
            list(re.finditer(amount_first, msg.text))
            or re.finditer(currency_first, msg.text)
        )
    ]

    return found[0] if len(found) == 1 and found[0] > 0 else None


_LODGING = "|".join(ACCOMMODATION_WORDS)

LODGING_BUDGET = re.compile(
    rf"\b(?:{_LODGING}) budget\b"
    rf"|\b(?:budget )?(?:for|on) (?:the |a |an |my |our )?(?:{_LODGING})\b"
)


def is_lodging_amount(value: float, msg: Message) -> bool:
    """Whether the amount is said about the hotel, not just next to it.

    "1200 euros for the hotel" is, "1500 euros, 4-star hotels" is not.
    """
    if LODGING_BUDGET.search(msg.text):
        return True

    n = str(int(value) if float(value).is_integer() else value)
    amount = rf"(?<![\w.])(?:{re.escape(n)}|{re.escape(f'{value / 1000:g}')} ?k)(?![\d.])"

    return any(
        re.search(amount, part) and re.search(rf"\b(?:{_LODGING})\b", part)
        for part in re.split(r"[,;\n]|\.\s|\band\b", msg.text)
    )


def recover_budget(updates: dict, msg: Message) -> None:
    """Put a lone amount under the right budget when the trip budget isn't known yet.

    The model sometimes files "1500 euros, 4-star hotels" as a hotel budget,
    or reports the currency and leaves the amount out.
    """
    if updates.get("budget_amount") is not None:
        return

    amount = updates.get("accommodation_budget_amount")
    reported = amount is not None

    if not reported:
        amount = stated_amount(msg)

    if amount is None:
        return

    lodging = is_lodging_amount(amount, msg)

    if reported and not lodging:
        del updates["accommodation_budget_amount"]

    if not reported or not lodging:
        updates["accommodation_budget_amount" if lodging else "budget_amount"] = amount

        if not lodging and amount_is_per_person(amount, msg):
            updates["budget_scope"] = "per_person"


def amount_is_per_person(value: float, msg: Message) -> bool:
    """Whether "each" or "per person" is said about this very amount."""
    n = str(int(value) if float(value).is_integer() else value)
    amounts = [re.escape(n), rf"{re.escape(f'{value / 1000:g}')} ?k"]
    phrases = "|".join(re.escape(p) for p in PER_PERSON_PHRASES)

    return bool(re.search(
        rf"(?<![\w.])(?:{'|'.join(amounts)})(?![\w.])"
        # up to four words, but not into the next amount or clause
        rf"(?:(?! and\b)[^\d,.;]){{0,40}}?(?<!\w)(?:{phrases})(?!\w)",
        msg.text,
    ))


_TOTAL_ANSWERS = (
    *TOTAL_PHRASES, "together", "all of us", "both of us", "everyone", "everybody",
)

# clear even next to a number: "for all 4 of us"
_GROUP_TOTAL = re.compile(
    rf"\bfor (?:all|the) (?:(?:\d+|\w+) )?(?:of us|people|persons|travell?ers)\b"
    r"|\b(?:the|our|whole) (?:whole )?(?:group|family|party|trip)\b"
)
_PER_PERSON = re.compile(r"\b(?:per (?:person|head|adult|guest|travell?er)|pp|a head|apiece|(?:for )?(?:one|a) person)\b")


def answered_scope(msg: Message) -> str | None:
    """The answer to "in total or per person?", but not "2 adults each" about something else."""
    text = re.sub(
        r"\bnot (?:in |the |for )?(?:total|per person|each|per head)\b", " ", _statements(msg)
    )
    said = Message(text)

    if said.has(*ACCOMMODATION_WORDS):
        return None

    if _PER_PERSON.search(said.text):
        return None if said.has(*TOTAL_PHRASES) else "per_person"

    if _GROUP_TOTAL.search(said.text):
        return "total"

    # with numbers or rooms, "each" and "in total" can be about those
    if re.search(r"\d", text) or said.words & (ROOM_WORDS | set(NUMBER_WORDS) - {"one", "both"}):
        return None

    per_person, total = said.has("each"), said.has(*_TOTAL_ANSWERS)

    if per_person == total:
        return None

    return "per_person" if per_person else "total"


# --- Room validation ---------------------------------------------------------


def rooms_grounded(
    rooms: list[dict],
    msg: Message
) -> bool:

    if not msg.words & ROOM_WORDS:
        return False

    for room in rooms:
        count = room.get("count", 1)

        if count != 1 and not msg.mentions_number(count):
            return False

        if not (
            msg.mentions_number(room["adults"])
            or msg.people_words & PEOPLE_WORDS
        ):
            return False

        if not all(
            msg.mentions_number(age)
            for age in room.get("children_ages", [])
        ):
            return False

    return True


def children_left_out(
    rooms: list[dict],
    msg: Message
) -> bool:

    if any(
        r.get("children_ages")
        for r in rooms
    ) or msg.says_no_children:
        return False

    family = (
        bool(msg.words & FAMILY_WORDS)
        and not msg.words & {"adult", "adults"}
    )

    return family or msg.mentions_children()


def interest_mentioned(
    interest: str,
    msg: Message
) -> bool:
    return bool(
        msg.words & INTEREST_WORDS[interest]
    )


# --- Message classification --------------------------------------------------


YES_REPLIES = {
    "yes", "y", "yeah", "yep", "yup", "ya", "ok",
    "okay", "k", "sure", "correct", "right", "exactly",
    "perfect", "confirm", "great", "yes please",
    "looks good", "sounds good", "all good",
    "that's right", "thats right", "go ahead",
    "that is right", "it is", "that's correct", "thats correct",
    "that is correct", "please do", "confirm it", "looks right",
    "please confirm",
}


NO_REPLIES = {
    "no", "n", "nope", "nah", "wrong",
    "incorrect", "not right", "that's wrong"
}


# "no, that's not right": the model has called this a foreign language
NOT_RIGHT = re.compile(
    r"(?:no |nope |sorry )*"
    r"(?:(?:that|this|it)(?:'s|s| is| isn't| is not)? )?"
    r"(?:not |quite |all |completely )*(?:right|correct|wrong|incorrect)"
)


# we asked for something and the traveller hasn't decided yet
UNSURE = re.compile(
    r"(?:(?:i|we) )?(?:(?:really|honestly|still) )?"
    r"(?:don't know|dont know|do not know|not sure|am not sure|i'm not sure|im not sure|we're not sure|"
    r"no idea|idk|haven't decided|havent decided|have not decided|undecided|can't decide)"
    r"(?: (?:yet|about that|really|exactly|right now|at the moment))*"
)


NOTHING_REPLIES = {
    "nothing", "nth", "none", "nvm", "never mind",
    "no changes", "nothing to change"
}


NO_STARTS = {
    "no", "nope", "nah", "wrong"
}


_POLITE = {"please", "thanks", "thank", "you"}


def is_unsure(message: str) -> bool:
    return bool(UNSURE.fullmatch(
        " ".join(re.findall(r"[\w']+", message.lower().replace("’", "'")))
    ))


ANY_HOTEL = r"\bany hotels?\b|\bno (?:hotel )?preferences?\b"

# ways to say that a preference no longer matters
NO_PREFERENCE = {
    "hotel_stars": re.compile(
        ANY_HOTEL
        + r"|\bany (?:number of )?stars?\b|\bany star rating\b"
        r"|\bstars? (?:do not|don't|doesn't|does not) matter\b"
        r"|\b(?:do not|don't) (?:care|mind) about (?:the )?(?:hotel )?stars?\b"
        r"|\bno star (?:preference|rating)\b"
        r"|\b(?:forget|remove|drop|ignore) (?:about )?the (?:hotel )?stars?\b"
    ),
    "min_review_score": re.compile(
        ANY_HOTEL
        + r"|\bany (?:review|guest) (?:score|rating)s?\b"
        r"|\b(?:reviews?|review scores?) (?:do not|don't|doesn't|does not) matter\b"
        r"|\b(?:do not|don't) (?:care|mind) about (?:the )?(?:guest )?(?:reviews?|review scores?)\b"
        r"|\b(?:forget|remove|drop|ignore) (?:about )?the (?:reviews?|review score)\b"
    ),
}


def dropped_preferences(msg: Message) -> list[str]:
    """Fields the traveller says no longer matter, such as "any hotel is fine"."""
    if "?" in msg.raw:
        return []

    text = msg.text.replace("’", "'")
    return [name for name, pattern in NO_PREFERENCE.items() if pattern.search(text)]


def correct_message_type(
    model_type: str,
    message: str
) -> str:

    text = " ".join(
        re.findall(r"[\w']+", message.lower().replace("’", "'"))
    )

    first, _, rest = text.partition(" ")

    if text in YES_REPLIES or (first in YES_REPLIES and rest in YES_REPLIES):
        return "yes"

    if text in NOTHING_REPLIES or is_unsure(message):
        return "trip_info"

    if text in NO_REPLIES or NOT_RIGHT.fullmatch(text):
        return "no"

    lowered = " ".join(message.lower().replace("’", "'").split())

    # the "no" of "No children." is about the children, not about our question
    if no_children := NO_CHILDREN.match(lowered):
        rest = re.findall(r"\w+", lowered[no_children.end():])
        return "trip_info" if set(rest) <= _POLITE else model_type

    if (
        text.split(" ")[0] in NO_STARTS
        and model_type in ("trip_info", "greeting", "yes")
    ):
        return "no"

    if (
        model_type == "non_english"
        and message.isascii()
        and len(text.split()) <= 3
    ):
        return "off_topic"

    if model_type == "off_topic" and dropped_preferences(Message(message)):
        return "trip_info"

    return model_type


MONTHS = {
    "january", "february", "march", "april",
    "may", "june", "july", "august",
    "september", "october", "november", "december"
}


UNCLEAR_HINTS = {
    "budget_amount": {
        "cheap", "budget", "money", "expensive",
        "afford", "affordable", "luxury", "price",
        "cost", "spend", "pricey", "dollars",
        "pounds", "euros", "$", "£"
    },

    "budget_currency": {
        "$", "£", "¥", "dollar", "dollars",
        "pound", "pounds", "currency", "bucks",
        "rupee", "rupees", "dirham", "dirhams",
        "dinar", "dinars", "peso", "pesos",
        "riyal", "riyals", "franc", "francs"
    },

    "start_date": MONTHS | {m[:3] for m in MONTHS} | {
        "summer", "winter", "spring", "autumn",
        "fall", "soon", "next", "holiday", "holidays",
        "christmas", "easter", "weekend", "month",
        "year", "decamber", "tomorrow"
    },

    "num_days": {
        "few", "couple", "several", "week",
        "weeks", "while", "days", "nights"
    },

    "party_size": PEOPLE_WORDS | {
        "few", "some", "us", "we", "group", "couple"
    },

    "rooms": ROOM_WORDS | CHILD_WORDS,

    "country": {
        "somewhere", "anywhere", "europe",
        "asia", "africa", "america", "abroad"
    },
}


def unclear_mentioned(
    field: str,
    msg: Message
) -> bool:

    hints = UNCLEAR_HINTS.get(field)

    if field == "budget_currency":
        if any(
            symbol in msg.raw
            for symbol in ("$", "£", "¥")
        ):
            return True

    return hints is None or bool(msg.words & hints)


# --- Currency recovery -------------------------------------------------------


def recover_currency(extraction, msg: Message):
    updates = extraction.updates

    if updates.budget_currency is not None:
        return extraction

    if (
        updates.budget_amount is None
        and updates.accommodation_budget_amount is None
    ):
        return extraction

    if any(
        c.field == "budget_currency"
        for c in extraction.conflicts
    ):
        return extraction

    named = msg.mentioned_currencies()

    if len(named) != 1:
        return extraction

    currency = next(iter(named))

    return extraction.model_copy(
        update={
            "updates": updates.model_copy(
                update={
                    "budget_currency": currency
                }
            ),
            "unclear": [
                f
                for f in extraction.unclear
                if f != "budget_currency"
            ],
        }
    )


# --- Details stated in plain words -------------------------------------------
#
# The model sometimes leaves out "5 days" (and makes up an end date instead) or
# "for two people". When the message says it plainly, the message wins.


_COUNT = (
    r"(?:\d{1,3}|"
    + "|".join(w for w in NUMBER_WORDS if w not in ("solo", "alone", "couple", "pair", "both"))
    + ")"
)

_RANGE = rf"(?<![\w-]){_COUNT} ?(?:or|to|-|–|—|/) ?"

_WEEKS_AND_DAYS = re.compile(rf"(?<![\w.])(?P<weeks>{_COUNT}|a) weeks? and (?P<days>{_COUNT}|a) days?\b")

_LENGTH = re.compile(
    rf"(?P<range>{_RANGE})?(?<![\w.])(?P<count>{_COUNT}|an?)(?: |-)"
    r"(?:full |whole )?(?P<unit>day|night|week)s?\b(?!'| trips\b)"
    r"(?! (?:later|ago|before|after|earlier|longer|shorter|more|less|extra|from now|from today|off)\b)"
)

_NOT_A_LENGTH = re.compile(
    r"(?:\b(?:in|within|after|every|first|last|next|another|extra|additional|add|by|plus|than|not|once|twice|"
    r"times|per|instead of)(?: the)?) $"
)

# "500 a week" and "500 EUR a week" are prices
_PRICE_BEFORE = re.compile(r"\d[\d.,]*k?(?: ?(?:[a-z]{3}|euros|dollars|[$€£]))? $")

_PEOPLE = re.compile(
    rf"(?P<range>{_RANGE})?(?<![\w.])(?P<count>{_COUNT}) "
    r"(?P<who>people|persons?|pax|travell?ers?|of us|adults?|kids?|child(?:ren)?|sons?|daughters?|"
    r"bab(?:y|ies)|toddlers?|teens?|teenagers?)\b"
)

_GROUP = re.compile(rf"\b(?:family|group|party) of (?P<count>{_COUNT})\b")

_SPOUSE = r"my (?:wife|husband|partner|girlfriend|boyfriend|fiancée?|spouse)"

_FRIEND = r"(?:my|a|one) (?:best |close |good )?(?:friend|bff|colleague|coworker)"
_RELATIVE = r"my (?:mom|mum|mother|dad|father|brother|sister|cousin)"
_ONE_MORE = rf"(?:{_SPOUSE}|{_FRIEND}|{_RELATIVE})"
_AND = r"(?:and|n|&|\+)"

_TWO_OF_US = re.compile(
    rf"\b(?:{_ONE_MORE} {_AND} (?:me|i|myself)|(?:me|i|myself) {_AND} {_ONE_MORE}"
    rf"|(?:go|going|travel|travell?ing|trip|fly|flying)(?: to \w+(?: \w+)?)? with {_ONE_MORE}"
    # "rome with my mom for a week", but not "staying with my friend for a week"
    rf"|^(?!stay|liv|meet|dinner|lunch|drink)\w+(?: \w+)? with {_ONE_MORE}(?=,| (?:for|from|in|on|next)\b))\b"
    # not "my friend's", "my friend and Ali", or what the two of them like or did before
    rf"(?!'|(?: \w+)? {_AND} (?!(?:i|im|i'm|we|the|it|it's|its|for|with|from|our budget|my budget|budget|maybe|also)\b)"
    r"| (?:both )?(?:love|like|enjoy|hate|prefer|went|visited|were|had|did|used)\b)"
)

_SEVERAL_MORE = {"friends", "parents", "brothers", "sisters", "cousins", "colleagues", "coworkers", "siblings"}

_ONE_OF_US = re.compile(r"\b(?:just me|only me|by myself|on my own|solo|travell?ing alone)\b")

_END_DATE = re.compile(
    r"\b(?:end|ends|ending|return|returns|returning|back|leave|leaving|until|till)\b"
    rf"|(?:\b(?:to|through|thru|and)|[-–—]) ?(?:the )?(?:\d|tomorrow|next|{'|'.join(m[:3] for m in MONTH_NAMES)})"
)


# "we come back on 12 May" is about the end of the trip; "go back to 12 May" is not
_COMING_BACK = re.compile(
    r"\b(?:(?:come|coming|get|getting|fly|flying|head|heading|go|going|travel|travell?ing|be) (?:back|home)"
    r"|return(?:s|ing)?|until|till|ends?|ending|last day)\b(?! to\b)"
)

_SETTING_OFF = re.compile(r"\b(?:start|leav|depart|arriv|begin|from|go(?:ing)? (?:on|to)\b)")


def _number(word: str) -> int:
    return int(word) if word.isdigit() else NUMBER_WORDS.get(word, 1)


def _statements(msg: Message) -> str:
    """The message without questions such as "is 5 days enough?"."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(msg.text.split()))
    return " ".join(
        s for s in sentences
        if not (s.endswith("?") and re.match(
            r"(?:is|are|do|does|did|what|how|which|when|where|why|should|will|if)\b", s))
    )


def _lengths(msg: Message) -> tuple[set[int], bool]:
    """The trip lengths in days that the message states, and whether one of them is a range."""
    text = _WEEKS_AND_DAYS.sub(
        lambda m: f"{_number(m['weeks']) * 7 + _number(m['days'])} days", _statements(msg)
    )
    days, from_nights, vague = set(), set(), False

    for match in _LENGTH.finditer(text):
        one = match["count"] in ("a", "an")

        if one and match["unit"] != "week":
            continue

        earlier = text[:match.start()]

        if match["range"]:
            first = re.match(r"\w+", match["range"])[0]
            if one or _is_range(first, match["count"], earlier):
                vague = True
                continue

        if _NOT_A_LENGTH.search(earlier) or (one and _PRICE_BEFORE.search(earlier)):
            continue

        count = _number(match["count"])

        if match["unit"] == "night":
            from_nights.add(count + 1)  # the day of leaving counts too
        else:
            days.add(count * (7 if match["unit"] == "week" else 1))

    return days or from_nights, vague


def stated_days(msg: Message) -> int | None:
    lengths, vague = _lengths(msg)
    return next(iter(lengths)) if len(lengths) == 1 and not vague else None


def stated_people(msg: Message) -> int | None:
    """The group size, when the message states it without leaving room for doubt."""
    text = _statements(msg)

    # "3 rooms with 2 adults each" says nothing certain about the whole group
    if msg.words & ROOM_WORDS and msg.has("each", "per room", "every room"):
        return None

    groups = {_number(m["count"]) for m in _GROUP.finditer(text)}
    adults, children = [], []

    for match in _PEOPLE.finditer(text):
        if match["range"] or re.search(r"\b(?:another|extra|plus|other|than|not|for every) $", text[:match.start()]):
            return None

        count = _number(match["count"])

        if match["who"].startswith("adult"):
            adults.append(count)
        elif match["who"].startswith(("people", "person", "pax", "travel", "of us")):
            groups.add(count)
        else:
            children.append(count)

    if len(adults) == 1:
        # "2 adults and our kids" leaves the number of children open
        if children or not msg.mentions_children():
            groups.add(adults[0] + sum(children))
    elif len(adults) > 1:
        return None

    if not groups and not children and not msg.people_words & (CHILD_WORDS | FAMILY_WORDS | _SEVERAL_MORE):
        text = text.replace("’", "'")
        others = {match[0].split()[-1] for match in re.finditer(rf"\b{_ONE_MORE}\b", text)}
        if len(others) == 1 and _TWO_OF_US.search(text):
            groups.add(2)
        elif "friend" not in others and _ONE_OF_US.search(text):
            groups.add(1)

    return groups.pop() if len(groups) == 1 else None


def stated_adults(msg: Message) -> int | None:
    counts = [
        _number(match["count"]) for match in _PEOPLE.finditer(_statements(msg))
        if match["who"].startswith("adult") and not match["range"]
    ]
    return counts[0] if len(counts) == 1 else None


# --- Children's ages ----------------------------------------------------------


_AGE = rf"(?:{'|'.join(w for w in NUMBER_WORDS if w not in ('solo', 'alone', 'couple', 'pair', 'both'))}|\d{{1,2}})"

_CHILD_AGES = re.compile(
    # "5 and 7 years old", "a 5-year-old"
    rf"(?<![\w.])(?P<old>{_AGE}(?:(?:, and |, | and | & ){_AGE})*)(?: |-)?(?:(?:years?|yrs?)(?: |-)olds?|yo)\b"
    r"(?! (?:hotel|building|house|property))"
    r"|(?<![\w.])(?P<months>\d{1,2}|a few)(?: |-)months?(?: |-)old\b"
    # "aged 5 and 7", "ages: 5, 7", "the kids are 5 and 7", "two kids (5 and 7)"
    rf"|(?:\b(?:aged?|ages)(?: of| is| are)?:? |\b{_CHILD} (?:are |is |\())(?={_AGE}\b)"
)

_NEXT_AGE = re.compile(rf"(?P<by>, and |, | and | & )(?P<age>{_AGE})(?!\w|\.\d)")
_AGE_RANGE = re.compile(rf" ?(?:to|or|-|–) ?{_AGE}\b")
# "7 days", "10 June" and "2 adults" count something else
_NOT_AN_AGE = re.compile(
    rf"(?: |-)?(?:{NOT_MONEY}|months?|hours?|pax|friends?|guests?|rooms?|k|eur|usd|gbp|egp|euros?|dollars?|"
    rf"(?:of )?(?:{'|'.join([*MONTH_NAMES, *(m[:3] for m in MONTH_NAMES)])}))\b|[/:]\d"
)
_AGE_ENDS = re.compile(r"\s*(?:$|[.,;!?)&]|(?:and|years?|yrs?|yo)\b)")


def _listed_ages(text: str) -> tuple[list[int], int] | None:
    """The ages at the start of the text and where they end, or None when that isn't clear."""
    length = len(text)
    first = re.match(_AGE, text)
    text = text[first.end():]

    if re.match(r" months?\b", text):
        return [0], length - len(text)
    if _NOT_AN_AGE.match(text) or _AGE_RANGE.match(text):
        return None

    ages = [_number(first[0])]

    while match := _NEXT_AGE.match(text):
        rest = text[match.end():]

        if _NOT_AN_AGE.match(rest):
            break
        if not _AGE_ENDS.match(rest):
            if match["age"] == "one":
                break  # "aged 5 and 7, one double room"
            if match["by"] != " and ":
                return None

        ages.append(_number(match["age"]))
        text = rest

        if _AGE_RANGE.match(text):
            return None

    return ages, length - len(text)


def _stated_child_count(msg: Message) -> int | None:
    counts = [
        _number(match["count"])
        for match in _PEOPLE.finditer(NO_CHILDREN.sub(" ", _statements(msg)))
        if re.match(_CHILD, match["who"])
    ]
    return sum(counts) if counts else None


_NOT_JOINING = re.compile(
    rf"\bleav\w+ (?:(?!with\b)\w+ ){{0,3}}{_CHILD}\b|\bhome\b|\bwithout\b|\blast\b|"
    # "one child seat"
    rf"\b{_CHILD}(?:'s?)?[ -](?:beds?|cots?|seats?|menus?|meals?|clubs?|tickets?|pools?|friendly)\b|"
    r"\b(?:each|per room|other)\b|\b(?:not|won't|aren't|isn't) (?:be )?(?:com|join|travel)"
)


def only_children_counted(msg: Message) -> int | None:
    """How many children the message states, when it counts nobody else: "one kid aged 5"."""
    text = re.sub(r"\bper (?:person|head|adult)\b", " ", NO_CHILDREN.sub(" ", _statements(msg)))
    others = set(re.findall(r"\w+", text)) & (PEOPLE_WORDS - CHILD_WORDS | {"us", "pax", "guests"})

    if others or any(m["range"] for m in _PEOPLE.finditer(text)):
        return None

    return _stated_child_count(msg)


def children_join(msg: Message) -> bool:
    return not _NOT_JOINING.search(_statements(msg).replace("’", "'"))


def names_only_adults(people: int, msg: Message) -> bool:
    """Whether the whole group is known to be adults: "2 adults", "my wife and me", "just me"."""
    if msg.mentions_children() or msg.words & FAMILY_WORDS:
        return False

    return (
        people == 1 or stated_adults(msg) == people
        or (people == 2 and bool(re.search(rf"\b(?:{_SPOUSE}|{_FRIEND}|couple)\b", msg.text)))
    )


def stated_child_ages(msg: Message) -> list[int]:
    """Every child's age, or nothing when the message leaves one of them open."""
    text = NO_CHILDREN.sub(" ", _statements(msg))
    ages, read_to = [], 0

    for match in _CHILD_AGES.finditer(text):
        if match.start() < read_to:
            continue  # "the kids are 5 and 7 years old" fits two patterns

        if match["months"]:
            ages.append(0)
            continue

        # "two 5-year-olds"
        if match["old"] and re.search(rf"(?<![\w.]){_COUNT} $", text[:match.start()]):
            return []

        if match["old"]:
            ages += [_number(age) for age in re.findall(rf"\b{_AGE}\b", match["old"])]
            continue

        listed = _listed_ages(text[match.end():])
        if listed is None:
            return []
        ages += listed[0]
        read_to = match.end() + listed[1]

    # "we are aged 30 and 35"
    if not ages or max(ages) > 17 or re.search(rf"\b(?:no|without) (?:\w+ )?{_CHILD}\b", msg.text):
        return []

    if not msg.mentions_children() and not re.search(r"\d(?: |-)?(?:years?|yrs?|months?|yo)\b", text):
        return []

    count = _stated_child_count(msg)

    if len(ages) == 1 and count and msg.has("both", "all aged"):
        ages *= count

    return ages if count in (None, len(ages)) else []


# ages said without a word for children, once we know that some are coming
_THEIR_AGES = r"(?:they(?: are|'re)|(?:their |the )?ages?(?: are| is)?:?|aged)"
_AGES_OF_THEM = re.compile(rf"\b{_THEIR_AGES} (?={_AGE}\b)")
_AGE_OF_ONE = re.compile(
    rf"\b(?:he|she|(?:the )?one(?: {_CHILD})?|the (?:other|older|younger|oldest|youngest|first|second)"
    rf"(?: one| {_CHILD})?)(?:'s| is) (?P<age>{_AGE})(?!\w)"
)
_ONLY_AGES = re.compile(
    rf"(?P<their>{_THEIR_AGES} )?(?P<ages>{_AGE}(?:(?:, and |, | and | & ){_AGE})*)(?: years?(?:[ -]olds?)?| yo)?"
)


def ages_of_them(msg: Message) -> list[int]:
    """The ages in "they are 5 and 7" and "one is 5 and the other is 7"."""
    text = _statements(msg).replace("’", "'")
    ages = []

    if match := _AGES_OF_THEM.search(text):
        listed = _listed_ages(text[match.end():])
        rest = text[match.end() + listed[1]:] if listed else ""
        # not "they are 2 and 3 star hotels"
        if listed and _AGE_ENDS.match(rest) and not re.match(rf" (?:and|&) {_AGE}\b", rest):
            ages = listed[0]
    else:
        for match in _AGE_OF_ONE.finditer(text):
            rest = text[match.end():]
            if _NOT_AN_AGE.match(rest) or not _AGE_ENDS.match(rest):
                return []
            ages.append(_number(match["age"]))

    return ages if ages and max(ages) <= 17 else []


def ages_before_rooms(msg: Message) -> list[int]:
    """The ages in "5 and 7, one room"."""
    text = " ".join(msg.text.split())

    if not msg.words & ROOM_WORDS or not re.match(rf"{_AGE}\b", text):
        return []

    listed = _listed_ages(text)
    clear = listed and len(listed[0]) > 1 and max(listed[0]) <= 17 and _AGE_ENDS.match(text[listed[1]:])
    return listed[0] if clear else []


def only_ages(msg: Message) -> tuple[list[int], bool]:
    """The ages in a message that has nothing else, and whether it says that they are ages."""
    match = _ONLY_AGES.fullmatch(" ".join(msg.text.replace("’", "'").split()).strip(" .!"))

    if not match:
        return [], False

    ages = [_number(age) for age in re.findall(rf"\b{_AGE}\b", match["ages"])]
    return (ages, bool(match["their"])) if max(ages) <= 17 else ([], False)


def adds_a_child(msg: Message) -> bool:
    return bool(re.search(
        rf"\b(?:another|one more|(?:also|plus) (?:a|an|my|our)) (?:\w+ )?{_CHILD}\b", msg.text
    ))


def brings_children(msg: Message) -> bool:
    """Whether children travel along, and the message doesn't only ask about them."""
    return msg.mentions_children() and (not msg.is_question() or _stated_child_count(msg) is not None)


def contradicts_ages(ages: list[int], msg: Message) -> bool:
    """Whether the message now says another number of children than we have ages for."""
    if msg.words & ROOM_WORDS:
        return False  # "one child in each" counts the children of a room

    return _stated_child_count(msg) not in (None, len(ages))


# --- Simple room plans --------------------------------------------------------


def _room_counts(msg: Message) -> set[int]:
    return {
        _number(count)
        for count in re.findall(rf"(?<![\w.])({_COUNT}) (?:\w+ )?rooms?\b", _statements(msg))
    }


def _one_room(msg: Message) -> bool:
    counts = _room_counts(msg)
    return counts == {1} or (not counts and msg.has("same room", "share a room", "sharing a room"))


_ROOM_BY_ROOM = re.compile(
    rf"(?<![\w.])(?P<first>{_COUNT}) (?:adults? |people |persons? |of us )?in (?:one|1|the first)(?: room)?,? (?:and )?"
    rf"(?P<second>{_COUNT}) (?:adults? |people |persons? |of us )?in (?:the |an)?(?:other|second)\b"
)


def rooms_one_by_one(msg: Message) -> list[dict] | None:
    """The rooms in "2 in one and 1 in the other", which the model often multiplies."""
    match = _ROOM_BY_ROOM.search(_statements(msg))

    if not match or msg.mentions_children() or not _room_counts(msg) <= {2}:
        return None

    return [{"adults": _number(match[side])} for side in ("first", "second")]


def everyone_in_one_room(msg: Message) -> bool:
    """Stricter than for adults: a wrong guess here would put children in the wrong room."""
    if msg.has("each", "per room", "another", "other room", "second room", "more", "not") or re.search(
        rf"\brooms? for (?:the |our |my )?{_CHILD}\b", msg.text
    ):
        return False

    return _one_room(msg)


def simple_rooms(msg: Message, people: int | None) -> list[dict] | None:
    """The room plan behind "one room" or "separate rooms" for a group of adults."""
    if not people or msg.has("each", "per room"):
        return None

    if _one_room(msg):
        return [{"count": 1, "adults": people}]

    counts = _room_counts(msg)

    if counts == {people} or (not counts and msg.has("separate rooms", "own rooms", "a room each")):
        return [{"count": people, "adults": 1}]

    return None


_COUNTS_SOMETHING = re.compile(
    rf"\s*-?\s*(?:{NOT_MONEY}|rooms?|months?|pax|guests?|friends?|"
    rf"(?:of )?(?:{'|'.join([*MONTH_NAMES, *(m[:3] for m in MONTH_NAMES)])}))\b"
)
_CURRENCY_BEFORE = re.compile(r"(?:(?P<symbol>[$€£¥])|(?<!\w)(?P<word>[a-z]{3,})) ?$")
_CURRENCY_AFTER = re.compile(r" ?(?:(?P<symbol>[$€£¥])|(?P<words>[^\W\d]+(?: [^\W\d]+){0,2}))")


def _has_currency(before: str, after: str, msg: Message) -> bool:
    """Whether a number has a currency right next to it."""
    def is_currency(words: str) -> bool:
        return words in CURRENCY_WORDS or words.upper() in msg.mentioned_currencies()

    if match := _CURRENCY_AFTER.match(after):
        words = (match["words"] or "").split()
        if match["symbol"] or any(is_currency(" ".join(words[:n])) for n in range(1, len(words) + 1)):
            return True

    match = _CURRENCY_BEFORE.search(before)
    return bool(match and (match["symbol"] or is_currency(match["word"])))


def only_amount(msg: Message) -> float | None:
    """The one amount of money in the message: written with a "k" or next to a currency."""
    if msg.has(*ACCOMMODATION_WORDS):
        return None

    # with "4 adults, 1000 EUR" the 4 is near a currency too, so its own number comes first
    own, near = set(), set()

    for match in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?) ?(k\b)?", msg.text):
        before, after = msg.text[:match.start()], msg.text[match.end():]

        if not match[2] and (_COUNTS_SOMETHING.match(after) or re.match(r"/\d", after)):
            continue

        # "1000-1500 EUR" is not one amount
        if re.search(r"\dk? ?(?:-|–|—|to|or) ?[$€£¥]?$", before) and _has_currency(before, after, msg):
            return None

        value = float(match[1]) * (1000 if match[2] else 1)
        around = before[-4:] + match[0] + after[:25]

        if match[2] or _has_currency(before, after, msg):
            own.add(value)
        elif re.search(r"[$€£¥]", around) or Message(around).mentioned_currencies():
            near.add(value)

    amounts = own or near
    return amounts.pop() if len(amounts) == 1 else None


# "1 March", "1 adult" and "2 in one" are no trip length
_COUNTS_OTHERS = re.compile(
    rf"(?:{'|'.join(f'{m}|{m[:3]}' for m in MONTH_NAMES)})\.? (?:the )?\d\d?(?:st|nd|rd|th)?\b|\b\d\d?(?:st|nd|rd|th)? (?:of )?(?:{'|'.join(f'{m}|{m[:3]}' for m in MONTH_NAMES)})\b"
    rf"|(?<![\w.]){_COUNT} (?:\w+ )?(?:adults?|people|persons?|rooms?|of us|kids?|child(?:ren)?|friends?|stars?)\b"
    rf"|(?<![\w.]){_COUNT} in (?:one|1|the|an)\b|\bin (?:one|1)\b"
)
_ONE_DAY = re.compile(r"\b(?:day ?trip|(?:one|1|a|single|same|the)[ -]day|just the day)\b")

_HOTEL = rf"(?:{'|'.join(ACCOMMODATION_WORDS)})"
_HOTEL_AMOUNT = re.compile(
    rf"\b{_HOTEL} (?:(?:budget|is|max|maximum|up to|under|around|about|at most|no more than|of|for) )+"
    r"(?:[a-z]{3} |[$€£] ?)?(?P<after>\d+(?:\.\d+)?)(?P<after_k> ?k)?\b"
)


def hotel_amount(msg: Message) -> float | None:
    """The amount in "hotel max 900 euro"."""
    found = [float(m["after"]) * (1000 if m["after_k"] else 1) for m in _HOTEL_AMOUNT.finditer(_statements(msg))]
    return found[0] if len(found) == 1 else None


def recover_stated(extraction, msg: Message):
    """Put back a trip length or group size that the model missed or changed."""
    updates, unclear = extraction.updates, list(extraction.unclear)
    # the same check as in merge: options that the message doesn't contain are ignored there
    disputed = {
        c.field for c in extraction.conflicts
        if sum(option.lower() in msg.text for option in c.options) > 1
    }
    changes = {}

    # the model sometimes reports the day of coming back as a new start date
    if (
        updates.start_date and not updates.end_date
        and _COMING_BACK.search(msg.text) and not _SETTING_OFF.search(msg.text)
    ):
        changes.update(start_date=None, end_date=updates.start_date)

    days, vague = _lengths(msg)

    if vague and not either_or_days(msg):
        changes["num_days"] = changes["end_date"] = None
        unclear.append("num_days")

    elif len(days) == 1 and not vague and "num_days" not in disputed:
        changes["num_days"] = next(iter(days))

        # an end date nobody mentioned would only contradict the length
        if not _END_DATE.search(msg.text):
            changes["end_date"] = None

    elif len(days) == 2 and not vague and "num_days" not in disputed and not msg.has(
        "instead", "not", "change", "actually", "rather"
    ):
        disputes = [Conflict(field="num_days", options=[str(n) for n in sorted(days)])]
        extraction = extraction.model_copy(update={"conflicts": [*extraction.conflicts, *disputes]})

    if not days and not vague:
        rest = Message(_COUNTS_OTHERS.sub(" ", msg.text))
        if updates.num_days and msg.mentions_number(updates.num_days) and not rest.mentions_number(updates.num_days):
            changes["num_days"] = None

        # moving the trip to "march 1" doesn't end it on that day
        if updates.end_date and updates.end_date == updates.start_date and not _ONE_DAY.search(msg.text):
            changes["end_date"] = None

    if "party_size" not in disputed:
        people = stated_people(msg)
        # "me and my mom" is 2, even when the model counts 3
        if people and (updates.party_size is None or not msg.mentions_number(updates.party_size)):
            changes["party_size"] = people

    rooms = rooms_one_by_one(msg)
    if rooms:
        changes["rooms"] = [RoomRequest(**room) for room in rooms]

    if (
        updates.budget_amount is not None and updates.accommodation_budget_amount is None
        and hotel_amount(msg) == updates.budget_amount and not msg.has(*WHOLE_TRIP_PHRASES)
    ):
        changes.update(accommodation_budget_amount=updates.budget_amount, budget_amount=None)

    # "budget 1500 or 2000 EUR": the model may drop both, and with them the currency
    choice = re.search(r"(?<![\w.])(\d+k?) ?(?:or|/) ?(\d+k?)(?P<after> ?(?:[$€£¥]|[a-z]{3,}))?", msg.text)
    if (
        choice and updates.budget_amount is None and "budget_amount" not in disputed
        and not msg.has(*ACCOMMODATION_WORDS)
        and (msg.has("budget") or Message(choice["after"] or "").mentioned_currencies())
        and not re.match(rf" ?({NOT_MONEY})\b", choice["after"] or "")
    ):
        extraction = extraction.model_copy(update={"conflicts": [
            *extraction.conflicts, Conflict(field="budget_amount", options=[choice[1], choice[2]])
        ]})

    # "we love hiking and local food": the model tends to keep only one of them
    interests = list(extraction.interests_add)
    if re.search(r"\b(?:love|like|enjoy|into|interested in|fans? of)\b", msg.text) and not re.search(
        r"\b(?:not|no|never|hate|dislike|less|fewer|would like|like to|love to)\b|n't|n’t|\?|'d", msg.text
    ):
        interests += [i for i in INTEREST_WORDS if i not in interests and interest_mentioned(i, msg)]

    if interests != extraction.interests_add:
        extraction = extraction.model_copy(update={"interests_add": interests})

    # "2k each" for four people isn't 8,000: the model sometimes multiplies
    if (
        updates.budget_amount is not None and "budget_amount" not in changes
        and not msg.mentions_amount(updates.budget_amount)
    ):
        amount = only_amount(msg)
        if amount is not None:
            changes["budget_amount"] = amount

    if not changes:
        return extraction

    return extraction.model_copy(update={
        "updates": updates.model_copy(update=changes),
        "unclear": [
            f for f in dict.fromkeys(unclear)
            if changes.get(f) is None
        ],
    })


def either_or_days(msg: Message) -> bool:
    return bool(re.search(r"\d ?(?:or|/) ?\d+ days", msg.text))


# --- Short answers to our own question ----------------------------------------


NUMBER_ANSWERS = ("num_days", "budget_amount", "party_size")


def answer_number(extraction, msg: Message, asked: Sequence[str]):
    """File a bare "800" under what we asked for, never over a detail we already have."""
    match = re.fullmatch(rf"(?:about |around |maybe |just )?({_COUNT}|\d+)[.!]?", msg.text.strip())

    if not match:
        return extraction

    value = int(match[1]) if match[1].isdigit() else _number(match[1])
    open_numbers = [name for name in NUMBER_ANSWERS if name in asked]

    small = [name for name in open_numbers if name != "budget_amount"]

    if len(open_numbers) == 1:
        target = open_numbers[0]
    elif "budget_amount" in open_numbers and value >= 100:
        target = "budget_amount"
    elif len(small) == 1:
        target = small[0]
    else:
        return extraction  # "2" could be days or people

    others = {name: None for name in (*NUMBER_ANSWERS, "hotel_stars") if name != target}

    return extraction.model_copy(update={
        "message_type": "trip_info",
        "updates": extraction.updates.model_copy(update={**others, target: value}),
        "unclear": [f for f in extraction.unclear if f != target],
    })


def answer_nationality(extraction, msg: Message, asked: Sequence[str]):
    """Read "Egyptian" or "Egypt" as the nationality we asked for, not as a new destination."""
    if "guest_nationality" not in asked or "country" in asked:
        return extraction

    code = answered_nationality(msg)

    if code is None:
        return extraction

    updates = extraction.updates
    changes = {"guest_nationality": code}

    if updates.country and updates.region is None:
        try:
            if normalize_nationality(updates.country) == code:
                changes["country"] = None
        except ValueError:
            pass

    return extraction.model_copy(update={
        "message_type": "trip_info",
        "updates": updates.model_copy(update=changes),
    })


# places that are both a city and a country
CITY_COUNTRIES = {
    "singapore", "monaco", "luxembourg", "san marino", "djibouti", "panama", "guatemala",
    "kuwait", "hong kong", "macao", "macau", "vatican city", "mexico",
}


def country_as_region(extraction, msg: Message):
    """The model sometimes reports "Switzerland" as the city."""
    updates = extraction.updates
    region = (updates.region or "").strip()

    if not region or region.lower() in CITY_COUNTRIES or len(region) <= 3:
        return extraction

    try:
        country = normalize_country(region)
        if updates.country and normalize_country(updates.country) != country and (
            # "Atlanta, Georgia" is in the United States; "taiwan" is what they asked for
            country == "Georgia" or not msg.contains(region.lower()) or msg.contains(updates.country.lower())
        ):
            return extraction
    except ValueError:
        return extraction

    return extraction.model_copy(update={
        "updates": updates.model_copy(update={"region": None, "country": country}),
    })


def tidy_extraction(
    extraction,
    message: str,
    pending: str | None = None,
    asked: Sequence[str] = (),
):
    # Handle explicit currency-only changes
    # even when the LLM misses the update.

    match = re.fullmatch(
        r"(?:actually,? )?(?:please )?(?:change|switch|set) "
        r"(?:(?:my|the|our) )?(?:budget )?currency to ([a-z]{3})[.!]?",
        " ".join(message.split()),
        re.IGNORECASE,
    )

    if match and match[1].upper() in CURRENCY_CODES:
        return Extraction(
            message_type="trip_info",
            updates={
                "budget_currency": match[1].upper()
            },
        )

    msg = Message(message)

    tidied = extraction.model_copy(
        update={
            "message_type": correct_message_type(
                extraction.message_type,
                message
            ),
            "unclear": [
                f
                for f in extraction.unclear
                if unclear_mentioned(f, msg)
            ],
        }
    )

    if tidied.message_type not in ("off_topic", "non_english"):
        tidied = recover_stated(country_as_region(tidied, msg), msg)

    if pending == "accommodation_budget_amount":
        tidied = answer_accommodation(tidied, msg)
    else:
        tidied = answer_number(tidied, msg, asked)

    return recover_currency(answer_nationality(tidied, msg, asked), msg)


def question_mentioned(
    question: str,
    msg: Message
) -> bool:

    if not msg.is_question():
        return False

    words = {
        w
        for w in re.findall(r"\w+", question.lower())
        if len(w) > 2
    } - STOP_WORDS

    return bool(words & msg.words)


# --- Questions about another place --------------------------------------------


_WANTS_CHANGE = re.compile(
    r"\binstead\b|\blet'?s\b|\b(?:switch|change|move)(?: it| this| (?:the|my|our) (?:trip|city|destination))? to\b"
    r"|(?:'d|\bwould) rather (?:go|do|visit|have|be|see)\b"
)

# "I hear Rome is cheaper, is that true?" says something about Rome, not about the trip
_HEARSAY = {"hear", "heard", "read", "told", "said", "says", "wonder", "wondering", "curious", "know", "think"}


def asks_to_go(place: str, msg: Message) -> bool:
    """Whether the message wants this place for the trip, and doesn't only ask about it."""
    text = msg.text.replace("’", "'")

    if _WANTS_CHANGE.search(text):
        return True

    name = re.escape(place.lower())

    # "what about Rome?" and "can we go to Rome?", but not "can we go to Rome by train?"
    if re.search(
        rf"\b(?:what about|how about|(?:can|could|shall|should) (?:we|i|you) [\w ]{{0,20}}?)(?: ?to)? ?{name}"
        r"(?:, [a-z ]+)?(?: then| please)?\s*(?:[?.!]|$)",
        text
    ):
        return True

    # "Make it Rome. Is it nice?" and "we're going to Rome, is it nice?"
    for clause in re.findall(r"[^,;.!?]+[,;.!?]?", text):
        words = re.findall(r"\w+", clause)
        if (
            len(words) > 1
            and not clause.endswith("?")
            and words[0] not in QUESTION_WORDS | {"in", "for", "about"}
            and not set(words) & _HEARSAY
            and re.search(rf"\b{name}\b", clause)
        ):
            return True

    return False


def only_asks_about_place(updates: dict, spec, msg: Message) -> bool:
    """Whether the place in these updates is another one than the trip's, and only asked about."""
    region, country = updates.get("region"), updates.get("country")

    try:
        same_country = not country or not spec.country or normalize_country(country) == spec.country
    except ValueError:
        return False  # merge explains what is wrong with it

    same_region = not region or not spec.region or region.strip().lower() == spec.region.lower()

    if same_country and same_region:
        return False

    return msg.is_question() and not any(asks_to_go(place, msg) for place in (region, country) if place)


_NOT_A_PLACE = {
    "i", "we", "you", "me", "my", "it", "not", "no", "any", "anywhere", "don", "sure", "whatever", "idea",
}


def _is_place_name(msg: Message, asked: bool) -> bool:
    """Whether a message of three or more words can be a name alone, such as "Rio de Janeiro"."""
    words = msg.raw_words

    if len(words) > 5 or any(w.isdigit() for w in words) or msg.words & _NOT_A_PLACE:
        return False

    # without our question, only the capitals show that it is a name
    return asked or words[0][0].isupper() and words[-1][0].isupper()


def is_whole_message(
    value: str,
    msg: Message
) -> bool:

    words = re.findall(
        r"\w+",
        value.lower()
    )

    return (
        len(words) >= 3
        and words == re.findall(r"\w+", msg.text)
    )


def either_or(
    value: float,
    msg: Message
) -> list[str] | None:

    n = str(
        int(value)
        if float(value).is_integer()
        else value
    )

    for a, b in re.findall(
        r"(\d[\d.]*k?)\s*(?:or|/)\s*(\d[\d.]*k?)",
        msg.text
    ):
        if n in (a, b):
            return [a, b]

    return None