# Travel Planner Agent

An AI travel planner. Travelers describe a trip in their own words, the agent fills in the trip
details and asks only for what is missing, and after a "yes" the app finds real hotel offers, books
them in test mode and builds a day-by-day itinerary.

**Contents:** [Features](#features) · [Technology](#technology) · [Architecture](#architecture) ·
[Project structure](#project-structure) · [Getting started](#getting-started) ·
[Configuration](#configuration) · [Accounts](#accounts) · [How a chat works](#how-a-chat-works) ·
[Hotel search](#hotel-search) · [Booking](#booking-test-mode-only) · [Itinerary](#itinerary) ·
[API](#api) · [Tests](#tests) · [Long-Term Memory](#long-term-memory) ·
[Before it goes public](#before-it-goes-public) · [Limitations](#current-limitations)

## Features

- Sign up, log in and log out. Every chat and booking belongs to one account.
- A chat and a form that fill in the same trip: destination, dates, days, travelers, rooms, budget
  with currency, hotel budget, nationality, stars, review score and interests.
- Live hotel offers from LiteAPI for that exact trip, with filters, comparison and an AI order that
  explains why a hotel fits the traveler's interests.
- Hotel booking and cancellation in LiteAPI's test mode. Nothing is reserved and nobody pays.
- A daily itinerary of up to 14 days from Geoapify, with famous sights, restaurants, activities and
  travel times from the selected hotel.
- Trip overview, budget and booking pages for desktop, tablet and phone.

## Technology

| Part | Used |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4 |
| Backend | Python 3.12, FastAPI, Pydantic |
| Conversation | LangGraph, a local model in Ollama |
| Database | SQLite through aiosqlite |
| Providers | LiteAPI (hotels and bookings), Geoapify (places and routes) |
| Tests | pytest, Vitest, Testing Library, GitHub Actions |
| Model evaluation | MLflow, only for the scripts in `scripts/` |

## Architecture

```
Browser (React)
   |  /api/*  with the login cookie
   v
Vite or hosting proxy, removes /api
   v
FastAPI -- core/security.py: access key, rate limits, login -> user_id
   |
   +- /auth      services/auth_service.py ---------- SQLite: users, logins
   +- /chat      services/chat_service.py
   |                +- agents/ (LangGraph) --------- Ollama
   |                |                               SQLite: chats by user_id
   |                +- services/hotel_recommendations.py -- LiteAPI
   |                +- services/hotel_reranker.py -- Ollama
   +- /bookings  services/booking_service.py ------- LiteAPI sandbox
   |                                                SQLite: bookings by user_id
   +- /plan      services/place_recommendations.py - Geoapify
```

The AI only reads messages, answers side questions and orders hotels. Python checks every value it
finds, and hotel names, prices and places only ever come from the providers.

## Project structure

```
main.py              creates the app and opens the database
api/v1/              routes: auth, chat, plan, bookings, health
core/                settings, login and rate limits, passwords, errors, logging
schemas/             request, response and trip models
agents/              the conversation: extract, merge, decide, reply, and the prompts
services/            accounts, chats, hotels, bookings, itinerary, memory interface
scripts/             terminal chat, live checks and model evaluation
tests/               backend tests and golden messages
frontend/            the website, see frontend/README.md
docs/                booking screens and Long-Term Memory
```

## Getting started

### Prerequisites

- Python 3.12
- Node.js 24, the version the tests run on (22.13 or a later 22 also works)
- [Ollama](https://ollama.com), for the chat
- A [LiteAPI](https://dashboard.liteapi.travel) sandbox key, for hotels and bookings
- A [Geoapify](https://myprojects.geoapify.com) key, for itineraries

### 1. Install the backend

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements.lock
Copy-Item .env.example .env
```

macOS or Linux:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements.lock
cp .env.example .env
```

If you already have a `.env`, keep it. Then fill in `LITEAPI_KEY` and `GEOAPIFY_API_KEY` in `.env`.
Git ignores that file; never put keys in `.env.example`.

### 2. Get the AI model

Start Ollama and pull the model that `OLLAMA_MODEL` in `.env` names:

```bash
ollama pull qwen3:4b-thinking-2507-q4_K_M
```

To use another one, change `OLLAMA_MODEL` and pull that instead. The
[real-model tests](#tests) show whether it reads messages well enough; `qwen3.5:4b` passes them.

### 3. Start the backend

```bash
python -m uvicorn main:app --reload
```

The API is at http://127.0.0.1:8000, with its documentation at `/docs`. `/health` answers as soon as
the app runs, and `/health/ready` says whether Ollama has the model and both keys are set.

### 4. Start the frontend

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173 and sign up. If PowerShell blocks `npm`, use `npm.cmd`.

### Database

There is nothing to set up. With `DATABASE_URL=sqlite:///chats.db` the backend creates the file and
its tables when it starts, and adds new columns to an older file without touching its data. Without
`DATABASE_URL`, everything is lost when the backend stops.

| Table | Holds | Kept |
|---|---|---|
| `users` | `user_id`, email, name, scrypt hash of the password | always |
| `logins` | SHA-256 hash of the login token, `user_id`, expiry | `LOGIN_DAYS` |
| `chat_sessions`, `checkpoints`, `writes` | conversations, by user | `CHAT_TTL_DAYS` after last use |
| `bookings` | test bookings, by user | 30 days after check-out |

## Configuration

Everything is in `.env`. Only the two keys have to be filled in.

| Variable | In `.env.example` | Meaning |
|---|---|---|
| `LITEAPI_KEY` | empty | Hotel search. Booking needs a sandbox key (`sand_...`) |
| `GEOAPIFY_API_KEY` | empty | Itineraries |
| `DATABASE_URL` | `sqlite:///chats.db` | Accounts, chats and bookings |
| `CHAT_TTL_DAYS` | `30` | Unused chats are deleted after this |
| `LOGIN_DAYS` | `30` | How long a login lasts |
| `COOKIE_SECURE` | off | Set to `true` behind HTTPS |
| `API_ACCESS_KEY` | off | One shared key for the whole API, see [below](#before-it-goes-public) |
| `CHAT_LIMIT_PER_MINUTE` | `20` | Calls per IP address |
| `PLAN_LIMIT_PER_MINUTE`, `PLAN_LIMIT_PER_DAY` | `5`, `10` | Calls per IP address |
| `BOOKING_LIMIT_PER_MINUTE` | `10` | Calls per IP address |
| `AUTH_LIMIT_PER_MINUTE` | `10` | Sign-ups and logins together, per IP address |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | local Ollama | Where the model runs, and which one |
| `OLLAMA_TIMEOUT` | `300` | Seconds to wait for the model |
| `OLLAMA_TEMPERATURE`, `OLLAMA_SEED`, `OLLAMA_NUM_CTX` | `0`, `42`, `8192` | Model settings |
| `GEOAPIFY_TIMEOUT` | `20` | Seconds to wait for Geoapify |
| `ENABLE_HOTEL_RERANKER`, `HOTEL_RERANKER_TIMEOUT` | `true`, `30` | AI order of hotels, and its seconds |
| `ENABLE_TEST_ENDPOINTS` | off | Adds `POST /chat/plan/test`, for development only |
| `MLFLOW_TRACKING_URI` | `sqlite:///mlflow.db` | Where the evaluation scripts save their runs |
| `APP_NAME`, `APP_VERSION`, `LOG_LEVEL` | | Title of the API documentation, and logging |

The frontend needs no configuration for local use. [frontend/README.md](frontend/README.md) has its
two optional settings.

## Accounts

1. Signing up creates a permanent, random `user_id` and logs in. Passwords have 8 to 128 characters
   and can't be one of the most common ones. Only a salted scrypt hash is saved.
2. The login is a random token in the `travel_login` cookie, which scripts can't read (`HttpOnly`)
   and other websites can't send with a POST (`SameSite=Lax`). The database holds only its hash.
3. `current_user` in `core/security.py` turns the cookie into a user. Everything private is saved
   and looked up under that `user_id`. An ID in a request body is ignored, and a `session_id` from
   another user opens another, empty chat.
4. The login ends on logout or after `LOGIN_DAYS`.

Everything except `/health` and `/auth` answers 401 without a login. A wrong password and an unknown
email get the same answer. In new routes, use `user: User = Depends(current_user)`.

## How a chat works

```
extract --(model failed)--> fail
   |
 merge --> decide --> (side answer) --> reply
```

- `agents/extract.py`: the model reads the message and reports what it found. Messages from the
  form have fixed wording, so `agents/form_note.py` reads those without the model.
- `agents/merge.py` and `agents/grounding.py`: Python checks that each value is really in the message
  and valid, then saves it.
- `agents/decide.py`: Python picks the next move: ask, clarify, show the summary, or confirm.
- `agents/side_answer.py`: the model answers a question that isn't about the trip details.
- `agents/reply.py`: the reply, from fixed templates.
- `agents/graph.py`: connects the steps. The prompts are in `agents/prompts/`.

The bot asks for everything that is still missing in one question. Country, dates, budget with its
currency, and group size are required. The city, hotel budget, rooms and nationality are only needed
for hotels, so they never hold up the summary and can be sent before or after confirming. Changing a
confirmed trip shows the summary again.

## Hotel search

Hotels are searched as soon as the trip is confirmed and has a city, nationality, rooms and a hotel
budget. It works for the cities and currencies that LiteAPI supports. The hotel budget is for the
whole stay, and "per person" amounts are multiplied by the group size. Each price is the full-stay
total for all rooms, including charges paid at the hotel; hotels without a complete price are left
out. When the traveler named interests, the model orders the offers and gives a reason for each. If
that fails, the original order is used.

## Booking (test mode only)

The backend refuses to check prices, book or cancel with a LiteAPI key that doesn't start with
`sand_` (503), because the payment
method used here would charge the LiteAPI account that owns a live key. It also refuses a price check
that LiteAPI doesn't mark as sandbox, and the website refuses an answer without `test_mode`. The
pages say that it is a test booking.

1. `POST /bookings/quote` with a hotel's `offer_id` returns today's price, rooms and cancellation
   terms.
2. `POST /bookings` with the `quote_id`, the total the traveler accepted and the guest names books.
   Sending it again returns the same booking.
3. `GET /bookings`, `GET /bookings/{booking_id}` and `POST /bookings/{booking_id}/cancel` show and
   cancel bookings.

Guest names and emails go to LiteAPI and are not saved here.
[docs/booking-frontend.md](docs/booking-frontend.md) has the fields and errors.

## Itinerary

`POST /plan` needs a city, country, `num_days` (up to 14) and either the hotel's coordinates or its
name. Optional: `start_date` (skips places that are closed at that time), `interests`, and
`activity_preferences` with `preferred_categories`, `excluded_categories`, `max_walking_meters`
per day and `pace: "relaxed"` (free mornings).

Each day starts with one of the city's famous sights, up to 15 km from the hotel and most famous
first. Two top sights in one area, such as St Peter's Basilica and the Sistine Chapel, share a day.
OpenStreetMap has no measure of fame, so the app counts how many languages a place's name is
translated into, and prefers sights near the hotel. The rest of the day alternates activities and
restaurants, with walking and driving times that include the way back. Without interests, the
activities are malls.

The first plan in an area can take 20 seconds longer and uses up to about 75 Geoapify credits; the
result is kept for a week. `famous_sights: false` leaves the sights out. `status` is `partial`, with
the reason in `warnings`, when some days could not be filled; finding nothing at all is a 404.

## API

`/docs` has every field. The website calls the same routes under `/api`.

| Method and path | Body | Answer |
|---|---|---|
| `POST /auth/signup` | `full_name`, `email`, `password` | 201 and logged in; 409 if the email has an account |
| `POST /auth/login` | `email`, `password` | 200; 401 for a wrong email or password |
| `POST /auth/logout` | | 200, also when nobody was logged in |
| `GET /auth/session` | | who is logged in, or `null` |
| `POST /chat` | `session_id`, `message` | `reply`, `trip_spec`, `status`, `hotels` |
| `POST /plan` | see [Itinerary](#itinerary) | the daily plan |
| `POST /bookings/quote` | `offer_id` | price and terms |
| `POST /bookings` | `quote_id`, `accepted_total`, `holder`, `guests` | the booking; 202 while it is unclear |
| `GET /bookings`, `GET /bookings/{booking_id}` | | the user's own bookings |
| `POST /bookings/{booking_id}/cancel` | | the cancelled booking |
| `GET /health`, `GET /health/ready` | | whether the app runs, and whether it has all it needs |

The `/auth` routes answer `{"user": {"user_id", "full_name", "email"}}`, or `{"user": null}`. Errors
have a `detail`; 429 also has a `Retry-After` header.

An example with curl, which keeps the login cookie in a file:

```bash
curl -c cookies.txt -H "Content-Type: application/json" http://127.0.0.1:8000/auth/signup \
  -d '{"full_name": "Maya Test", "email": "maya@example.com", "password": "choose-your-own"}'
curl -b cookies.txt -H "Content-Type: application/json" http://127.0.0.1:8000/chat \
  -d '{"session_id": "session_12345", "message": "7 days in Italy, 1500 euros"}'
```

```json
{
  "reply": "Sure! To plan your trip, could you tell me your start date and the number of travellers?",
  "trip_spec": { "country": "Italy", "num_days": 7, "budget_amount": 1500.0, "budget_currency": "EUR", "...": "..." },
  "status": "collecting",
  "hotels": []
}
```

`status` is `collecting` while the form is being filled, `confirmed` once the traveler says yes to
the summary, and `error` (with `trip_spec: null`) if something unexpected went wrong.

## Tests

```bash
python -m pytest                 # backend, from the main folder
cd frontend
npm test                         # website
npm run typecheck
npm run build                    # type check and production build
```

These use a fake model and fake providers, so they need no Ollama, keys or network. GitHub Actions
runs them on every push. No linter is configured.

Checks with the real model are skipped by default. With Ollama running:

```bash
python -m pytest -m llm                                  # golden messages
python -m scripts.chat                                   # chat in the terminal
python -m scripts.try_extract "10 days in Greece"        # see what the model finds
python -m scripts.compare_models qwen3:4b-thinking-2507-q4_K_M --merge        # score a model
python -m scripts.compare_models qwen3:4b-thinking-2507-q4_K_M --merge --cases heldout --log
mlflow ui --backend-store-uri sqlite:///mlflow.db        # compare saved runs
```

The golden messages are in `tests/golden/`: `extract_dev.json` is for working on the prompt,
`extract_heldout.json` is only for measuring, never for tuning.

`requirements.txt` lists what we need, and `requirements.lock` the exact versions that are installed.
After changing the first, update the second with
`uv pip compile requirements.txt --universal --python-version 3.12 --generate-hashes -o requirements.lock`
(add `--upgrade` to move to newer versions).

## Long-Term Memory

Not implemented. The interface in `services/memory.py` is ready for whoever builds it:

```python
async def retrieve(self, user_id: str) -> TravelPreferences | None: ...
async def save(self, user_id: str, preferences: TravelPreferences) -> None: ...
async def forget(self, user_id: str) -> None: ...
```

A connected store is already asked once at the start of every chat, and a slow or broken one never
stops the conversation. Using the preferences and saving them after a confirmed trip are still to be
added. [docs/long-term-memory.md](docs/long-term-memory.md) has the contract, the exact places and
working examples.

## Before it goes public

- **HTTPS:** set `COOKIE_SECURE=true`.
- **Proxy:** limits are counted per IP address and per server process. Behind a proxy, start uvicorn
  with `--proxy-headers` and `--forwarded-allow-ips`, or all visitors share one limit.
- **Access key:** with `API_ACCESS_KEY`, every call except `/health` and `/health/ready` needs the
  same value in an `X-API-Key` header. The API documentation at `/docs` stays readable. A web page can't keep it secret, so let the server that hosts
  the page add the header.
- **Same origin:** the backend sends no CORS headers, so serve the website and `/api` from one origin.
- **Database:** SQLite works for several processes on one machine. Several machines need another
  database.

## Current limitations

- Booking is a simulation in LiteAPI's sandbox. There are no real reservations or payments.
- Long-Term Memory is not implemented.
- There is no email check, password reset, password change or account deletion. No email provider has
  been chosen yet.
- Earlier conversations and trips can't be listed or reopened. Bookings can.
- Chats and bookings from before accounts existed stay in the database, but belong to nobody.
- Itineraries cover trips of up to 14 days. The chat and hotel search accept longer trips, up to 60
  days, and the itinerary page says so.
- Groups have at most 50 people, and the conversation is in English.
- Answers take as long as the local model needs, which depends on the computer.
