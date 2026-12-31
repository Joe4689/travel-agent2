import asyncio
import logging
import json
from datetime import timedelta
from decimal import Decimal
from functools import lru_cache
from time import monotonic
from weakref import WeakValueDictionary

from agents.graph import ACCOMMODATION, build_graph, note_shown_reply, run_turn
from agents.reply import describe_rooms, hotel_question, show_number
from core.cache import TTLCache
from core.config import Settings
from schemas.chat import ChatRequest, ChatResponse
from schemas.country import get_country_code
from schemas.trip import TripSpec, ALLOWED_CURRENCIES
from services import hotel_recommendations
from services.hotel_recommendations import (
    HOTELS_SEARCHED,
    CitySelectionError,
    HotelSearchError,
    HotelSearchOutcome,
    find_hotels,
    room_occupancies,
)
from services.llm_client import OllamaClient
from services.hotel_reranker import rerank_hotels
from services.memory import MemoryStore
from services.session_store import SessionStore

logger = logging.getLogger(__name__)

# a "thanks" after confirming shows the same offers instead of searching again
SEARCH_CACHE_SECONDS = 10 * 60

# how long an unrelated question can still bring back the offers on screen
SHOWN_SECONDS = 60 * 60

# seconds; a slow memory must not hold up the first answer
MEMORY_TIMEOUT = 3.0

# LiteAPI sometimes says "no availability" by mistake, so ask once more
EMPTY_SEARCH_DELAY = 1.0  # seconds

ERROR_REPLY = "Sorry, something went wrong on my side. Please try again."

ROOMS_NEEDED_REPLY = hotel_question(["rooms"], None)

ONE_DAY_REPLY = (
    "Trip confirmed. A one-day trip has no overnight stay, "
    "so there are no hotels to search for."
)

SEARCH_FAILED_REPLIES = {
    "timeout": (
        "Trip confirmed, but the hotel provider timed out. "
        "Please try again in a moment."
    ),
    "rejected": (
        "Trip confirmed, but the hotel provider couldn't process this search. "
        "Please check your destination, dates, currency and room setup."
    ),
    "provider": (
        "Trip confirmed, but I couldn't complete the hotel search."
    ),
}


@lru_cache(maxsize=2)
def _supported_hotel_currencies(day: int) -> frozenset[str]:
    """Retrieve and cache currencies supported by LiteAPI."""

    response = hotel_recommendations.call_liteapi(
        "/data/currencies"
    )

    if not isinstance(response, dict) or response.get("error"):
        raise HotelSearchError(
            "provider",
            "Could not retrieve supported currencies."
        )

    rows = response.get("data")

    if not isinstance(rows, list) or not rows:
        raise HotelSearchError(
            "provider",
            "The currency directory is unavailable."
        )

    currencies = set()

    for item in rows:
        if not isinstance(item, dict):
            raise HotelSearchError(
                "provider",
                "Invalid currency directory."
            )

        code = item.get("code")

        if not isinstance(code, str):
            raise HotelSearchError(
                "provider",
                "Invalid currency code."
            )

        code = code.strip().upper()

        if (
            len(code) != 3
            or not code.isascii()
            or not code.isalpha()
        ):
            raise HotelSearchError(
                "provider",
                "Invalid currency code."
            )

        currencies.add(code)

    supported = currencies.intersection(ALLOWED_CURRENCIES)

    if not supported:
        raise HotelSearchError(
            "provider",
            "No compatible hotel currencies were found."
        )

    return frozenset(supported)


