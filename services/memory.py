"""Long-Term Memory: what is kept about a traveller between trips."""

import asyncio
import hashlib
from collections.abc import Iterable
from datetime import date
from typing import Any, Literal, Protocol
from weakref import WeakValueDictionary

from pydantic import BaseModel, ConfigDict, Field

from schemas.trip import Currency, Interest, TripSpec

# What a new trip starts with. A remembered currency would silently turn "1000" into 1000 EUR.
TRIP_PREFERENCES = ("guest_nationality", "hotel_stars", "min_review_score", "interests")
MAX_TRIPS = 20
MAX_NOTES = 20

Diet = Literal["vegetarian", "vegan", "halal", "kosher", "gluten-free"]
Pace = Literal["relaxed", "packed"]


class PastTrip(BaseModel):
    """A confirmed trip. Never its budget or who came along."""

    country: str
    region: str | None = None
    start_date: date | None = None
    num_days: int | None = None
    # which chat planned it, so that changing a confirmed trip doesn't make it two trips
    chat: str = ""


class TravelPreferences(BaseModel):
    """What is remembered about one traveller. The first fields are named as in TripSpec."""

    model_config = ConfigDict(extra="forbid")

    guest_nationality: str | None = None
    budget_currency: Currency | None = None
    hotel_stars: int | None = Field(default=None, ge=1, le=5)
    min_review_score: float | None = Field(default=None, ge=0, le=10)
    interests: list[Interest] = Field(default_factory=list)
    diets: list[Diet] = Field(default_factory=list)
    cuisines: list[str] = Field(default_factory=list)
    pace: Pace | None = None
    trips: list[PastTrip] = Field(default_factory=list)  # newest last
    # anything that fits no field, such as "prefers quiet streets"
    notes: list[str] = Field(default_factory=list)
    # false after "forget my data": then nothing is saved until the traveller asks for it
    enabled: bool = True

    def is_empty(self) -> bool:
        return self.model_dump(exclude={"enabled"}) == TravelPreferences().model_dump(exclude={"enabled"})


class MemoryStore(Protocol):
    """One traveller's memory. `user_id` always comes from the login, never from a request body.

    An implementation must use `user_id` in every read and write, so that travellers can never
    see each other's memories.
    """

    async def retrieve(self, user_id: str) -> TravelPreferences | None:
        """What is known about this traveller, or None for someone new."""
        ...

    async def save(self, user_id: str, preferences: TravelPreferences) -> None:
        """Replace everything that is known about this traveller."""
        ...


def trip_preferences(preferences: TravelPreferences | dict | None) -> dict[str, Any]:
    """The remembered values that a new trip can start with, named as in TripSpec."""
    if not preferences:
        return {}
    if isinstance(preferences, dict):
        preferences = TravelPreferences(**preferences)
    return {
        name: value for name in TRIP_PREFERENCES
        if (value := getattr(preferences, name)) not in (None, [])
    }


class TravellerMemory:
    """The rules around a store: what a trip teaches, and nothing more after "forget my data"."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store
        # reading and saving must not mix with "forget my data" from another tab
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def _lock(self, user_id: str) -> asyncio.Lock:
        return self._locks.setdefault(user_id, asyncio.Lock())

    async def recall(self, user_id: str) -> TravelPreferences:
        return await self._store.retrieve(user_id) or TravelPreferences()

    async def turn_on(self, user_id: str) -> TravelPreferences:
        return await self.change(user_id, {}, turn_on=True)

    async def change(self, user_id: str, changes: dict, turn_on: bool = False) -> TravelPreferences:
        """Change only these values; None or [] removes one. Does nothing while memory is off."""
        lock = self._lock(user_id)
        async with lock:
            return await self._change(user_id, changes, turn_on)

    async def _change(self, user_id: str, changes: dict, turn_on: bool = False) -> TravelPreferences:
        before = await self.recall(user_id)
        if not before.enabled and not turn_on:
            return before
        after = TravelPreferences(**{**before.model_dump(), **changes, "enabled": True})
        if after != before:
            await self._store.save(user_id, after)
        return after

    async def learn(
        self, user_id: str, spec: TripSpec, recalled: Iterable[str] = (), session_id: str = ""
    ) -> TravelPreferences:
        """Keep the preferences of a confirmed trip, and that it was planned.

        `recalled` is what this chat started with: a value that the traveller dropped since then
        ("any hotel is fine") is forgotten. Values still marked as assumed are known already.
        """
        changes: dict[str, Any] = {}
        for name in TRIP_PREFERENCES:
            value = getattr(spec, name)
            if value in (None, []):
                if name in recalled:
                    changes[name] = [] if name == "interests" else None
            elif name not in spec.from_memory:
                changes[name] = value

        lock = self._lock(user_id)
        async with lock:
            if spec.country:
                trips = (await self.recall(user_id)).trips
                changes["trips"] = [t.model_dump() for t in _with_trip(trips, spec, session_id)]
            return await self._change(user_id, changes)

    async def add_notes(self, user_id: str, notes: Iterable[str]) -> list[str]:
        """Keep what fits no other field. Returns only the new ones, or nothing while memory is off."""
        lock = self._lock(user_id)
        async with lock:
            saved = await self.recall(user_id)
            known = {note.casefold() for note in saved.notes}
            new = [note for note in notes if note.casefold() not in known]
            if not saved.enabled or not new:
                return []
            await self._change(user_id, {"notes": [*saved.notes, *new][-MAX_NOTES:]})
            return new

    async def forget(self, user_id: str) -> None:
        """Delete everything, and only keep that nothing may be remembered."""
        lock = self._lock(user_id)
        async with lock:
            await self._store.save(user_id, TravelPreferences(enabled=False))


def _with_trip(trips: list[PastTrip], spec: TripSpec, session_id: str) -> list[PastTrip]:
    trip = PastTrip(
        country=spec.country, region=spec.region, start_date=spec.start_date, num_days=spec.num_days,
        chat=hashlib.sha256(session_id.encode()).hexdigest()[:12] if session_id else "",
    )
    for i, old in enumerate(trips):
        same_chat = trip.chat and old.chat == trip.chat
        if same_chat or old.model_dump(exclude={"chat"}) == trip.model_dump(exclude={"chat"}):
            return [*trips[:i], trip, *trips[i + 1:]]
    return [*trips, trip][-MAX_TRIPS:]
