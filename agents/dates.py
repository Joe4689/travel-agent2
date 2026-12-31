"""Work out "tomorrow", "next Friday" and "in two weeks" here: the model gets them wrong."""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from agents.grounding import _COUNT, MONTH_NAMES, QUESTION_WORDS, Message, _number, _statements, date_mentioned

WEEKDAYS = {date(2024, 1, 1 + i).strftime("%A").lower(): i for i in range(7)}  # Monday is 0
# not "mon", "sat" and "sun", which are ordinary words too
WEEKDAYS |= {"tue": 1, "tues": 1, "wed": 2, "thu": 3, "thur": 3, "thurs": 3, "fri": 4}

SATURDAY = 5

_WEEKDAY = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
_MONTH = "|".join([*MONTH_NAMES, *(m[:3] for m in MONTH_NAMES)])

_PHRASE = re.compile(
    r"\b(?:"
    r"(?P<overmorrow>day after tomorrow)"
    rf"|in (?P<count>{_COUNT}|an?) (?P<unit>day|week)s?"
    rf"|(?P<count_from>{_COUNT}|an?) (?P<unit_from>day|week)s? from (?P<base>today|now|tomorrow)"
    r"|(?P<near>today|tomorrow)"
    rf"|next week (?:on )?(?P<day_next_week>{_WEEKDAY})"
    rf"|(?:(?P<which>next|this coming|this|coming) )?(?P<day>{_WEEKDAY})(?P<next_week>,? next week)?"
    r"|(?P<which_weekend>next|this coming|this|coming) weekend"
    # "Friday 8 January" and "Friday the 8th" are dates of their own
    rf")\b(?!'|’| after\b|,? (?:{_MONTH})\b"
    rf"|,? (?:the )?\d\d?(?:(?:st|nd|rd|th)\b|[-/.]\d| (?:of )?(?:{_MONTH})\b))"
)

# "every Friday" and "I'll know by tomorrow" are not when the trip starts
_NOT_A_START = re.compile(r"\b(?:last|past|every|each|good|black|not|after|before|by|except|since) (?:the )?$")

_END = re.compile(r"\b(?:until|till|return(?:s|ing)?|back|home|ends?|ending)(?: on)?(?: the)? $")
_RANGE_END = re.compile(r"(?:\b(?:to|through|thru|and)|[-–—]) ?$")
# "Friday or Saturday" and "in a week or two" leave the day open
_OR = re.compile(rf" or (?:so|\w*two|three|\d+|maybe|the|a|next|this|{_WEEKDAY})\b")
_DATE_BEFORE = re.compile(rf"\d(?:st|nd|rd|th)\b|\b(?:{_MONTH})\b|\d[-/.]\d")


@dataclass
class RelativeDates:
    start: list[date] = field(default_factory=list)  # two when "next Friday" could be either
    certain: bool = False  # clearly a travel date, even when the model reported none
    end: re.Match | None = None


def _coming(weekday: int, after: date) -> date:
    """The first such weekday after this date."""
    return after + timedelta(days=(weekday - after.weekday() - 1) % 7 + 1)


def _in_next_week(weekday: int, today: date) -> date:
    return today + timedelta(days=7 - today.weekday() + weekday)


def _resolve(match: re.Match, today: date) -> list[date]:
    if match["overmorrow"]:
        return [today + timedelta(days=2)]
    if match["near"]:
        return [today + timedelta(days=match["near"] == "tomorrow")]
    if match["count"] or match["count_from"]:
        count = _number(match["count"] or match["count_from"])
        week = (match["unit"] or match["unit_from"]) == "week"
        return [today + timedelta(days=count * (7 if week else 1) + (match["base"] == "tomorrow"))]
    if match["day_next_week"]:
        return [_in_next_week(WEEKDAYS[match["day_next_week"]], today)]

    weekend = match["which_weekend"]
    weekday = SATURDAY if weekend else WEEKDAYS[match["day"]]
    which = weekend or match["which"]

    if match["next_week"]:
        return [_in_next_week(weekday, today)]
    if which == "next":
        return list(dict.fromkeys([_coming(weekday, today), _in_next_week(weekday, today)]))
    if which and (weekday == today.weekday() or weekend and today.weekday() > SATURDAY):
        return [today]
    return [_coming(weekday, today)]


