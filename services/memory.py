"""Where Long-Term Memory plugs in. Nothing is remembered yet; see docs/long-term-memory.md."""

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from schemas.trip import Currency, Interest


class TravelPreferences(BaseModel):
    """What may be remembered about one traveller. The first fields are named as in TripSpec."""

    model_config = ConfigDict(extra="forbid")

    guest_nationality: str | None = None
    budget_currency: Currency | None = None
    hotel_stars: int | None = Field(default=None, ge=1, le=5)
    min_review_score: float | None = Field(default=None, ge=0, le=10)
    interests: list[Interest] = Field(default_factory=list)
    # anything that fits no field, such as "prefers quiet streets"
    notes: list[str] = Field(default_factory=list)


class MemoryStore(Protocol):
    """One traveller's memory. `user_id` always comes from the login, never from a request body.

    An implementation must use `user_id` in every read and write, so that travellers can never
    see each other's memories.
    """

    async def retrieve(self, user_id: str) -> TravelPreferences | None:
        """What is known about this traveller, or None for someone new."""
        ...

    async def save(self, user_id: str, preferences: TravelPreferences) -> None:
        """Replace what is known about this traveller."""
        ...

    async def forget(self, user_id: str) -> None:
        """Delete everything known about this traveller."""
        ...
