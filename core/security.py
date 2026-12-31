"""Who may call the API, how often, and who is logged in."""

import secrets
import time
from collections import deque
from collections.abc import Callable

from fastapi import Depends, Request, Response

from core.config import Settings
from core.exceptions import ApplicationError
from schemas.user import User
from services.auth_service import AuthService

LOGIN_COOKIE = "travel_login"
LOG_IN_FIRST = "Please log in to continue."
MINUTE = 60
MEMORY_LIMIT_PER_MINUTE = 60
DAY = 24 * 3600
MAX_TRACKED_CLIENTS = 10_000


class RateLimitError(ApplicationError):
    def __init__(self, retry_after: int) -> None:
        super().__init__("Too many requests. Please wait and try again.", status_code=429)
        self.headers = {"Retry-After": str(retry_after)}


class RateLimiter:
    """Sliding-window limits kept in memory, so each server process counts on its own."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str, int], deque[float]] = {}

    def check(self, name: str, client: str, limits: list[tuple[int, int]]) -> None:
        """Raise when any (allowed, seconds) limit is used up; otherwise count this call."""
        now = self._clock()
        windows = []
        for allowed, seconds in limits:
            hits = self._hits.get((name, client, seconds)) or deque()
            while hits and hits[0] <= now - seconds:
                hits.popleft()
            if len(hits) >= allowed:
                raise RateLimitError(max(1, int(hits[0] + seconds - now) + 1))
            windows.append(((name, client, seconds), hits))
        for key, hits in windows:
            hits.append(now)
            self._hits[key] = hits
        if len(self._hits) > MAX_TRACKED_CLIENTS:
            self._forget_idle(now)

    def _forget_idle(self, now: float) -> None:
        for key in [k for k, hits in self._hits.items() if hits[-1] <= now - k[2]]:
            del self._hits[key]


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def require_access_key(request: Request) -> None:
    expected = _settings(request).api_access_key
    if not expected:
        return
    given = request.headers.get("X-API-Key", "")
    if not secrets.compare_digest(given.encode(), expected.encode()):
        raise ApplicationError("A valid X-API-Key header is required.", status_code=401)


def limit_chat(request: Request) -> None:
    settings = _settings(request)
    request.app.state.rate_limiter.check(
        "chat", _client_address(request), [(settings.chat_limit_per_minute, MINUTE)]
    )


def limit_plan(request: Request) -> None:
    settings = _settings(request)
    request.app.state.rate_limiter.check(
        "plan",
        _client_address(request),
        [(settings.plan_limit_per_minute, MINUTE), (settings.plan_limit_per_day, DAY)],
    )


def limit_booking(request: Request) -> None:
    settings = _settings(request)
    request.app.state.rate_limiter.check(
        "booking", _client_address(request), [(settings.booking_limit_per_minute, MINUTE)]
    )


def limit_memory(request: Request) -> None:
    # only touches our own database, so it needs no setting of its own
    request.app.state.rate_limiter.check(
        "memory", _client_address(request), [(MEMORY_LIMIT_PER_MINUTE, MINUTE)]
    )


def limit_auth(request: Request) -> None:
    settings = _settings(request)
    request.app.state.rate_limiter.check(
        "auth", _client_address(request), [(settings.auth_limit_per_minute, MINUTE)]
    )


def login_token(request: Request) -> str:
    return request.cookies.get(LOGIN_COOKIE, "")


def keep_browser_login(request: Request, response: Response, token: str) -> None:
    """Scripts can't read this cookie, and other websites can't make the browser send it with a POST."""
    response.set_cookie(
        LOGIN_COOKIE,
        token,
        max_age=_settings(request).login_days * DAY,
        httponly=True,
        samesite="lax",
        secure=_settings(request).cookie_secure or request.url.scheme == "https",
    )


def end_browser_login(request: Request, response: Response) -> None:
    response.delete_cookie(
        LOGIN_COOKIE,
        httponly=True,
        samesite="lax",
        secure=_settings(request).cookie_secure or request.url.scheme == "https",
    )


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


async def current_user(request: Request, auth: AuthService = Depends(get_auth_service)) -> User:
    """The logged-in traveller. Everything private is saved and looked up under `user_id`.

    The ID only ever comes from the login cookie, so a session ID or an ID in the request
    body opens nothing.
    """
    user = await auth.user_for(login_token(request))
    if user is None:
        raise ApplicationError(LOG_IN_FIRST, status_code=401)
    return user