def relative_dates(msg: Message, today: date) -> RelativeDates:
    found = RelativeDates()
    text = " ".join(msg.text.split())
    open_day = False

    for match in _PHRASE.finditer(text):
        before = text[:match.start()]

        if _END.search(before) or (
            _RANGE_END.search(before) and (found.start or _DATE_BEFORE.search(before))
        ):
            found.end = found.end or match
        elif _OR.match(text[match.end():]):
            open_day = True
        elif not found.start and not open_day and not _NOT_A_START.search(before):
            found.start = _resolve(match, today)
            found.certain = bool(match["which"] or match["which_weekend"]) or match[0] == text.strip(" .!")

    return found


def relative_end(match: re.Match, start: date, today: date) -> date:
    """"From Friday to Sunday" ends on the Sunday after that Friday."""
    if match["day"]:
        return _coming(WEEKDAYS[match["day"]], start)
    if match["which_weekend"]:
        return _coming(SATURDAY + 1, start)
    return _resolve(match, today)[-1]


def names_a_full_date(msg: Message) -> bool:
    """Whether a month or a date in numbers is written, not only "the 10th"."""
    return bool(
        msg.has(*MONTH_NAMES, *(m[:3] for m in MONTH_NAMES))
        or re.search(r"\d{4}-\d\d?-\d\d?|(?<![\d.])\d\d?[/.]\d\d?(?:[/.]\d{2,4})?(?![\d.])", msg.text)
    )


# --- A month without a day ----------------------------------------------------

# "we may go" is not a month
_MAY = re.compile(r"\b(?:in|early|late|mid|during|for|of|around|about|next|this|maybe|and|or)[ -]may\b|\bmay 20\d\d|^may\b[ .!]*$")
# months that are not about this trip
_OTHER_TIME = re.compile(r"\blast (?:year|time|january|february|march|april|may|june|july|august|september|october|"
                         r"november|december)\b|\bago\b|\bbirthday\b")
_DAY_AND_MONTH = re.compile(rf"\d(?:st|nd|rd|th)? (?:of )?(?:{_MONTH})\b|\b(?:{_MONTH})\.? (?:the )?\d\d?(?!\d)")
_NEXT_MONTH = re.compile(r"\b(?:(?P<this>this)|next) month\b")


def typed_year(text: str, today: date) -> int | None:
    """The year in "3 May 2027". The 2000 in "from May 3, 2000 euro" is money."""
    for match in re.finditer(r"(?<![\w.])(?P<before>[$€£] ?|(?:budget|under|max) )?(?P<year>20\d\d)\b(?P<after> ?[$€£]| ?[a-z]+)?", text):
        year = int(match["year"])
        money = match["before"] or Message(match["after"] or "").mentioned_currencies()
        if not money and abs(year - today.year) <= 10:
            return year
    return None


def months_named(msg: Message, today: date) -> set[date]:
    """The first days of the months that the message says, leaving out questions."""
    text = _statements(msg)

    if _OTHER_TIME.search(text):
        return set()

    year = typed_year(text, today)
    found = set()

    for month, name in enumerate(MONTH_NAMES, start=1):
        if _MAY.search(text) if name == "may" else re.search(rf"\b(?:{name}|{name[:3]})\b", text):
            next_time = today.year + (month < today.month)
            found.add(date(year or next_time, month, 1))

    for match in _NEXT_MONTH.finditer(text):
        first = today.replace(day=1)
        found.add(first if match["this"] else (first + timedelta(days=32)).replace(day=1))

    return found


def month_without_day(msg: Message, today: date) -> bool:
    return bool(months_named(msg, today)) and not _DAY_AND_MONTH.search(msg.text)


def next_with_day(day: int, after: date) -> date:
    """The first date on or after this one that falls on the given day of a month."""
    while after.day != day:
        after += timedelta(days=1)
    return after


# --- Moving the trip to another time ------------------------------------------

