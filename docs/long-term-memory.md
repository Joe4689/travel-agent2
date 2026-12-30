# Connecting Long-Term Memory

Long-Term Memory is **not implemented**. Accounts, the interface and the place in the conversation
are ready, and nothing is remembered until a store is connected. This page is the contract.

| Part | State |
|---|---|
| Permanent `user_id` for every traveller | Ready |
| `MemoryStore` interface and `TravelPreferences` model | Ready |
| `retrieve` called at the start of every chat | Ready, once a store is connected |
| The store itself | Not implemented |
| Using the preferences in the conversation | Not implemented, [step 3](#3-use-the-preferences-in-the-conversation) |
| Calling `save` after a trip is confirmed | Not implemented, [step 4](#4-save-after-the-trip-is-confirmed) |
| Calling `forget` | Not implemented, there is no page or endpoint for it |

None of the steps changes the login, the AI model or its prompt.

## Who the memory belongs to

Every traveller has a permanent `user_id` (a UUID in the `users` table). `current_user` in
`core/security.py` reads it from the login cookie, and the chat receives it as
`ChatService.handle(request, user_id=...)`.

- Use only this `user_id`. `session_id` is one conversation, not a person, and the old `user_id`
  field in the request body is ignored because anyone could fill it in.
- Every read and write must filter by `user_id`.

## The interface

In `services/memory.py`:

```python
class MemoryStore(Protocol):
    async def retrieve(self, user_id: str) -> TravelPreferences | None: ...
    async def save(self, user_id: str, preferences: TravelPreferences) -> None: ...
    async def forget(self, user_id: str) -> None: ...
```

| Method | Contract |
|---|---|
| `retrieve` | What is known about this traveller, or `None` for someone new. Read-only. |
| `save` | **Replaces** everything known about this traveller. Saving the same twice changes nothing. |
| `forget` | Deletes everything known about this traveller. No error for someone new. |

All three are `async` and share the server's event loop, so run blocking code with
`asyncio.to_thread`. They may raise; the caller logs it and carries on.

`TravelPreferences` is a Pydantic model that refuses unknown fields. The first five are named as in
`TripSpec` (`schemas/trip.py`):

| Field | Type | Example |
|---|---|---|
| `guest_nationality` | two-letter country code or `None` | `"EG"` |
| `budget_currency` | three-letter currency code or `None` | `"EUR"` |
| `hotel_stars` | 1 to 5 or `None` | `4` |
| `min_review_score` | 0 to 10 or `None` | `8.0` |
| `interests` | list of `history`, `food`, `nature`, `shopping`, `adventure`, `beaches` | `["history", "food"]` |
| `notes` | list of texts for anything else | `["prefers quiet streets"]` |

Add fields as you need them, with a default, so that memories saved earlier can still be read.

## Where it plugs in

```
POST /chat -> current_user -> ChatService.handle(user_id)
                                 |
                                 +- _preferences()     first message of a chat only
                                 |     memory.retrieve(user_id)            <- ready
                                 v
                              run_turn(..., user_id, preferences)
                                 |
                                 v
              extract -> merge -> decide -> side_answer -> reply
                 ^                                           |
                 +- use state["preferences"]   <- step 3     v
                                              status "confirmed": memory.save(...)   <- step 4
```

### 1. Write a store

It can live in the same database as the accounts, on a connection of its own. An example:

```python
# services/sqlite_memory.py
import asyncio

import aiosqlite

from services.memory import TravelPreferences


class SQLiteMemoryStore:
    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

        self._lock = asyncio.Lock()

    async def _write(self, sql: str, values: tuple = ()) -> None:
        async with self._lock:
            try:
                await self._conn.execute(sql, values)
                await self._conn.commit()
            except BaseException:
                await self._conn.rollback()  # or every later write fails after "database is locked"
                raise

    async def set_up(self) -> None:
        await self._conn.execute("PRAGMA busy_timeout = 5000")
        await self._write(
            "CREATE TABLE IF NOT EXISTS memories (user_id TEXT PRIMARY KEY, preferences TEXT NOT NULL)"
        )

    async def retrieve(self, user_id: str) -> TravelPreferences | None:
        async with self._conn.execute(
            "SELECT preferences FROM memories WHERE user_id = ?", (user_id,)
        ) as rows:
            row = await rows.fetchone()
        return TravelPreferences.model_validate_json(row[0]) if row else None

    async def save(self, user_id: str, preferences: TravelPreferences) -> None:
        await self._write(
            "INSERT INTO memories (user_id, preferences) VALUES (?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET preferences = excluded.preferences",
            (user_id, preferences.model_dump_json()),
        )

    async def forget(self, user_id: str) -> None:
        await self._write("DELETE FROM memories WHERE user_id = ?", (user_id,))
```

### 2. Connect it

In `lifespan` in `main.py`, open the store next to the others and pass it to the chat service:

```python
async with aiosqlite.connect(sqlite_path(settings.database_url)) as conn:
    memory = SQLiteMemoryStore(conn)
    await memory.set_up()
    app.state.chat_service = build_chat_service(settings, store, memory=memory)
    ...  # the rest of the block, up to and including yield
```

From here on, `retrieve` runs once when a chat starts. A memory that fails or takes longer than
`MEMORY_TIMEOUT` (3 seconds, in `services/chat_service.py`) is logged and skipped, so the chat goes
on without it. The result is saved with the chat as `state["preferences"]`, a plain dictionary, next
to `state["user_id"]`.

### 3. Use the preferences in the conversation

In `extract_node` in `agents/graph.py`, just before `return`, start the trip with what is known:

```python
if state.get("preferences") and "prev_spec" not in state:  # the first message of the chat
    known = TravelPreferences(**state["preferences"]).model_dump(exclude={"notes"})
    known = {name: value for name, value in known.items() if value}
    spec = TripSpec(**known, from_memory=list(known))
```

`merge` runs next. When the traveller gives their own value, it replaces the remembered one and
takes its name out of `TripSpec.from_memory`. The summary marks what is still in there with
"(assumed from your last trip)", so the traveller sees it before saying yes. The currency has no
such mark yet: add one in `describe` in `agents/reply.py` if you remember currencies.

### 4. Save after the trip is confirmed

In `ChatService.handle` in `services/chat_service.py`, after `_remember(...)`:

```python
if response.status == "confirmed" and self._memory is not None and user_id:
    try:
        async with asyncio.timeout(MEMORY_TIMEOUT):
            known = await self._memory.retrieve(user_id) or TravelPreferences()
            spec = response.trip_spec
            for name in ("guest_nationality", "budget_currency", "hotel_stars",
                         "min_review_score", "interests"):
                if name not in spec.from_memory and getattr(spec, name):
                    setattr(known, name, getattr(spec, name))
            await self._memory.save(user_id, known)
    except Exception:
        logger.exception("could not save the traveller's preferences")
```

- `response.trip_spec` holds what the traveller agreed to.
- `save` replaces everything, so read first and keep what this trip says nothing about.
- Every message after the confirmation is also answered with `confirmed`, so this runs again. That
  is harmless, because saving the same twice changes nothing.
- A failed save must never hide the reply.

## Tests

`tests/test_memory.py` has a `FakeMemory` and checks that memories load once per chat, never reach
another user, and never stop or change the conversation. Update
`test_the_conversation_is_the_same_with_and_without_memory` when preferences start to be used. Its
other tests must keep passing with your store.