def get_supported_hotel_currencies() -> frozenset[str]:
    return _supported_hotel_currencies(
        int(monotonic() // 86400)
    )


def unsupported_currency_reply(
    currency: str,
    city: str,
    supported: frozenset[str],
) -> str:
    """Ask the traveller for a supported currency."""

    preferred = ["USD", "EUR", "GBP", "EGP", "AED", "JPY"]

    examples = [
        code for code in preferred
        if code in supported
    ][:3]

    if not examples:
        examples = sorted(supported)[:3]

    suggestions = ", ".join(examples)

    return (
        f"I can help you find hotels in {city}, but hotel prices "
        f"are currently unavailable in {currency}. "
        f"Please provide your total trip budget and accommodation "
        f"budget in a supported currency, such as {suggestions}. "
        "I won't automatically convert your budget."
    )


def suggestions(spec: TripSpec) -> str:
    """What the traveller could change when nothing was found."""
    ideas = [
        f"an accommodation budget above {show_number(spec.accommodation_total())} {spec.budget_currency}"
    ]

    if spec.hotel_stars:
        ideas.append(f"a different star rating than {spec.hotel_stars}")

    if spec.min_review_score:
        ideas.append(f"a review score below {spec.min_review_score:g}")

    ideas.append("other dates")

    return f" You could try {', '.join(ideas[:-1])} or {ideas[-1]}."


def search_reply(outcome: HotelSearchOutcome, spec: TripSpec) -> str:
    rooms = describe_rooms(spec.rooms)

    left_out = (
        f" {outcome.unverified} other hotel(s) were left out because I couldn't verify "
        "a complete price for all your rooms."
        if outcome.unverified
        else ""
    )

    if outcome.missing_details:
        left_out += (
            f" {outcome.missing_details} more hotel(s) fit your budget, "
            "but I couldn't load their details."
        )

    if outcome.hotels:
        return (
            f"Trip confirmed. I found {len(outcome.hotels)} matching hotel offer(s). "
            f"Each price is the full-stay total for {rooms}, including any charges "
            f"paid at the hotel.{left_out}"
        )

    if outcome.verified:
        return (
            f"Trip confirmed. I found no hotel offers "
            f"that fit your filters.{left_out}{suggestions(spec)}"
        )

    if outcome.unverified:
        return (
            "Trip confirmed. Some hotels returned offers for your rooms, "
            "but I couldn't verify a complete price for them "
            "(every room covered, a known currency and all charges "
            "paid at the hotel), so I haven't listed them."
        )

    return (
        f"Trip confirmed. I found no hotels with availability "
        f"for {rooms} on these dates. You could try other dates, another room split or a nearby city."
    )


class ChatService:
    def __init__(
        self,
        graph,
        store: SessionStore | None = None,
        *,
        reranker_client: OllamaClient | None = None,
        reranker_timeout: float = 30.0,
        memory: MemoryStore | None = None,
    ) -> None:

        self.graph = graph
        self.store = store

        # Long-Term Memory; without it, every chat starts from nothing
        self._memory = memory

        # AI hotel reranker configuration
        self._reranker = reranker_client
        self._reranker_timeout = reranker_timeout

        # one lock per session; a lock goes away once nobody holds it
        self._locks: WeakValueDictionary[str, asyncio.Lock] = (
            WeakValueDictionary()
        )

        self._searches = TTLCache(
            ttl=SEARCH_CACHE_SECONDS,
            max_size=200
        )

        # the offers each chat saw last, for answers that don't search again
        self._shown = TTLCache(
            ttl=SHOWN_SECONDS,
            max_size=200
        )

    async def handle(
        self,
        request: ChatRequest,
        user_id: str | None = None
    ) -> ChatResponse:
        """Answer one message. The same session ID from another user is another chat.

        `user_id` is the logged-in account; only scripts and tests leave it out.
        """

        thread_id = (
            f"{user_id}:{request.session_id}"
            if user_id
            else request.session_id
        )

        lock = self._locks.setdefault(thread_id, asyncio.Lock())

        async with lock:
            response = await self._answer(request, thread_id, user_id)

            if response.status != "error":
                await self._remember(thread_id, response, user_id)

            if response.status == "confirmed" and response.hotels:
                self._shown.set(thread_id, response)

            return response

    def _hotels_shown(self, thread_id: str, spec: TripSpec) -> list[dict]:
        last = self._shown.get(thread_id)
        return last.hotels if last is not None and last.trip_spec == spec else []

    async def _preferences(self, thread_id: str, user_id: str | None) -> dict | None:
        """What Long-Term Memory knows about this user, once, at the start of a chat."""
        if self._memory is None or user_id is None:
            return None

        try:
            state = await self.graph.aget_state({"configurable": {"thread_id": thread_id}})
            if state.values:
                return None

            async with asyncio.timeout(MEMORY_TIMEOUT):
                known = await self._memory.retrieve(user_id)
            return known.model_dump(mode="json") if known else None

        except Exception:
            # a chat without memories is better than no chat
            logger.exception("could not load the traveller's preferences")
            return None

    async def _remember(
        self, thread_id: str, response: ChatResponse, user_id: str | None = None
    ) -> None:
        spec = response.trip_spec

        try:
            state = await self.graph.aget_state(
                {"configurable": {"thread_id": thread_id}}
            )

            # the graph already knows its own replies
            if state.values.get("reply") != response.reply:
                missing = spec.missing_for_hotels() if spec is not None else []

                await note_shown_reply(
                    self.graph,
                    thread_id,
                    response.reply,
                    pending=ACCOMMODATION if ACCOMMODATION in missing else None,
                    asked=missing
                )

            if self.store is not None:
                await self.store.touch(thread_id, user_id)

        except Exception:
            # the traveller still gets the answer that is ready
            logger.exception("could not save the last reply")
            await self._recover()

    async def _recover(self) -> None:
        if self.store is None:
            return

        try:
            await self.store.recover()
        except Exception:
            logger.exception("could not reset the chat database")

    async def _search(self, search_request: dict, **filters) -> HotelSearchOutcome:
        key = json.dumps([search_request, filters], sort_keys=True, default=str)
        outcome = self._searches.get(key)

        if outcome is None:
            outcome = await asyncio.to_thread(
                find_hotels,
                search_request,
                **filters
            )

            if outcome.no_availability:
                logger.info("no availability; searching once more")
                await asyncio.sleep(EMPTY_SEARCH_DELAY)
                outcome = await asyncio.to_thread(
                    find_hotels,
                    search_request,
                    **filters
                )

            # an empty or incomplete answer may be better next time
            if not outcome.no_availability and not outcome.missing_details:
                self._searches.set(key, outcome)

        return outcome

    def forget_offer(self, offer_id: str) -> None:
        """The offer is gone, so the next "yes" has to search again."""
        self._searches.discard_if(
            lambda outcome: any(h.get("offer_id") == offer_id for h in outcome.hotels)
        )
        self._shown.discard_if(
            lambda response: any(h.offer_id == offer_id for h in response.hotels)
        )

    async def _personalize(self, hotels: list[dict], interests: list[str]) -> list[dict]:
        """Rank verified offers for this traveller without changing cached results."""
        if self._reranker is None or not interests or len(hotels) < 2:
            return hotels

        try:
            async with asyncio.timeout(self._reranker_timeout):
                ids = list(dict.fromkeys(h["hotel_id"] for h in hotels[:10]))
                # LiteAPI answers 429 when asked too fast
                slots = asyncio.Semaphore(hotel_recommendations.DETAIL_WORKERS)

                async def look_up(key: str) -> dict:
                    async with slots:
                        return await asyncio.to_thread(hotel_recommendations.hotel_details, key)

                rows = await asyncio.gather(*map(look_up, ids), return_exceptions=True)
                details = {
                    key: row for key, row in zip(ids, rows)
                    if isinstance(row, dict)
                }

                result = await rerank_hotels(
                    hotels=hotels,
                    interests=interests,
                    details_by_id=details,
                    client=self._reranker,
                    timeout=self._reranker_timeout,
                )
                logger.info("Hotel reranking status: %s", result.status)
                if result.status == "reranked":
                    return [
                        {**hotel, "recommendation_reason": reason}
                        for hotel, reason in zip(
                            result.hotels, result.evidence, strict=True
                        )
                    ]
        except TimeoutError:
            logger.warning("Hotel personalization timed out, using original offers")
        except Exception:
            logger.exception("Hotel personalization failed, using original offers")

        return hotels

    async def _answer(
        self,
        request: ChatRequest,
        thread_id: str,
        user_id: str | None = None
    ) -> ChatResponse:
        try:
            state = await run_turn(
                self.graph,
                thread_id,
                request.message,
                user_id=user_id,
                preferences=await self._preferences(thread_id, user_id)
            )

        except Exception:
            logger.exception(
                "chat turn failed for session %r",
                request.session_id
            )
            await self._recover()

            return ChatResponse(
                reply=ERROR_REPLY,
                trip_spec=None,
                status="error"
            )

        spec = TripSpec(**state["spec"])
        confirmed = bool(state.get("confirmed"))
        child_ages = (state.get("notes") or {}).get("child_ages", [])
        reply = state["reply"]
        hotels = []

        if confirmed and state["action"] != "confirmed":
            # an unrelated question, or a message the AI couldn't read, changes nothing
            missing = spec.missing_for_hotels()

            if state["action"] == "redirect" and missing:
                reply += f" {hotel_question(missing, spec.country, first=False, child_ages=child_ages)}"

            return ChatResponse(
                reply=reply,
                trip_spec=spec,
                status="confirmed",
                hotels=self._hotels_shown(thread_id, spec),
            )

        if confirmed:
            missing = spec.missing_for_hotels()

            if spec.num_days == 1:
                reply = ONE_DAY_REPLY

            elif missing:
                reply = hotel_question(
                    missing,
                    spec.country,
                    first=not state["was_confirmed"],
                    child_ages=child_ages
                )

            else:
                try:
                    country_code = get_country_code(spec.country)

                except ValueError:
                    return ChatResponse(
                        reply=(
                            "I couldn't identify your destination "
                            "country. Could you provide its full name?"
                        ),
                        trip_spec=spec,
                        status="collecting",
                        hotels=[],
                    )

                checkout = spec.start_date + timedelta(
                    days=spec.num_days - 1
                )

                search_request = {
                    "countryCode": country_code,
                    "cityName": spec.region.strip(),
                    "limit": HOTELS_SEARCHED,
                    "occupancies": room_occupancies(spec.rooms),
                    "currency": spec.budget_currency,
                    "checkin": spec.start_date.isoformat(),
                    "checkout": checkout.isoformat(),
                    "roomMapping": True,
                    "includeHotelData": True,
                }

                if spec.guest_nationality:
                    search_request["guestNationality"] = spec.guest_nationality

                try:
                    supported = await asyncio.to_thread(
                        get_supported_hotel_currencies
                    )

                    if spec.budget_currency not in supported:
                        return ChatResponse(
                            reply=unsupported_currency_reply(
                                spec.budget_currency,
                                spec.region,
                                supported,
                            ),
                            trip_spec=spec,
                            status="collecting",
                            hotels=[],
                        )

                    outcome = await self._search(
                        search_request,
                        required_stars=spec.hotel_stars,
                        min_guest_score=spec.min_review_score,
                        budget=Decimal(
                            str(spec.accommodation_total())
                        ),
                    )

                except CitySelectionError as exc:
                    reply = str(exc)
                    confirmed = False

                except HotelSearchError as exc:
                    logger.warning(
                        "hotel search failed for session %r (%s): %s",
                        request.session_id,
                        exc.kind,
                        exc,
                    )

                    reply = SEARCH_FAILED_REPLIES.get(
                        exc.kind,
                        SEARCH_FAILED_REPLIES["provider"]
                    )

                except (
                    OSError,
                    RuntimeError,
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                    ArithmeticError,
                ):
                    logger.exception(
                        "hotel search failed for session %r",
                        request.session_id
                    )

                    reply = SEARCH_FAILED_REPLIES["provider"]

                else:
                    hotels = await self._personalize(outcome.hotels, spec.interests)
                    reply = search_reply(outcome, spec)

            if state["lead"]:
                reply = f"{state['lead']} {reply}"

        return ChatResponse(
            reply=reply,
            trip_spec=spec,
            status="confirmed" if confirmed else "collecting",
            hotels=hotels,
        )


def build_chat_service(
    settings: Settings,
    store: SessionStore | None = None,
    memory: MemoryStore | None = None
) -> ChatService:
    store = store or SessionStore(ttl_seconds=settings.chat_ttl_days * 24 * 3600)

    client = OllamaClient(settings)
    return ChatService(
        build_graph(client, checkpointer=store.saver),
        store,
        reranker_client=client if settings.enable_hotel_reranker else None,
        reranker_timeout=settings.hotel_reranker_timeout,
        memory=memory,
    )
