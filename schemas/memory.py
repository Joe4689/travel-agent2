from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas.country import normalize_nationality
from schemas.trip import Interest
from agents.traveller_facts import CUISINES
from services.memory import MAX_NOTES, Diet, Pace, TravelPreferences


class SavedPreferences(BaseModel):
    """The part of services/memory.py TravelPreferences that the traveler can edit."""

    model_config = ConfigDict(extra="forbid")

    guest_nationality: str | None = None
    hotel_stars: int | None = Field(default=None, ge=1, le=5)
    min_review_score: float | None = Field(default=None, ge=0, le=10)
    interests: list[Interest] = Field(default_factory=list)
    diets: list[Diet] = Field(default_factory=list)
    cuisines: list[str] = Field(default_factory=list)
    pace: Pace | None = None
    # what fits nowhere else, in the traveler's words
    notes: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list, max_length=MAX_NOTES)

    @field_validator("guest_nationality")
    @classmethod
    def _nationality(cls, value: str | None) -> str | None:
        return None if value is None else normalize_nationality(value)

    @field_validator("cuisines")
    @classmethod
    def _cuisines(cls, value: list[str]) -> list[str]:
        unknown = [c for c in value if c.lower() not in CUISINES]
        if unknown:
            raise ValueError(f"Unknown cuisine: {', '.join(unknown)}")
        return list(dict.fromkeys(CUISINES[c.lower()] for c in value))


class SavedTrip(BaseModel):
    country: str
    region: str | None
    start_date: date | None
    num_days: int | None


class MemoryResponse(BaseModel):
    enabled: bool
    preferences: SavedPreferences
    trips: list[SavedTrip]  # newest last

    @classmethod
    def of(cls, saved: TravelPreferences) -> "MemoryResponse":
        return cls(
            enabled=saved.enabled,
            preferences=SavedPreferences(**{n: getattr(saved, n) for n in SavedPreferences.model_fields}),
            trips=[SavedTrip(**trip.model_dump(exclude={"chat"})) for trip in saved.trips],
        )


class MemoryChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    preferences: SavedPreferences | None = None
