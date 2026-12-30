import { useEffect, useRef, useState } from 'react'
import { checkHealth, createPlan, sendChat, type DailyPlan, type Hotel, type TripSpec } from './api'
import { Header, Landing } from './design'
import { DestinationDetails } from './DestinationDetails'
import { destinations, destinationLink, type DestinationGuide } from './destinations'
import { Itinerary, planFailure, planRequest } from './itinerary'
import { Budget, Comparison, Hotels, Overview } from './journey'
import { Confirmation, Planner, type Status, type Turn } from './planning'

const sessionKey = 'travel-planner-session'
const extractionFallback = "Sorry, I didn't catch that. Could you rephrase?"
type Session = {
  id: string
  turns: Turn[]
  trip: TripSpec | null
  status: Status
  hotels: Hotel[]
  selectedHotelId?: string
  comparisonIds?: string[]
  // the key is the request that the plan answers, so that a changed trip or hotel doesn't show it
  itinerary?: { key: string; plan: DailyPlan }
}

function newSession(): Session {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  return { id, turns: [], trip: null, status: 'collecting', hotels: [] }
}

function loadSession(): Session {
  try {
    const saved = sessionStorage.getItem(sessionKey)
    if (saved) {
      const session = JSON.parse(saved) as Session
      if (typeof session?.id === 'string' && Array.isArray(session.turns) && Array.isArray(session.hotels)) return session
    }
  } catch {
    // Browser storage is optional.
  }
  return newSession()
}

const pages = ['planner', 'confirmation', 'hotels', 'compare', 'overview', 'itinerary', 'budget'] as const
type Page = (typeof pages)[number]

function readPage(): Page | 'home' | ReturnType<typeof destinationLink> {
  const hash = window.location.hash
  const guide = destinations.find(guide => destinationLink(guide) === hash)
  if (guide) return destinationLink(guide)
  return pages.find(page => '#' + page === hash) ?? 'home'
}

