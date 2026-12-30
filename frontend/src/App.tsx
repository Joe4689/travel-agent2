import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AccountCheck, AccountPage, useAccount, type AccountRoute } from './account'
import { checkHealth, createPlan, sendChat, type ChatResponse, type Booking, type DailyPlan, type Hotel, type TripSpec, type User } from './api'
import { BookingPage, BookingsPage, isActive, savedBookingFor, useBooking, withBooking, type SavedBooking } from './booking'
import { Header, Icon, Landing, pages, TripProgress, type Page } from './design'
import { DestinationDetails } from './DestinationDetails'
import { destinations, destinationLink, type DestinationGuide } from './destinations'
import { Itinerary, maxPlanDays, planFailure, planRequest } from './itinerary'
import { Budget, Comparison, Hotels, noFilters, Overview } from './journey'
import { Confirmation, hasUnsentDetails, missingEssentials, missingHotelDetails, openDetails, Planner, type Status, type Turn } from './planning'
import { carryInterests, type TripChanges } from './tripNote'

const sessionKey = 'travel-planner-session'
// The backend only sends this when the AI is down or its answer was unreadable (FALLBACK in
// agents/reply.py); a message that is merely unclear gets a normal question.
const extractionFallback = "Sorry, I didn't catch that. Could you rephrase?"
type Session = {
  id: string
  userId: string
  turns: Turn[]
  trip: TripSpec | null
  status: Status
  hotels: Hotel[]
  selectedHotelId?: string
  comparisonIds?: string[]
  // the key is the request that the plan answers, so that a changed trip or hotel doesn't show it
  itinerary?: { key: string; plan: DailyPlan }
  // the last price check, and every booking sent for this trip
  bookings?: SavedBooking[]
  // what the trip form holds but the concierge hasn't saved yet, so that visiting another page doesn't lose it
  changes?: TripChanges
  // the message in the composer, so that a login that ends doesn't lose it
  draft?: string
}

function newSession(userId: string): Session {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  return { id, userId, turns: [], trip: null, status: 'collecting', hotels: [] }
}

// The trip of another traveler, or from before there were accounts, must not appear.
function loadSession(userId: string): Session {
  try {
    const saved = sessionStorage.getItem(sessionKey)
    if (saved) {
      const session = JSON.parse(saved) as Session
      if (typeof session?.id === 'string' && session.userId === userId && Array.isArray(session.turns) && Array.isArray(session.hotels)) return session
    }
  } catch {
    // Browser storage is optional.
  }
  return newSession(userId)
}

function sameTrip(a: TripSpec | null, b: TripSpec | null) {
  return JSON.stringify(a) === JSON.stringify(b)
}

// The trip, status and hotels of one answer belong together, so they always change together.
function applyResult(current: Session, result: ChatResponse, turn: Turn): Session {
  const trip = result.trip_spec ?? current.trip
  // The backend forgets the offers after a while. An answer that didn't search again says nothing against them.
  const kept = current.status === 'confirmed' && result.status === 'confirmed' && !result.reply.includes('Trip confirmed') && sameTrip(trip, current.trip)
  const hotels = result.hotels.length || !kept ? result.hotels : current.hotels
  const hotelIds = new Set(hotels.map(hotel => hotel.hotel_id))
  return {
    ...current,
    turns: [...current.turns, turn],
    trip,
    status: result.status,
    hotels,
    changes: current.changes && carryInterests(current.changes, current.trip?.interests ?? [], trip?.interests ?? []),
    selectedHotelId: hotelIds.has(current.selectedHotelId ?? '') ? current.selectedHotelId : undefined,
    comparisonIds: current.comparisonIds?.filter(id => hotelIds.has(id)),
  }
}

// The API exposes collecting for both collection and review, so only its summary template tells them apart.
function asksToConfirm(reply?: string) {
  return !!reply?.includes('Here is what I have:') && reply.endsWith('Is this right?')
}