PERIODS = {
    "next week": "next week", "christmas": "Christmas", "xmas": "Christmas", "easter": "Easter",
    "new year": "New Year", "holidays": "the holidays", "summer": "the summer", "winter": "the winter",
    "autumn": "the autumn", "spring": "the spring", "fall": "the fall",
}
_WHEN = (
    r"(?:(?:in|over|at|during|for|around|on|to|until|till|the|next|this) )*"
    rf"(?P<period>next week|tomorrow|(?:next|this|coming) (?:weekend|{_WEEKDAY})|christmas|xmas|easter|"
    r"new year|holidays|summer|winter|autumn|"
    # "spring" and "fall" are ordinary words too
    r"(?:(?<=in )|(?<=the )|(?<=next )|(?<=this )|(?<=to ))(?:spring|fall)|(?<!\ba )(?:spring|fall)(?= instead))(?:'s(?: eve| day)?)?\b"
)
_WHEN_ENDS = r"(?=\s*(?:$|[.,;!?]|(?:instead|please|then|maybe|with|because|and|but|so)\b))"
_NEW_TIME = [re.compile(pattern) for pattern in (
    rf"^(?:(?:i|we)(?:'d like| want) |let's do )?{_WHEN}(?:,? (?:instead|please|then))*[ .!?]*$",
    rf"^{_WHEN} (?:would be|is|works|sounds|suits us) better\b",
    r"\b(?:go|travel|leave|fly|come|start|visit|move|change|switch|shift|push|postpone|delay|reschedule|make)"
    rf"(?: (?:it|the|our|my|trip|holiday|dates?|start|to|there|that|them|this))* {_WHEN}{_WHEN_ENDS}",
    rf"\b(?:what|how) about (?:going |travell?ing )?{_WHEN}{_WHEN_ENDS}",
    rf"\b{_WHEN}(?: \w+){{0,2}} instead\b(?! of\b)",
    rf"\binstead,? {_WHEN}{_WHEN_ENDS}",
)]
_FILLERS = re.compile(r"^(?:(?:and|so|no|ok|okay|hmm|actually|maybe|perhaps|sorry|yes|please|well)\b,? ?)+")
_SUGGESTION = re.compile(
    r"(?:(?:can|could|shall|may) (?:we|i)|(?:what|how) about|what if we|(?:is|would) it (?:be )?possible)\b"
)


def moved_to(msg: Message) -> str | None:
    """The time that the traveller now wants to go: "next week" in "Next week instead"."""
    text = " ".join(msg.text.replace("’", "'").split())

    for sentence in re.split(r"(?<=[.!?]) ", text):
        sentence = _FILLERS.sub("", sentence)
        first = re.match(r"\w+", sentence)

        # "is it crowded at Christmas?" moves nothing, and "summer or winter" is still open
        if re.search(r"\bor\b", sentence) or (
            sentence.endswith("?") and first and first[0] in QUESTION_WORDS and not _SUGGESTION.match(sentence)
        ):
            continue

        for pattern in _NEW_TIME:
            match = pattern.search(sentence)
            if match and not re.search(r"(?:\bnot|\bnever|n't)\b[^,.;]*$", sentence[:match.start("period")]):
                return match["period"]

    return None


def next_monday(today: date) -> date:
    return _in_next_week(0, today)


def next_christmas(today: date) -> date:
    return date(today.year + (today > date(today.year, 12, 25)), 12, 25)


def weekday_in_week(msg: Message, monday: date) -> date | None:
    """The day that "Tuesday" means, once we know the week."""
    named = {WEEKDAYS[name] for name in re.findall(rf"\b(?<!this )({_WEEKDAY})\b", msg.text)}
    return monday + timedelta(days=named.pop()) if len(named) == 1 else None


# --- Answers to "which one?" --------------------------------------------------

_ORDINALS = {
    "first": 0, "former": 0, "earlier": 0, "sooner": 0,
    "second": 1, "latter": 1, "later": 1, "last": 1,
}
_PICK = re.compile(rf"\b({'|'.join(_ORDINALS)}) (?:one|option|date|choice)\b")


def picked(msg: Message) -> int | None:
    """0 for "the first one" and 1 for "the second one"."""
    text = " ".join(re.findall(r"\w+", msg.text))
    match = _PICK.search(text) or re.fullmatch(rf"(?:the )?({'|'.join(_ORDINALS)})", text)
    return _ORDINALS[match[1]] if match else None


def picked_date(options: list[date], msg: Message, today: date) -> date | None:
    """Which of the dates that we asked about the message means."""
    if len(options) < 2:
        return None

    index = picked(msg)
    if index is not None:
        return options[index]

    said = relative_dates(msg, today).start
    if len(said) == 1 and said[0] in options:
        return said[0]

    short = len(msg.raw_words) <= 3
    if not (short or names_a_full_date(msg) or re.search(r"\d(?:st|nd|rd|th)\b", msg.text)):
        return None

    named = [
        option for option in options
        if date_mentioned(option, msg) and re.search(rf"\b{option.day}(?:st|nd|rd|th)?\b", msg.text)
    ]
    return named[0] if len(named) == 1 else None
