"""Accounts: sign up, log in, log out, and whose data is whose."""

import asyncio
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

import core.passwords as passwords
from core.config import Settings
from core.passwords import hash_password, verify_password
from main import create_app
from schemas.user import LogInRequest, SignUpRequest
from services.auth_service import AuthService
from services.session_store import open_sqlite_store
from services.user_store import open_user_store
from tests.fakes import sign_up
from tests.test_chat import send

PASSWORD = "blue-ferry-42"
MAYA = {"full_name": "Maya Test", "email": "maya@example.com", "password": PASSWORD}
LOGIN = {"email": "maya@example.com", "password": PASSWORD}
WRONG = "The email or password is incorrect."


@pytest.fixture
def app(chat_service):
    return create_app(chat_service, settings=Settings(AUTH_LIMIT_PER_MINUTE=100))


@pytest.fixture
def web(app):
    """A browser where nobody is logged in."""
    with TestClient(app) as browser:
        yield browser


def who(browser):
    answer = browser.get("/auth/session")
    assert answer.status_code == 200
    return answer.json()["user"]


# --- Sign up --------------------------------------------------------------------------


def test_signing_up_logs_in(web):
    assert who(web) is None
    answer = web.post("/auth/signup", json={**MAYA, "full_name": "  Maya Test ", "email": " Maya@Example.com "})
    assert answer.status_code == 201
    user = answer.json()["user"]
    assert set(user) == {"user_id", "full_name", "email"}
    assert (user["full_name"], user["email"]) == ("Maya Test", "maya@example.com")
    assert who(web) == user


def test_the_login_cookie_is_out_of_reach_of_scripts_and_other_sites(web, chat_service):
    cookie = web.post("/auth/signup", json=MAYA).headers["set-cookie"].lower()
    assert all(part in cookie for part in ("httponly", "samesite=lax", "max-age=2592000"))
    assert "secure" not in cookie  # http://localhost
    with TestClient(create_app(chat_service, settings=Settings(COOKIE_SECURE=True))) as deployed:
        assert "secure" in deployed.post("/auth/signup", json=MAYA).headers["set-cookie"].lower()


@pytest.mark.parametrize("email", ["maya@example.com", "MAYA@example.COM"])
def test_an_email_has_one_account(web, email):
    sign_up(web)
    web.cookies.clear()
    answer = web.post("/auth/signup", json={**MAYA, "email": email, "password": "something-else"})
    assert answer.status_code == 409
    assert answer.json()["detail"] == "An account with this email already exists. Please log in instead."
    assert who(web) is None
    assert web.post("/auth/login", json=LOGIN).status_code == 200


@pytest.mark.parametrize("changes, field", [
    ({"email": "maya"}, "email"), ({"email": "maya@example"}, "email"), ({"email": ""}, "email"),
    ({"email": "a b@example.com"}, "email"), ({"email": "x" * 250 + "@example.com"}, "email"),
    ({"full_name": "   "}, "full_name"), ({"full_name": "x" * 101}, "full_name"),
    ({"password": "short-1"}, "password"), ({"password": "x1" * 65}, "password"),
    ({"password": "Password123"}, "password"), ({"password": "aaaaaaaaaa"}, "password"),
    ({"password": " " * 10}, "password"),
    ({"user_id": "admin"}, "user_id"),
])
def test_invalid_sign_ups_name_the_field_and_never_repeat_the_password(web, changes, field):
    answer = web.post("/auth/signup", json={**MAYA, **changes})
    assert answer.status_code == 422
    assert [error["loc"][-1] for error in answer.json()["detail"]] == [field]
    assert all(set(error) == {"type", "loc", "msg"} for error in answer.json()["detail"])
    assert PASSWORD not in answer.text and "Password123" not in answer.text
    assert who(web) is None


# --- Log in and out -------------------------------------------------------------------


def test_logging_in_from_another_browser_is_the_same_user(app, web):
    user = sign_up(web)
    other = TestClient(app)
    answer = other.post("/auth/login", json={**LOGIN, "email": "Maya@Example.com"})
    assert answer.status_code == 200
    assert answer.json()["user"] == user == who(other)
    assert other.cookies["travel_login"] != web.cookies["travel_login"]


