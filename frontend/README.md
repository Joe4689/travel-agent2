# Travel Planner frontend

React, TypeScript, Vite, and Tailwind CSS.

## Run locally

Start the backend first, as described in the [main README](../README.md#getting-started). Then, from the repository root:

```powershell
cd frontend
npm ci
npm run dev
```

Open the URL printed in the terminal (normally http://localhost:5173). Use Node.js 24. If PowerShell blocks `npm`, use `npm.cmd`, also below.

## API configuration

By default, the browser calls `/api/auth`, `/api/chat`, `/api/plan`, `/api/bookings` and `/api/health` on its own origin. The Vite development and preview proxy removes `/api` and forwards each request to FastAPI at `http://127.0.0.1:8000`, so `/api/chat` becomes `/chat`.

Copy the frontend `.env.example` to `.env.local` to set `API_PROXY_TARGET` for a different FastAPI origin or `VITE_API_BASE_URL` for a different browser-visible base. For a deployed build, configure the hosting proxy to forward everything under `/api/` to FastAPI in the same way, and to allow up to three minutes for an answer. An absolute, cross-origin API base requires CORS support from the backend.

## Test

```powershell
npm run typecheck
npm test
```

The tests replace the backend, so they need no FastAPI, Ollama or API keys. GitHub Actions runs them on every push.

## Build

```powershell
npm run build
```

The build checks TypeScript before Vite writes the production files to `dist/`.

## Current behavior

Travelers sign up or log in before they can plan (`src/account.tsx`). The home page and the destination guides are public; every other page asks the backend who is logged in and leads to the login page first. The login is a cookie that scripts can't read, so it survives a refresh and is shared by all tabs. Logging out also clears the trip from the tab, and a trip saved by one traveler is never shown to another. The planner can't list or reopen earlier conversations yet.

The browser keeps the active session ID and transcript in session storage. FastAPI keeps conversation state in `DATABASE_URL`, or in memory without it. Start a new trip from the workspace if the backend has restarted and lost the session.

Use the planner to send a note or submit travel details. The details form writes its changes as a chat message, because the backend has no form endpoint. The wording is in `src/tripNote.ts`, and both test suites check it with `tests/golden/form_messages.json`. Values that the agent didn't save stay in the form. The currencies and nationalities in `src/options.json` are the ones the backend accepts; its tests fail if they differ. Once the backend sends its review prompt, choose **Review trip confirmation** and then **Confirm my trip**, or reply `yes` in chat. Both confirmation actions use the current chat session. If editing lodging triggers a new review prompt, confirm the updated details as well.

Hotel search works for the cities and currencies that the backend supports. It needs a city, nationality, rooms, an accommodation budget for the full stay and a trip of at least two days. Offers come in the AI's order, each with its reason, when the traveler named interests; otherwise by guest score. The offers stay on the page until the trip changes or a new search replaces them. Compare up to three, or select one to include its quote in the trip and budget views. Selection is local to the browser tab and does not place a booking. If a search fails, **Search again** repeats it by sending `yes` to the confirmed trip. The budget balance subtracts the selected stay from the group budget. Other trip costs are unestimated.

The **Itinerary** page creates a day-by-day plan with `POST /plan` for a confirmed trip of up to 14 days and a selected hotel. It needs `GEOAPIFY_API_KEY` in the backend's `.env`. The plan is only created on request, because the backend allows 5 a minute and 10 a day by default. It is kept in session storage, so it survives a refresh, and it is only shown for the trip and hotel it was made for.

The **Booking** page books the selected stay through the backend's `/bookings` endpoints, in test mode only: the backend refuses any LiteAPI key that isn't a sandbox key, and the frontend refuses any answer that isn't marked as a test. No room is reserved and nobody is charged. The traveler first checks the current price and terms, then enters the guests and accepts the total. A booking stays with its hotel while the traveler looks at or books another one. When no clear answer arrives, the page asks the backend whether the booking went through instead of sending it again. **My bookings** lists the bookings of the logged-in traveler, also from earlier trips, and can cancel them. Guest names and emails are never stored in the browser.

Long-Term Memory works in the planner's chat: the bot says what it remembers, answers questions about it and deletes it on "forget my data". The website has no page for it yet.

Account settings and saved trips are not available yet.

## Photography

The photos are bundled with the site and come from Unsplash:

- [Amalfi Coast by Sebastian Leonhardt](https://unsplash.com/photos/positano-village-on-amalfi-coast-PkWac9CLWVA)
- [Kyoto by lastmayday](https://unsplash.com/photos/kinkaku-ji-temple-in-kyoto-50YBZ5pSNEk)
- [Swiss Alps](https://unsplash.com/photos/wooden-chalets-nestled-on-a-snowy-mountainside-72ehzxwCZIw)
- [Paris by Nikita Pishchugin](https://unsplash.com/photos/sunny-paris-street-with-haussmann-buildings-and-vehicles-vdHTVxk2KbU)
- [Ubud by Paolo Nicolello](https://unsplash.com/photos/rice-terraces-on-mountain-side-under-blue-sky-at-daytime-yAz5rCf87H8)
- [Santorini](https://images.unsplash.com/photo-1533105079780-92b9be482077)
- [Marrakech by Alexander Psiuk](https://unsplash.com/photos/a-relaxing-courtyard-with-a-pool-and-wooden-door-m4F-2C_4Nbw)
