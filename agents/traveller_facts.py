"""What travellers say about themselves that the trip form has no field for: food and pace.

Read by Python, so it costs no extra model call and can't be made up.
"""

import re
from dataclasses import dataclass, field

DIETS = {
    "vegetarian": r"veg[ei]t[ae]r[ie]ans?|veggie|(?:don't|dont|do not|never) eat meat",
    "vegan": r"vegans?",
    "halal": r"hal+al",
    "kosher": r"kosher",
    "gluten-free": r"gluten[- ]?free|c(?:o)?eliacs?|gluten intoleran(?:t|ce)|(?:can't|cant|cannot|don't|dont) eat gluten",
}
_DIET = {name: re.compile(rf"\b(?:{pattern})\b") for name, pattern in DIETS.items()}

# as Geoapify writes them; a dish stands for the restaurants that serve it
CUISINES = {
    **{name: name for name in (
        "italian", "japanese", "chinese", "indian", "thai", "mexican", "turkish", "lebanese", "greek",
        "spanish", "french", "korean", "vietnamese", "egyptian", "moroccan", "syrian", "american",
        "mediterranean", "asian", "seafood", "sushi", "pizza", "burger", "steak",
    )},
    "burgers": "burger", "pasta": "italian", "tacos": "mexican", "ramen": "japanese", "fish": "seafood",
    "italien": "italian", "japaneese": "japanese", "chineese": "chinese",
}
_FOOD = "|".join(sorted(CUISINES, key=len, reverse=True))
_CUISINE = re.compile(
    r"\b(?:love|loves|luv|like|likes|prefer|enjoy|adore|crazy about|fan of|"
    r"favou?rite (?:food|cuisine)(?: is| are|:)?)"
    rf"(?: \w+){{0,3}}? (?P<first>{_FOOD})\b(?P<more>(?:(?:,| and| &| or) ?(?:{_FOOD})\b)*)"
    r"(?P<kind> (?:food|cuisine|restaurants?|dishes))?"
)
# "I love italian museums" is not about food; a dish says enough by itself
_DISHES = {"seafood", "sushi", "pizza", "burger", "burgers", "steak", "pasta", "tacos", "ramen", "fish"}

_PACE = {
    "relaxed": re.compile(
        r"\b(?:relax(?:ed|ing)?|slow|calm|chill(?:ed)?|easy)(?: \w+)? (?:pace|trip|holiday|vacation|days?|mornings?)\b"
        r"|\b(?:don't|dont|do not|hate) (?:like |want )?(?:to )?(?:rush(?:ing)?|be rushed|busy days)\b"
        r"|\bnot too (?:busy|packed|rushed)\b|\btake it (?:slow|easy)\b"
    ),
    "packed": re.compile(
        r"\b(?:packed|busy|full) (?:days?|schedule|trip|itinerary)\b|\bsee as much as (?:possible|we can|i can)\b"
    ),
}
_NOT = re.compile(
    r"\b(?:not|no longer|never|isn't|aren't|ain't|don't|dont|do not|didn't|stopped|hate|dislike|without)\b"
)
# somebody else's diet is not the traveller's
_OTHERS = re.compile(
    r"\b(?:my|our) (?:\w+ )?(?:wife|husband|partner|friends?|girlfriend|boyfriend|kids?|child(?:ren)?|sons?|"
    r"daughters?|mother|mom|mum|father|dad|parents?|sister|brother|boss)\b|\b(?:he|she|they)(?:'s| is| are| eats?)\b"
)


# "my wife is vegan but i eat halal": from here it is about the traveller again
_BACK_TO_ME = re.compile(r"(?:,|\band|\bbut)\s+(?=(?:i|im|i'm|ive|i've|we|we're|both of us)\b)")


def _about_the_traveller(clause: str) -> str:
    other = _OTHERS.search(clause)
    if not other:
        return clause
    before, after = clause[:other.start()], clause[other.end():]
    if re.search(r"\b(?:for|because|since)\s*$", before):  # "vegan food for my wife"
        before = ""
    back = _BACK_TO_ME.search(after)
    return f"{before} , {_about_the_traveller(after[back.end():]) if back else ''}"


@dataclass
class Facts:
    diets: list[str] = field(default_factory=list)
    no_diets: list[str] = field(default_factory=list)
    cuisines: list[str] = field(default_factory=list)
    pace: str | None = None

    def __bool__(self) -> bool:
        return bool(self.diets or self.no_diets or self.cuisines or self.pace)

    def changes(self, saved) -> dict:
        """The new values for services/memory.py TravelPreferences."""
        diets = [d for d in saved.diets if d not in self.no_diets]
        changes = {}
        if self.diets or self.no_diets:
            changes["diets"] = list(dict.fromkeys([*diets, *self.diets]))
        if self.cuisines:
            changes["cuisines"] = list(dict.fromkeys([*saved.cuisines, *self.cuisines]))
        if self.pace:
            changes["pace"] = self.pace
        return changes

    def in_words(self) -> str:
        parts = [f"{d} food" for d in self.diets]
        parts += [f"no longer {d} food" for d in self.no_diets]
        if self.cuisines:
            parts.append(f"you like {' and '.join(self.cuisines)} food")
        if self.pace:
            parts.append(f"{self.pace} days")
        return ", ".join(parts)


def traveller_facts(message: str) -> Facts:
    facts = Facts()
    text = " ".join(message.lower().replace("’", "'").split())

    for clause in re.findall(r"[^.!?;\n]+[.!?;\n]?", text):
        # "is the food halal there?" is a question about the place
        if clause.endswith("?"):
            continue
        clause = _about_the_traveller(clause)

        for name, pattern in _DIET.items():
            for match in pattern.finditer(clause):
                near = clause[max(0, match.start() - 20):match.start()].split(",")[-1].split(" but ")[-1]
                (facts.no_diets if _NOT.search(near) else facts.diets).append(name)

        for match in _CUISINE.finditer(clause):
            if _NOT.search(clause[max(0, match.start() - 12):match.start()]):
                continue
            words = re.findall(rf"\b(?:{_FOOD})\b", match["first"] + (match["more"] or ""))
            facts.cuisines += [CUISINES[w] for w in words if match["kind"] or w in _DISHES]

        for name, pattern in _PACE.items():
            if pattern.search(clause):
                facts.pace = name

    facts.diets = [d for d in dict.fromkeys(facts.diets) if d not in facts.no_diets]
    facts.no_diets = list(dict.fromkeys(facts.no_diets))
    facts.cuisines = list(dict.fromkeys(facts.cuisines))
    return facts