def test_a_wrong_password_and_an_unknown_email_look_the_same(web):
    sign_up(web)
    web.cookies.clear()
    for body in ({**LOGIN, "password": "blue-ferry-43"}, {**LOGIN, "email": "nobody@example.com"}):
        answer = web.post("/auth/login", json=body)
        assert (answer.status_code, answer.json()) == (401, {"detail": WRONG})
        assert "set-cookie" not in answer.headers
    assert who(web) is None


def test_logging_out_ends_the_login_on_the_server(web):
    sign_up(web)
    token = web.cookies["travel_login"]
    assert web.post("/auth/logout").json() == {"user": None}
    assert "travel_login" not in web.cookies
    # a copy of the cookie is worthless too
    web.cookies.set("travel_login", token)
    assert who(web) is None
    assert web.get("/bookings").status_code == 401
    assert web.post("/auth/logout").status_code == 200


def test_logging_out_leaves_other_browsers_logged_in(app, web):
    sign_up(web)
    other = TestClient(app)
    other.post("/auth/login", json=LOGIN)
    web.post("/auth/logout")
    assert who(web) is None and who(other)["email"] == "maya@example.com"


def test_a_new_login_replaces_the_old_one_of_the_browser(web):
    sign_up(web)
    old = web.cookies["travel_login"]
    web.post("/auth/login", json=LOGIN)
    assert web.cookies["travel_login"] != old
    web.cookies.clear()
    web.cookies.set("travel_login", old)
    assert who(web) is None


def test_guessing_passwords_is_limited(chat_service):
    with TestClient(create_app(chat_service, settings=Settings(AUTH_LIMIT_PER_MINUTE=3))) as web:
        sign_up(web)
        tries = [web.post("/auth/login", json={**LOGIN, "password": "wrong"}) for _ in range(3)]
        assert [t.status_code for t in tries] == [401, 401, 429]
        assert int(tries[-1].headers["Retry-After"]) > 0
        assert who(web)  # staying logged in and logging out are not limited
        assert web.post("/auth/logout").status_code == 200


# --- Protected data -------------------------------------------------------------------


PRIVATE = [
    ("POST", "/chat"), ("POST", "/plan"), ("POST", "/bookings/quote"), ("POST", "/bookings"),
    ("GET", "/bookings"), ("GET", "/bookings/q1"), ("POST", "/bookings/q1/cancel"),
    ("GET", "/memory"), ("PATCH", "/memory"), ("DELETE", "/memory"),
]


@pytest.mark.parametrize("cookie", [None, "", "forged", "x" * 43])
@pytest.mark.parametrize("method, path", PRIVATE)
def test_private_routes_need_a_login(web, method, path, cookie):
    if cookie is not None:
        web.cookies.set("travel_login", cookie)
    body = {"json": {"session_id": "session_12345", "message": "hi"}} if path == "/chat" else {}
    answer = web.request(method, path, **body)
    assert (answer.status_code, answer.json()) == (401, {"detail": "Please log in to continue."})


def test_every_route_is_private_unless_listed(web):
    """A new route must be protected or added here on purpose."""
    public = {"/health", "/health/ready", "/auth/signup", "/auth/login", "/auth/logout", "/auth/session"}
    routes = {(method.upper(), path) for path, item in web.get("/openapi.json").json()["paths"].items()
              for method in item if path not in public}
    assert routes == {(method, path.replace("q1", "{booking_id}")) for method, path in PRIVATE}


def test_travellers_never_share_a_chat(app, web):
    user = sign_up(web)
    other = TestClient(app)
    sign_up(other, "omar@example.com")
    send(web, "7 days in Italy, 1500 euros, 4 stars")
    # the same session ID, and even the other's user ID in the body, open nothing
    assert send(other, "hi", user_id=user["user_id"])["trip_spec"]["country"] is None
    assert send(web, "hi")["trip_spec"]["country"] == "Italy"