const titles: Record<Page, string> = {
  planner: 'Plan trip', confirmation: 'Confirm your trip', hotels: 'Hotels', compare: 'Compare stays', booking: 'Booking',
  bookings: 'My bookings', overview: 'Trip overview', itinerary: 'Itinerary', budget: 'Budget',
}

function noteFor(guide: DestinationGuide) {
  return 'I’d like to plan a trip to ' + guide.name + ', ' + guide.country + '.'
}

const accountTitles: Record<AccountRoute, string> = { login: 'Log in', signup: 'Create your account' }

function readPage(): Page | AccountRoute | 'home' | ReturnType<typeof destinationLink> {
  const hash = window.location.hash
  const guide = destinations.find(guide => destinationLink(guide) === hash)
  if (guide) return destinationLink(guide)
  if (hash === '#login' || hash === '#signup') return hash === '#login' ? 'login' : 'signup'
  return pages.find(page => '#' + page === hash) ?? 'home'
}

/** The public pages, the login, and the workspace of whoever is logged in. */
export function App() {
  const [page, setPage] = useState(readPage)
  // a new object for every click, so that the same guide can fill an emptied note again
  const [destination, setDestination] = useState<{ guide: DestinationGuide } | null>(null)
  // the private page that was asked for before logging in
  const [wanted, setWanted] = useState<Page>('planner')
  const goodbye = useCallback(() => {
    window.location.hash = 'login'
    setPage('login')
    setDestination(null)
    try {
      sessionStorage.removeItem(sessionKey)
    } catch {
      // Browser storage is optional.
    }
  }, [])
  const forgetDestination = useCallback(() => setDestination(null), [])
  const account = useAccount(goodbye)
  const { user } = account
  const destinationGuide = destinations.find(guide => destinationLink(guide) === page)
  const workspacePage = pages.find(item => item === page)
  const accountPage = page === 'login' || page === 'signup' ? page : undefined

  useEffect(() => {
    const updatePage = () => setPage(readPage())
    window.addEventListener('hashchange', updatePage)
    return () => window.removeEventListener('hashchange', updatePage)
  }, [])

  // Replacing the address keeps the Back button working.
  useEffect(() => {
    if (user === null && workspacePage) {
      setWanted(workspacePage)
      window.location.replace('#login')
    } else if (user && accountPage) {
      window.location.replace('#' + wanted)
      setWanted('planner')
    }
  }, [user, workspacePage, accountPage])

  const checking = page !== 'home' && !destinationGuide && (user === undefined || (user ? !!accountPage : !!workspacePage))
  // before the workspace's own effects, which may move on to one field of the page
  useLayoutEffect(() => {
    if (page !== 'home') {
      window.scrollTo(0, 0)
      document.getElementById('main-content')?.focus({ preventScroll: true })
    } else if (['#explore', '#how-it-works'].includes(window.location.hash)) {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView()
    } else {
      window.scrollTo(0, 0)
    }
  }, [page, checking])

  const title = destinationGuide?.name ?? (workspacePage ? titles[workspacePage] : accountPage && accountTitles[accountPage])
  useEffect(() => { document.title = (title ? title + ' · ' : '') + 'Travel Planner' }, [title])

  return <>
    <a className="skip-link" href="#main-content" onClick={event => {
      event.preventDefault()
      document.getElementById('main-content')?.focus()
    }}>Skip to main content</a>
    {page === 'home' && <Landing user={user} />}
    {destinationGuide && <DestinationDetails guide={destinationGuide} onPlan={guide => setDestination({ guide })} />}
    {checking && <AccountCheck error={account.error} onRetry={account.check} />}
    {!checking && accountPage && <AccountPage key={accountPage} route={accountPage} ended={account.ended} onEnter={account.enter} />}
    {/* Kept while the public pages are open, so that a draft or a running search isn't lost.
        Another traveler gets a new one, with nothing left of the last. */}
    {user && <Workspace key={user.user_id} user={user} page={workspacePage} destination={destination} onDestinationUsed={forgetDestination}
      loggingOut={account.loggingOut} logOutError={account.logOutError} onLogOut={account.leave} />}
  </>
}

