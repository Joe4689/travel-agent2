from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from schemas.booking import Email, Name

PASSWORD_MIN = 8
PASSWORD_MAX = 128

# the first guesses of anyone who tries; every other rule only makes passwords harder to remember
COMMON_PASSWORDS = frozenset((
    "password", "password1", "password12", "password123", "passw0rd", "12345678", "123456789",
    "1234567890", "87654321", "11111111", "00000000", "qwertyui", "qwertyuiop", "qwerty123",
    "abcdefgh", "abcd1234", "abc12345", "iloveyou", "letmein1", "welcome1", "admin123", "sunshine",
    "princess", "football", "baseball", "superman", "1q2w3e4r", "asdfghjk", "travel123", "trustno1",
))


def _password(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be only spaces")
    if value.lower() in COMMON_PASSWORDS or len(set(value)) < 3:
        raise ValueError("is too easy to guess")
    return value


# one account per address, however it is capitalised
AccountEmail = Annotated[Email, AfterValidator(str.lower)]
NewPassword = Annotated[
    str,
    StringConstraints(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX),
    AfterValidator(_password),
]


class SignUpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Name
    email: AccountEmail
    password: NewPassword


class LogInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: AccountEmail
    # any length that can be right; a wrong one gets the same answer as an unknown email
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class User(BaseModel):
    """What the app may know and show about an account. The password hash never leaves the store."""

    user_id: str
    full_name: str
    email: str


class SessionResponse(BaseModel):
    """Who is logged in; null when nobody is."""

    user: User | None
