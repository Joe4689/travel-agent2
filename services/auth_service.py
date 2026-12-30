"""Sign up, log in and log out."""

import asyncio
import hashlib
import secrets
import uuid

from core.exceptions import ApplicationError
from core.passwords import hash_password, verify_password
from schemas.user import LogInRequest, SignUpRequest, User
from services.user_store import EmailTakenError, UserStore

EMAIL_TAKEN = "An account with this email already exists. Please log in instead."
# never says which of the two is wrong
WRONG_LOGIN = "The email or password is incorrect."

# each check needs 32 MB, so a burst of logins must not run all at once
HASHES_AT_ONCE = 4


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(self, store: UserStore, login_seconds: float) -> None:
        self.store = store
        self._login_seconds = login_seconds
        self._slots = asyncio.Semaphore(HASHES_AT_ONCE)
        self._no_account: str | None = None

    async def _slow(self, function, *args):
        async with self._slots:
            return await asyncio.to_thread(function, *args)

    async def sign_up(self, request: SignUpRequest) -> User:
        taken = ApplicationError(EMAIL_TAKEN, status_code=409)
        if await self.store.by_email(request.email):
            raise taken
        user = User(user_id=str(uuid.uuid4()), full_name=request.full_name, email=request.email)
        try:
            await self.store.add(user, await self._slow(hash_password, request.password))
        except EmailTakenError:
            # someone else was faster
            raise taken from None
        return user

    async def check(self, request: LogInRequest) -> User:
        """The account that this email and password belong to."""
        found = await self.store.by_email(request.email)
        if found is None:
            # takes as long as a wrong password, so the time doesn't tell which emails exist
            self._no_account = self._no_account or await self._slow(hash_password, secrets.token_hex())
        user, saved = found or (None, self._no_account)
        if not await self._slow(verify_password, request.password, saved) or user is None:
            raise ApplicationError(WRONG_LOGIN, status_code=401)
        return user

    async def start_login(self, user: User) -> str:
        """A new token for this browser. Only its hash is saved."""
        token = secrets.token_urlsafe(32)
        await self.store.add_login(
            _token_hash(token), user.user_id, self.store.clock() + self._login_seconds
        )
        return token

    async def user_for(self, token: str) -> User | None:
        return await self.store.by_login(_token_hash(token)) if token else None

    async def log_out(self, token: str) -> None:
        if token:
            await self.store.end_login(_token_hash(token))