function Workspace({ user, page, destination, onDestinationUsed, loggingOut, logOutError, onLogOut }: {
  user: User; page: Page | undefined; destination: { guide: DestinationGuide } | null; onDestinationUsed: () => void
  loggingOut: boolean; logOutError: string; onLogOut: () => void
}) {
  const [session, setSession] = useState(() => loadSession(user.user_id))
  const draft = session.draft ?? ''
  const setDraft = (update: (current: string) => string) => setSession(current => ({ ...current, draft: update(current.draft ?? '') }))
  const [planningDestination, setPlanningDestination] = useState<DestinationGuide | null>(null)
  const [pending, setPending] = useState(false)
  const [pendingMessage, setPendingMessage] = useState('')
  const [online, setOnline] = useState<boolean | null>(null)
  const [error, setError] = useState('')
  const [lodging, setLodging] = useState(false)
  const [filters, setFilters] = useState(noFilters)
  const [detailsField, setDetailsField] = useState('')
  const [planning, setPlanning] = useState<{ key: string; error: string } | null>(null)
  const latestPlan = useRef('')
  const composer = useRef<HTMLTextAreaElement>(null)
  const activeRequest = useRef(false)
  const booking = useBooking(session.bookings, update => setSession(current => ({ ...current, bookings: update(current.bookings ?? []) })))
  const updateBooking = (updated: Booking) => setSession(current => ({ ...current, bookings: withBooking(current.bookings, updated) }))
  const destinationNote = planningDestination ? noteFor(planningDestination) : ''

  // Choosing a destination guide starts the note, unless the traveler already wrote one.
  const lastNote = useRef('')
  useEffect(() => {
    if (!destination) return
    const note = noteFor(destination.guide)
    setPlanningDestination(destination.guide)
    setLodging(false)
    setDraft(current => !current.trim() || current === lastNote.current ? note : current)
    lastNote.current = note
    onDestinationUsed()
  }, [destination, onDestinationUsed])

  useEffect(() => {
    if (page === 'planner' && lodging) composer.current?.focus()
  }, [page, lodging])

  // Another page can send the traveler to one field of the trip form.
  useEffect(() => {
    if (page !== 'planner' || !detailsField) return
    openDetails(detailsField)
    setDetailsField('')
  }, [page, detailsField])

  // Filters belong to one list of stays; on another list they could hide everything.
  const offers = session.hotels.map(hotel => hotel.hotel_id + hotel.currency).join()
  useEffect(() => setFilters(current => ({ ...noFilters, sort: current.sort })), [offers])

  const inWorkspace = !!page
  useEffect(() => {
    if (!inWorkspace) return
    let active = true
    void checkHealth().then(result => { if (active) setOnline(result) })
    return () => { active = false }
  }, [inWorkspace])

  function retryConnection() {
    setOnline(null)
    void checkHealth().then(setOnline)
  }

  useEffect(() => {
    try {
      sessionStorage.setItem(sessionKey, JSON.stringify(session))
    } catch {
      // Continue without storage when the browser disallows it.
    }
  }, [session])

  async function submit(text: string): Promise<TripSpec | null> {
    const message = text.trim()
    if (!message || message.length > 1000 || activeRequest.current) return null

    const confirming = canReview && /^yes[.!]?$/i.test(message)
    const showError = (reason: string) => setError((confirming ? 'Your trip isn’t confirmed yet. ' : '') + reason)
    activeRequest.current = true
    setPending(true)
    setPendingMessage(message)
    setError('')
    try {
      const result = await sendChat(session.id, message)
      setOnline(true)
      if (result.status === 'error') {
        setSession(current => ({
          ...current,
          turns: [...current.turns, { message, reply: result.reply, failed: true }],
        }))
        showError(result.reply)
        return null
      }
      if (result.reply === extractionFallback) {
        // A failed message never changes the trip, so missing details mean that the server lost this chat.
        const lost = !!result.trip_spec && missingEssentials(result.trip_spec).length > missingEssentials(session.trip).length
        const reply = lost ? 'The planner no longer has your trip details. Please enter them again.'
          : 'The planner couldn’t process your message, so nothing was changed. Please try again.'
        setSession(current => applyResult(current, result, { message, reply, failed: true }))
        showError(reply)
        return null
      }
      // After confirming, the backend answers "Trip confirmed" even to an edit it couldn't read, so say that nothing changed.
      const unchanged = session.status === 'confirmed' && result.status === 'confirmed' && !/^yes[.!]?$/i.test(message) &&
        sameTrip(result.trip_spec, session.trip)
      setSession(current => applyResult(current, result, { message, reply: result.reply, failed: false, unchanged }))
      if (confirming && result.status === 'collecting' && asksToConfirm(result.reply)) {
        showError('Please check the details and confirm again.')
      }
      setDraft(current => current.trim() === message ? '' : current)
      setPlanningDestination(current => current === planningDestination ? null : current)
      setLodging(false)
      return result.trip_spec ?? session.trip
    } catch (failure) {
      showError(failure instanceof Error ? failure.message : 'Could not send your note. Please try again.')
      void checkHealth().then(setOnline)
      return null
    } finally {
      activeRequest.current = false
      setPending(false)
      setPendingMessage('')
    }
  }

  // The planner can't open an earlier conversation yet, so leaving one is worth a question.
  function confirmLogOut() {
    if (!session.turns.length || window.confirm('Log out? This conversation and trip will be cleared from this browser. Your bookings stay with your account.')) onLogOut()
  }

  function startOver() {
    const question = 'Start a new trip and clear this conversation?' + (session.bookings?.some(item => isActive(item.booking)) ? ' Your test booking stays under My bookings.' : '')
    if (activeRequest.current || !window.confirm(question)) return
    setSession(newSession(user.user_id))
    setPlanningDestination(null)
    setError('')
    setLodging(false)
    setPlanning(null)
    setFilters(noFilters)
    setDetailsField('')
    booking.reset()
    latestPlan.current = ''
    window.location.hash = 'planner'
    composer.current?.focus()
  }

  function addDetails(field: string) {
    setLodging(false)
    setDetailsField(field)
    window.location.hash = 'planner'
  }

  // A repeated "yes" to a confirmed trip makes the backend search again.
  function searchAgain() {
    void submit('yes')
  }

  function editAccommodation() {
    const [missing] = missingHotelDetails(session.trip)
    if (missing) return addDetails(missing[0])
    setPlanningDestination(null)
    setLodging(true)
    window.location.hash = 'planner'
  }

  function compare(hotel: Hotel) {
    setSession(current => {
      const ids = current.comparisonIds ?? []
      const comparisonIds = ids.includes(hotel.hotel_id) ? ids.filter(id => id !== hotel.hotel_id) : [...ids, hotel.hotel_id].slice(0, 3)
      return { ...current, comparisonIds }
    })
  }

  function select(hotel: Hotel) {
    setSession(current => ({ ...current, selectedHotelId: hotel.hotel_id }))
    window.location.hash = 'overview'
  }

  // Offers only mean something next to the confirmed trip they were found for, also in a session saved earlier.
  const status = session.status === 'confirmed' && !session.trip?.country ? 'collecting' : session.status
  // The checked price replaces the one from the search on every page.
  const hotels = (status === 'confirmed' ? session.hotels : []).map(hotel => {
    const quote = savedBookingFor(session.bookings, session.trip, hotel)?.quote
    return quote?.currency === hotel.currency ? { ...hotel, stay_total: quote.total } : hotel
  })
  const selected = hotels.find(hotel => hotel.hotel_id === session.selectedHotelId)
  const itineraryRequest = planRequest(session.trip, status, selected)
  const itineraryKey = itineraryRequest ? JSON.stringify(itineraryRequest) : ''
  const plan = itineraryKey && session.itinerary?.key === itineraryKey ? session.itinerary.plan : undefined

  async function createItinerary() {
    if (!itineraryRequest || latestPlan.current === itineraryKey) return
    const key = itineraryKey
    latestPlan.current = key
    setPlanning({ key, error: '' })
    let error = ''
    try {
      const created = await createPlan(itineraryRequest)
      // a newer request or a new trip has replaced this one
      if (latestPlan.current !== key) return
      setSession(current => ({ ...current, itinerary: { key, plan: created } }))
    } catch (failure) {
      if (latestPlan.current !== key) return
      error = planFailure(failure)
    }
    latestPlan.current = ''
    setPlanning(error ? { key, error } : null)
  }

  const reply = session.turns.at(-1)?.reply
  const lastAppliedReply = session.turns.slice().reverse().find(turn => !turn.failed)?.reply
  const canReview = status === 'collecting' && missingEssentials(session.trip).length === 0 && asksToConfirm(lastAppliedReply)
  const stayBooking = savedBookingFor(session.bookings, session.trip, selected)?.booking
  // a step that isn't possible for this trip must not hold up the rest
  const steps = [
    status === 'confirmed' || canReview, status === 'confirmed', !!selected,
    !!selected && (isActive(stayBooking) || !selected.offer_id), !!plan || (session.trip?.num_days ?? 0) > maxPlanDays,
  ]
  const changes = session.changes ?? {}
  const unsent = !pending && hasUnsentDetails(changes, session.trip)
  const compared = hotels.filter(hotel => session.comparisonIds?.includes(hotel.hotel_id))

  if (!page) return null
  return <>
    <Header page={page} user={user} loggingOut={loggingOut} onLogOut={confirmLogOut} hasTrip={session.turns.length > 0} hotelCount={hotels.length}
      pending={pending || booking.activity?.action === 'book'} onReset={startOver} />
    <TripProgress page={page} done={steps} />
    <main className="frame workspace" id="main-content" tabIndex={-1}>
      {logOutError && <p className="banner error log-out-error" role="alert"><Icon name="error" /><span>{logOutError}</span></p>}
      {page === 'planner' && <Planner tripId={session.id} trip={session.trip} status={status} turns={session.turns}
        canReview={canReview} pending={pending} pendingMessage={pendingMessage} error={error} lodging={lodging} composer={composer}
        hotelCount={hotels.length} online={online} onRetryConnection={retryConnection}
        destinationContext={planningDestination && { name: planningDestination.name, note: destinationNote }}
        changes={changes} onChanges={changes => setSession(current => ({ ...current, changes }))}
        draft={draft} onDraft={text => setDraft(() => text)} onSend={submit} />}
      {page === 'confirmation' && <Confirmation trip={session.trip} status={status} canReview={canReview}
        pending={pending} error={error} reply={reply} unsent={unsent} onConfirm={() => void submit('yes')} onAddDetails={addDetails} />}
      {page === 'hotels' && <Hotels trip={session.trip} hotels={hotels} status={status} reply={lastAppliedReply}
        compared={compared} selected={selected} filters={filters} onFilters={setFilters} searching={pending} error={error}
        canReview={canReview} unsent={unsent} onAddDetails={addDetails} onCompare={compare} onClearCompared={() => setSession(current => ({ ...current, comparisonIds: [] }))}
        onSelect={select} onPreferences={editAccommodation} onSearchAgain={searchAgain} />}
      {page === 'compare' && <Comparison hotels={compared} trip={session.trip} selected={selected} onSelect={select} onRemove={compare} />}
      {page === 'booking' && <BookingPage trip={session.trip} status={status} selected={selected} saved={session.bookings} state={booking}
        searching={pending} searchError={error} onUpdate={updateBooking} onSearchAgain={searchAgain} />}
      {page === 'bookings' && <BookingsPage onUpdate={updateBooking} />}
      {page === 'overview' && <Overview trip={session.trip} status={status} selected={selected} plan={plan} booking={stayBooking} />}
      {page === 'budget' && <Budget trip={session.trip} selected={selected} />}
      {page === 'itinerary' && <Itinerary trip={session.trip} status={status} selected={selected} plan={plan}
        pending={planning?.key === itineraryKey && !planning.error} error={planning?.key === itineraryKey ? planning.error : ''}
        onCreate={() => void createItinerary()} />}
    </main>
  </>
}