export function App() {
  const [page, setPage] = useState(readPage)
  const [session, setSession] = useState(loadSession)
  const [draft, setDraft] = useState('')
  const [planningDestination, setPlanningDestination] = useState<DestinationGuide | null>(null)
  const [pending, setPending] = useState(false)
  const [pendingMessage, setPendingMessage] = useState('')
  const [online, setOnline] = useState<boolean | null>(null)
  const [error, setError] = useState('')
  const [lodging, setLodging] = useState(false)
  const [planning, setPlanning] = useState<{ key: string; error: string } | null>(null)
  const latestPlan = useRef('')
  const composer = useRef<HTMLTextAreaElement>(null)
  const activeRequest = useRef(false)
  const destinationGuide = destinations.find(guide => destinationLink(guide) === page)
  const workspacePage = pages.find(item => item === page)
  const destinationNote = planningDestination
    ? 'I’d like to plan a trip to ' + planningDestination.name + ', ' + planningDestination.country + '.'
    : ''

  useEffect(() => {
    const updatePage = () => setPage(readPage())
    window.addEventListener('hashchange', updatePage)
    return () => window.removeEventListener('hashchange', updatePage)
  }, [])

  useEffect(() => {
    if (page !== 'home') {
      window.scrollTo(0, 0)
      document.getElementById('main-content')?.focus({ preventScroll: true })
    } else if (['#explore', '#how-it-works'].includes(window.location.hash)) {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView()
    } else {
      window.scrollTo(0, 0)
    }
  }, [page])

  useEffect(() => {
    if (page === 'planner' && lodging) composer.current?.focus()
  }, [page, lodging])

  const inWorkspace = !!workspacePage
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
        setError(result.reply)
        return null
      }
      const extractionFailed = result.reply === extractionFallback
      const hotelIds = new Set(result.hotels.map(hotel => hotel.hotel_id))
      setSession(current => ({
        ...current,
        turns: [...current.turns, {
          message,
          reply: result.reply,
          failed: extractionFailed && JSON.stringify(result.trip_spec) === JSON.stringify(current.trip),
        }],
        trip: result.trip_spec ?? current.trip,
        status: result.status,
        hotels: result.hotels,
        selectedHotelId: hotelIds.has(current.selectedHotelId ?? '') ? current.selectedHotelId : undefined,
        comparisonIds: current.comparisonIds?.filter(id => hotelIds.has(id)),
      }))
      if (extractionFailed) {
        setError(result.reply)
        return null
      }
      setDraft(current => current.trim() === message ? '' : current)
      setPlanningDestination(current => current === planningDestination ? null : current)
      setLodging(false)
      return result.trip_spec ?? session.trip
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not send your note. Please try again.')
      void checkHealth().then(setOnline)
      return null
    } finally {
      activeRequest.current = false
      setPending(false)
      setPendingMessage('')
    }
  }

  function startOver() {
    if (activeRequest.current || !window.confirm('Start a new trip and clear this conversation?')) return
    setSession(newSession())
    setDraft('')
    setPlanningDestination(null)
    setError('')
    setLodging(false)
    setPlanning(null)
    latestPlan.current = ''
    window.location.hash = 'planner'
    composer.current?.focus()
  }

  function editAccommodation() {
    setPlanningDestination(null)
    setLodging(true)
    window.location.hash = 'planner'
  }

  function planDestination(guide: DestinationGuide) {
    setPlanningDestination(guide)
    setLodging(false)
    setDraft(current => !current.trim() || current === destinationNote
      ? 'I’d like to plan a trip to ' + guide.name + ', ' + guide.country + '.'
      : current)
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

  const selected = session.hotels.find(hotel => hotel.hotel_id === session.selectedHotelId)
  const itineraryRequest = planRequest(session.trip, session.status, selected)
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
  // The API exposes collecting for both collection and review. Only show the
  // shortcut when its existing summary template explicitly asks for approval.
  const canReview = session.status === 'collecting' &&
    !!lastAppliedReply?.includes('Here is what I have:') && lastAppliedReply.endsWith('Is this right?')
  const compared = session.hotels.filter(hotel => session.comparisonIds?.includes(hotel.hotel_id))

  return <>
    <a className="skip-link" href="#main-content" onClick={event => {
      event.preventDefault()
      document.getElementById('main-content')?.focus()
    }}>Skip to main content</a>
    {page === 'home' && <Landing />}
    {destinationGuide && <DestinationDetails guide={destinationGuide} onPlan={planDestination} />}
    {workspacePage && <>
      <Header page={workspacePage} hasTrip={session.turns.length > 0} hotelCount={session.hotels.length} pending={pending} onReset={startOver} />
      <main className="frame workspace" id="main-content" tabIndex={-1}>
        {page === 'planner' && <Planner trip={session.trip} status={session.status} turns={session.turns}
          canReview={canReview} pending={pending} pendingMessage={pendingMessage} error={error} lodging={lodging} composer={composer}
          hotelCount={session.hotels.length} online={online} onRetryConnection={retryConnection}
          destinationContext={planningDestination && { name: planningDestination.name, note: destinationNote }}
          draft={draft} onDraft={setDraft} onSend={submit} />}
        {page === 'confirmation' && <Confirmation trip={session.trip} status={session.status} canReview={canReview}
          pending={pending} error={error} reply={reply} onConfirm={() => void submit('yes')} />}
        {page === 'hotels' && <Hotels trip={session.trip} hotels={session.hotels} status={session.status} reply={lastAppliedReply}
          compared={compared} selected={selected} onCompare={compare} onSelect={select} onPreferences={editAccommodation} />}
        {page === 'compare' && <Comparison hotels={compared} trip={session.trip} selected={selected} onSelect={select} />}
        {page === 'overview' && <Overview trip={session.trip} status={session.status} selected={selected} plan={plan} />}
        {page === 'budget' && <Budget trip={session.trip} selected={selected} />}
        {page === 'itinerary' && <Itinerary trip={session.trip} status={session.status} selected={selected} plan={plan}
          pending={planning?.key === itineraryKey && !planning.error} error={planning?.key === itineraryKey ? planning.error : ''}
          onCreate={() => void createItinerary()} />}
      </main>
    </>}
  </>
}