def test_a_chat_continues_after_logging_in_elsewhere(app, web):
    sign_up(web)
    send(web, "7 days in Italy, 1500 euros, 4 stars")
    web.post("/auth/logout")
    other = TestClient(app)
    other.post("/auth/login", json=LOGIN)
    assert send(other, "hi")["trip_spec"]["country"] == "Italy"


# --- What is saved --------------------------------------------------------------------


def test_accounts_logins_and_chats_survive_a_restart(tmp_path):
    path = tmp_path / "chats.db"
    settings = Settings(DATABASE_URL=f"sqlite:///{path}", OLLAMA_BASE_URL="http://127.0.0.1:9")
    with TestClient(create_app(settings=settings)) as web:
        user = sign_up(web)
        send(web, "hello")
        token = web.cookies["travel_login"]
    with TestClient(create_app(settings=settings), cookies={"travel_login": token}) as web:
        assert who(web) == user
        web.cookies.clear()
        assert web.post("/auth/login", json=LOGIN).json()["user"] == user

    db = sqlite3.connect(path)
    assert db.execute("SELECT thread_id, user_id FROM chat_sessions").fetchall() == [
        (f"{user['user_id']}:session_12345", user["user_id"])]
    saved = db.execute("SELECT password_hash FROM users").fetchone()[0]
    db.close()
    assert saved.startswith("scrypt$")
    everything = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    assert PASSWORD.encode() not in everything and token.encode() not in everything


async def test_an_older_database_gets_the_new_column_and_keeps_its_chats(tmp_path):
    path = tmp_path / "chats.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE chat_sessions (thread_id TEXT PRIMARY KEY, last_used REAL NOT NULL)")
    db.execute("INSERT INTO chat_sessions VALUES ('old', ?)", (time.time(),))
    db.commit()
    db.close()
    for _ in range(2):
        async with open_sqlite_store(f"sqlite:///{path}", 3600) as store:
            await store.touch("new", "u1")
    db = sqlite3.connect(path)
    assert db.execute("SELECT thread_id, user_id FROM chat_sessions ORDER BY 1").fetchall() == [
        ("new", "u1"), ("old", None)]
    db.close()


async def test_logins_expire():
    async with open_user_store(None) as store:
        now = [1000.0]
        store.clock = lambda: now[0]
        auth = AuthService(store, login_seconds=60)
        user = await auth.sign_up(SignUpRequest(**MAYA))
        token = await auth.start_login(user)
        now[0] += 59
        assert await auth.user_for(token) == user
        now[0] += 1
        assert await auth.user_for(token) is None
        await auth.start_login(user)  # clears what has expired
        async with store._conn.execute("SELECT COUNT(*) FROM logins") as rows:
            assert (await rows.fetchone())[0] == 1


async def test_two_sign_ups_at_once_make_one_account(tmp_path):
    url = f"sqlite:///{tmp_path}/chats.db"
    async with open_user_store(url) as one, open_user_store(url) as two:
        results = await asyncio.gather(
            *(AuthService(store, 60).sign_up(SignUpRequest(**MAYA)) for store in (one, two)),
            return_exceptions=True)
        assert [getattr(r, "status_code", None) for r in results].count(409) == 1
        winner = next(r for r in results if not isinstance(r, Exception))
        assert await AuthService(one, 60).check(LogInRequest(**LOGIN)) == winner


def test_password_hashes(monkeypatch):
    cheap = hash_password(PASSWORD)
    monkeypatch.setattr(passwords, "N", 2**15)  # the real cost
    saved = hash_password(PASSWORD)
    assert saved.startswith("scrypt$32768$8$3$") and PASSWORD not in saved
    assert saved != hash_password(PASSWORD)  # each has its own salt
    assert verify_password(PASSWORD, saved) and not verify_password(PASSWORD + " ", saved)
    assert verify_password(PASSWORD, cheap)  # older settings still work
    assert verify_password("caf\u00e9-au-lait", hash_password("cafe\u0301-au-lait"))
