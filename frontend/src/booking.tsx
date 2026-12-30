import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  bookStay, cancelBooking, getBooking, listBookings, PlannerError, quoteStay,
  type Booking, type BookingRequest, type Hotel, type Quote, type Stay, type TripSpec,
} from './api'
import { Empty, Heading, Icon, money, plural } from './design'
import type { Status } from './planning'

/** The price check of one offer, and what became of it. Kept in session storage, so it holds no guest details. */
export type SavedBooking = {
  offerId: string
  stay: string
  seenTotal: string // the price shown before the check
  quote: Quote
  sent?: boolean // a booking request went out, so ask the backend before trying again
  booking?: Booking
}
/** What the traveler typed, by the field names of the API. Only kept in memory. */
type Entries = Record<string, string>
type Problem = { offerId: string; message: string; gone?: boolean; fields?: Entries }

function stayKey(trip: TripSpec | null, hotel: Hotel) {
  return JSON.stringify([hotel.hotel_id, trip?.start_date, trip?.num_days, trip?.rooms])
}

/** The saved price or booking of this hotel, if there is one. A new search gives the same stay another offer. */
export function savedBookingFor(saved: SavedBooking[] | undefined, trip: TripSpec | null, hotel?: Hotel) {
  return hotel && saved?.find(item => item.offerId === hotel.offer_id || (item.sent && item.stay === stayKey(trip, hotel)))
}

/** The saved bookings with what the backend says about one of them now. */
export function withBooking(saved: SavedBooking[] | undefined, booking: Booking) {
  return saved?.map(item => item.quote.quote_id !== booking.booking_id ? item :
    // the provider's name can be missing, but the traveler chose the hotel by name
    { ...item, sent: true, booking: { ...booking, hotel_name: booking.hotel_name ?? item.quote.hotel_name } })
}

export function isActive(booking?: Booking) {
  return booking?.status === 'confirmed' || booking?.status === 'pending'
}

// Only after one of these answers is it certain that nothing was booked.
function surelyNotBooked(failure: unknown): failure is PlannerError {
  if (!(failure instanceof PlannerError) || !failure.status) return false
  return (failure.status >= 400 && failure.status < 500) || ([502, 503].includes(failure.status) && !!failure.detail)
}

const messageOf = (failure: unknown) => failure instanceof Error ? failure.message : 'Something went wrong. Please try again.'

/** Price check and booking of the selected stay. It lives above the pages, so leaving the page loses nothing. */
export function useBooking(saved: SavedBooking[] | undefined, save: (update: (current: SavedBooking[]) => SavedBooking[] | undefined) => void) {
  const [activity, setActivity] = useState<{ offerId: string; action: 'quote' | 'book' | 'check' } | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [entries, setEntries] = useState<Entries>({})
  const latest = useRef(0)
  const booking = useRef(false)

  async function run<T>(offerId: string, action: 'quote' | 'book' | 'check', call: () => Promise<T>,
    done: (result: T) => void, failed: (failure: unknown) => Omit<Problem, 'offerId'>) {
    if (booking.current) return
    booking.current = action === 'book'
    const turn = ++latest.current
    setActivity({ offerId, action })
    setProblem(null)
    try {
      const result = await call()
      if (turn === latest.current) done(result)
    } catch (failure) {
      if (turn === latest.current) setProblem({ offerId, ...failed(failure) })
    } finally {
      if (turn === latest.current) {
        booking.current = false
        setActivity(null)
      }
    }
  }

  const mark = (id: string, sent: boolean) => save(all => all.map(item => item.quote.quote_id === id ? { ...item, sent } : item))
  const forget = (id: string) => save(all => all.filter(item => item.quote.quote_id !== id))

  function quote(trip: TripSpec | null, hotel: Hotel) {
    const offerId = hotel.offer_id
    if (!offerId) return
    void run(offerId, 'quote', () => quoteStay(offerId),
      // a new price replaces the last one, but never a booking that was sent
      result => save(all => [
        { offerId, stay: stayKey(trip, hotel), seenTotal: hotel.stay_total, quote: { ...result, hotel_name: result.hotel_name ?? hotel.name } },
        ...all.filter(item => item.sent),
      ]),
      failure => ({ message: messageOf(failure), gone: failure instanceof PlannerError && failure.status === 410 }))
  }

  function book(from: SavedBooking, request: BookingRequest) {
    const { offerId, quote: { quote_id: id } } = from
    if (booking.current) return
    mark(id, true)
    void run(offerId, 'book', () => bookStay(request), result => save(all => withBooking(all, result)), failure => {
      if (!surelyNotBooked(failure)) {
        return { message: 'We couldn’t confirm whether your booking went through. Check its status before booking again.' }
      }
      // a refused price, an unknown quote or a lost offer can't be booked any more
      if ([404, 409, 410].includes(failure.status!)) forget(id)
      else mark(id, false)
      if (failure.status === 404) return { message: 'This price check has expired, so nothing was booked. Please check the price again.' }
      if (failure.status === 409) return { message: 'The price has changed, so nothing was booked. Please check it again.' }
      return {
        message: 'Nothing was booked. ' + failure.message, gone: failure.status === 410,
        fields: Object.fromEntries(failure.fields.map(({ field, message }) => [field, message])),
      }
    })
  }

  function check(from: SavedBooking) {
    const { offerId, quote: { quote_id: id } } = from
    void run(offerId, 'check', () => getBooking(id), result => save(all => withBooking(all, result)), failure => {
      if (!(failure instanceof PlannerError) || failure.status !== 404) return { message: messageOf(failure) }
      mark(id, false)
      return { message: 'The booking service has no record of this booking. You can try again.' }
    })
  }

  // The page was closed or refreshed before the answer to a booking arrived.
  const [unanswered] = useState(() => saved?.find(item => item.sent && !item.booking))
  useEffect(() => {
    if (unanswered) check(unanswered)
  }, []) // once, for the session as it was loaded

  function reset() {
    latest.current++
    booking.current = false
    setActivity(null)
    setProblem(null)
    setEntries({})
  }

  return { activity, problem, entries, setEntries, quote, book, check, forget, reset }
}

type BookingState = ReturnType<typeof useBooking>

/** Keeps a keyboard or screen reader user in place when the button they pressed makes way for something else. */
function useKeepFocus(shown: string) {
  const place = useRef<HTMLDivElement & HTMLElement>(null)
  const before = useRef(shown)
  useLayoutEffect(() => {
    if (before.current === shown) return
    before.current = shown
    const heading = document.activeElement === document.body && place.current?.querySelector('h2')
    if (!heading) return
    heading.tabIndex = -1
    heading.focus({ preventScroll: true })
  }, [shown])
  return place
}

function TestMode() {
  return <p className="banner test-mode"><Icon name="science" /><span><strong>Test mode.</strong> No real room is reserved and nobody is charged. Please use made-up guest details.</span></p>
}

function longDate(value: string | null) {
  const date = new Date(value + 'T00:00:00Z')
  return Number.isNaN(date.getTime()) ? 'Not stated' :
    new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date)
}

// The hotel's local time, such as "2027-06-08 00:00:00": shown as it is, never converted.
function deadline(value: string, timezone: string | null) {
  const [, day, time] = /^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?/.exec(value) ?? []
  return day ? [longDate(day), time, timezone && '(' + timezone + ')'].filter(Boolean).join(' ') : value
}

function StayTerms({ stay }: { stay: Stay }) {
  const refund = stay.refundable == null ? 'The hotel didn’t say whether this stay is refundable.' :
    stay.refundable ? 'Refundable, within the terms below.' : 'Non-refundable, for at least one room.'
  return <>
    <dl className="budget-lines">
      <div><dt>Check-in</dt><dd>{longDate(stay.checkin)}</dd></div>
      <div><dt>Check-out</dt><dd>{longDate(stay.checkout)}</dd></div>
      {stay.rooms.map(room => <div key={room.number}><dt>Room {room.number}</dt><dd>
        {[room.name, room.board, [room.adults != null && plural(room.adults, 'adult'), room.children > 0 && (room.children === 1 ? '1 child' : room.children + ' children')]
          .filter(Boolean).join(', ')].filter(Boolean).join(' · ') || 'Details unavailable'}
      </dd></div>)}
      <div><dt>Room price</dt><dd>{money(stay.pay_now, stay.currency)}</dd></div>
      <div><dt>Paid at the hotel</dt><dd>{money(stay.pay_at_hotel, stay.currency)}</dd></div>
      <div className="total"><dt>Total for the stay</dt><dd className="price">{money(stay.total, stay.currency)}</dd></div>
    </dl>
    <section className="terms"><h3>Cancellation</h3><p>{refund}</p>
      {stay.cancellation_rules.length > 0 && <ul>{stay.cancellation_rules.map((rule, index) => <li key={index}>
        {stay.rooms.length > 1 ? 'Room ' + rule.room + ': after' : 'After'} {deadline(rule.after, rule.timezone)}, cancelling costs{' '}
        {/percent/i.test(rule.type ?? '') ? rule.amount + '%' : money(rule.amount, rule.currency ?? stay.currency)}.
      </li>)}</ul>}
    </section>
  </>
}

const namePattern = /^\P{Cc}+$/u
// the same rule as schemas/booking.py
const emailPattern = /^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$/

/** The request for these entries, or what is wrong with them. */
function readGuests(entries: Entries, quote: Quote): { errors: Entries; request: BookingRequest } {
  const errors: Entries = {}
  const name = (path: string, label: string) => {
    const value = (entries[path] ?? '').trim()
    if (!value) errors[path] = 'Enter the ' + label + '.'
    else if (value.length > 100 || !namePattern.test(value)) errors[path] = 'Use up to 100 ordinary characters.'
    return value
  }
  const person = (path: string) => ({ first_name: name(path + '.first_name', 'first name'), last_name: name(path + '.last_name', 'last name') })
  const holder = person('holder')
  const email = (entries['holder.email'] ?? '').trim()
  if (email.length > 254 || !emailPattern.test(email)) errors['holder.email'] = 'Enter an email address, such as name@example.com.'
  const guests = quote.rooms.map((_, index) => index === 0 && !entries.otherGuest ? holder : person('guests.' + index))
  if (entries.accepted !== quote.quote_id) errors.accepted = 'Accept the price and terms to continue.'
  return { errors, request: { quote_id: quote.quote_id, accepted_total: quote.total, holder: { ...holder, email }, guests } }
}

function GuestForm({ saved, state, busy }: { saved: SavedBooking; state: BookingState; busy: boolean }) {
  const { quote } = saved
  const { entries, setEntries } = state
  const [errors, setErrors] = useState<Entries>(state.problem?.fields ?? {})
  const form = useRef<HTMLFormElement>(null)
  const refused = useRef(false)
  const refuse = (found: Entries) => { refused.current = true; setErrors(found) }
  // before painting, so the message and the marked field always appear together
  useLayoutEffect(() => { if (state.problem?.fields) refuse(state.problem.fields) }, [state.problem])
  // only after sending: correcting one field must not move the cursor to the next
  useLayoutEffect(() => {
    if (refused.current) form.current?.querySelector<HTMLElement>('[aria-invalid=true]')?.focus()
    refused.current = false
  }, [errors])

  const set = (path: string, value: string) => {
    setEntries(current => ({ ...current, [path]: value }))
    if (errors[path]) setErrors(current => Object.fromEntries(Object.entries(current).filter(([key]) => key !== path)))
  }
  const input = (path: string, label: string, type = 'text', autoComplete?: string) => <div className="field"><label>{label}
    <input name={path} type={type} autoComplete={autoComplete} maxLength={type === 'email' ? 254 : 100} value={entries[path] ?? ''}
      aria-invalid={!!errors[path]} aria-describedby={errors[path] ? 'error-' + path : undefined} onChange={event => set(path, event.target.value)} /></label>
    {errors[path] && <span className="field-error" id={'error-' + path}>{errors[path]}</span>}
  </div>
  const names = (path: string) => <>{input(path + '.first_name', 'First name')}{input(path + '.last_name', 'Last name')}</>

  function submit(event: FormEvent) {
    event.preventDefault()
    const { errors: found, request } = readGuests(entries, quote)
    refuse(found)
    if (!Object.keys(found).length) state.book(saved, request)
  }

  return <form className="card card-body stack guest-form" onSubmit={submit} noValidate ref={form}>
    <h2>Guest information</h2>
    <fieldset className="detail-inputs" disabled={busy}>
      <legend>Person making the booking</legend>
      {names('holder')}
      <div className="wide">{input('holder.email', 'Email', 'email')}</div>
    </fieldset>
    <label className="check"><input type="checkbox" disabled={busy} checked={!entries.otherGuest}
      onChange={event => set('otherGuest', event.target.checked ? '' : 'yes')} />This person is the lead guest of room 1</label>
    {quote.rooms.map((room, index) => (index > 0 || entries.otherGuest) && <fieldset className="detail-inputs" disabled={busy} key={room.number}>
      <legend>Lead guest of room {room.number}</legend>
      {names('guests.' + index)}
    </fieldset>)}
    <div>
      <label className="check"><input type="checkbox" name="accepted" disabled={busy} checked={entries.accepted === quote.quote_id} aria-invalid={!!errors.accepted}
        aria-describedby={errors.accepted ? 'error-accepted' : undefined} onChange={event => set('accepted', event.target.checked ? quote.quote_id : '')} />
        I accept the total of {money(quote.total, quote.currency)} and the cancellation terms</label>
      {errors.accepted && <span className="field-error" id="error-accepted">{errors.accepted}</span>}
    </div>
    <div className="controls">
      <button className="button primary" disabled={busy}>{busy ? 'Booking…' : 'Place test booking'}</button>
      <button type="button" className="button outline" disabled={busy} onClick={() => { state.setEntries({}); setErrors({}) }}>Clear details</button>
    </div>
    {busy && <p role="status" className="muted">Sending your test booking to the hotel provider. This can take up to two minutes.</p>}
  </form>
}

const outcomes = {
  confirmed: ['check_circle', 'Test booking confirmed'], pending: ['schedule', 'Waiting for the hotel provider'],
  cancelled: ['event_busy', 'Test booking cancelled'], failed: ['error', 'Booking not completed'],
} as const

/** One booking as the backend knows it. */
function BookingCard({ booking, onUpdate, children }: { booking: Booking; onUpdate: (booking: Booking) => void; children?: ReactNode }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [icon, title] = outcomes[booking.status]
  const card = useKeepFocus(booking.status)

  async function ask(action: string, call: (id: string) => Promise<Booking>) {
    setBusy(action)
    setError('')
    try {
      onUpdate(await call(booking.booking_id))
    } catch (failure) {
      setError(messageOf(failure))
    } finally {
      setBusy('')
    }
  }

  return <article className="card booking-card" ref={card} aria-label={title + ': ' + (booking.hotel_name ?? 'your stay')}>
    <header className={'booking-status ' + booking.status}><Icon name={icon} /><div role="status"><h2>{title}</h2>
      <p>{booking.hotel_name ?? 'Your stay'}</p></div><span className="chip sand">Test mode</span></header>
    <div className="card-body stack">
      {booking.status === 'pending' && <p>The provider hasn’t confirmed this booking yet. Please don’t book again; check its status in a moment.</p>}
      {booking.status === 'failed' && <p>The provider didn’t complete this booking, so nothing was reserved.</p>}
      {booking.status === 'cancelled' && <p>{[booking.cancellation_fee != null && 'Cancellation fee: ' + money(booking.cancellation_fee, booking.currency) + '.',
        booking.refund_amount != null && 'Refund: ' + money(booking.refund_amount, booking.currency) + '.'].filter(Boolean).join(' ') || 'The provider didn’t state a fee or refund.'}</p>}
      {(booking.hotel_confirmation_code || booking.provider_booking_id) && <dl className="budget-lines">
        {booking.hotel_confirmation_code && <div><dt>Hotel confirmation code</dt><dd>{booking.hotel_confirmation_code}</dd></div>}
        {booking.provider_booking_id && <div><dt>Booking reference</dt><dd>{booking.provider_booking_id}</dd></div>}
      </dl>}
      <StayTerms stay={booking} />
      {error && <p className="error" role="alert">{error}</p>}
      <div className="controls">
        {children}
        {booking.status === 'pending' && <button type="button" className="button primary" disabled={!!busy} onClick={() => void ask('check', getBooking)}>{busy ? 'Checking…' : 'Check status'}</button>}
        {booking.status === 'confirmed' && <button type="button" className="button outline" disabled={!!busy} onClick={() => {
          if (window.confirm('Cancel this test booking? The cancellation terms shown with it apply.')) void ask('cancel', cancelBooking)
        }}>{busy ? 'Cancelling…' : 'Cancel booking'}</button>}
      </div>
    </div>
  </article>
}

export function BookingPage({ trip, status, selected, saved, state, searching, searchError, onUpdate, onSearchAgain }: {
  trip: TripSpec | null; status: Status; selected?: Hotel; saved?: SavedBooking[]; state: BookingState; searching: boolean; searchError: string
  onUpdate: (booking: Booking) => void; onSearchAgain: () => void
}) {
  const current = savedBookingFor(saved, trip, selected)
  const offerId = current?.offerId ?? selected?.offer_id
  const action = state.activity && state.activity.offerId === offerId ? state.activity.action : null
  const problem = state.problem && state.problem.offerId === offerId ? state.problem : null
  const booking = current?.booking
  const elsewhere = (saved ?? []).filter(item => item !== current && item.sent && (!item.booking || isActive(item.booking)))
  const shown = useKeepFocus(booking ? 'booking' : current?.sent ? 'sent' : current ? 'price' : 'start')
  useEffect(() => { if (booking?.booking_id) window.scrollTo(0, 0) }, [booking?.booking_id])

  function content() {
    if (status !== 'confirmed') return <Empty icon="fact_check" title="Confirm your trip first">
      <p>Hotel prices depend on your confirmed dates, rooms and budget.</p><a href="#planner" className="button primary">Go to the planner</a>
    </Empty>
    if (!selected) return <Empty icon="villa" title="Select a hotel first">
      <p>Choose a stay to check its current price and terms.</p><a href="#hotels" className="button primary">Browse stays</a>
    </Empty>
    if (current && booking) return <BookingCard booking={booking} onUpdate={onUpdate}>
      {isActive(booking) ? <a className="button primary" href="#itinerary">Continue to your itinerary</a> :
        <button type="button" className="button primary" onClick={() => state.forget(current.quote.quote_id)}>Start a new booking</button>}
    </BookingCard>
    if (current?.sent && action !== 'book') return <Empty icon="sync_problem" title="Let’s check your booking">
      {action === 'check' ? <p role="status">Checking your booking…</p> : <>
        {problem ? <p className="error" role="alert">{problem.message}</p> : <p>We haven’t received an answer about your booking yet.</p>}
        <button type="button" className="button primary" onClick={() => state.check(current)}>Check booking status</button>
      </>}
    </Empty>
    if (problem?.gone) return <Empty icon="event_busy" title="This offer is gone">
      <p className="error" role="alert">{problem.message}</p>{searchError && <p className="error">{searchError}</p>}
      {searching ? <p role="status">Searching for hotels…</p> : <div className="controls">
        <button type="button" className="button primary" onClick={onSearchAgain}>Search again</button>
        <a href="#hotels" className="button outline">Choose another stay</a>
      </div>}
    </Empty>
    if (current) {
      const { quote, seenTotal } = current
      const change = Number(quote.total) - Number(seenTotal)
      return <div className="budget-grid booking-grid">
        <section className="card card-body stack" aria-label="Price and terms">
          <div><p className="eyebrow">Your stay</p><h2>{quote.hotel_name ?? selected.name}</h2>{selected.address && <p className="address"><Icon name="location_on" />{selected.address}</p>}</div>
          {quote.currency === selected.currency && Math.abs(change) >= 0.01 && <p className="banner"><Icon name="info" /><span>The price went {change > 0 ? 'up' : 'down'} from {money(seenTotal, quote.currency)} to {money(quote.total, quote.currency)}.</span></p>}
          {quote.terms_changed && <p className="banner"><Icon name="info" /><span>The meals or cancellation terms have changed since the search. Please read them again.</span></p>}
          <StayTerms stay={quote} />
          <div className="controls">
            <button type="button" className="text-link" disabled={!!action} onClick={() => state.quote(trip, selected)}>{action === 'quote' ? 'Checking the price…' : 'Check the price again'}</button>
            <a className="text-link" href="#hotels">Change stay</a>
          </div>
        </section>
        <div className="stack">
          {problem && <p className="error booking-error" role="alert"><Icon name="error" />{problem.message}</p>}
          <GuestForm key={quote.quote_id} saved={current} state={state} busy={action === 'book'} />
        </div>
      </div>
    }
    if (!selected.offer_id) return <Empty icon="block" title={selected.name + ' can’t be booked here'}>
      <p>The provider sent no bookable offer for this stay.</p><a href="#hotels" className="button primary">Choose another stay</a>
    </Empty>
    const wait = state.activity?.action === 'book'
    return <Empty icon="receipt_long" title={'Check the price of ' + selected.name}>
      <p>{money(selected.stay_total, selected.currency)} for the full stay when you searched. We’ll ask the hotel for the current price and cancellation terms. This doesn’t book anything.</p>
      {action === 'quote' ? <p className="thinking" role="status"><span className="dots" aria-hidden="true"><i /><i /><i /></span>Checking the price…</p> : <>
        {problem && <p className="error" role="alert">{problem.message}</p>}
        {wait && <p role="status">Your other booking is still being made.</p>}
        <button type="button" className="button primary" disabled={wait} onClick={() => state.quote(trip, selected)}>{problem ? 'Try again' : 'Check price and terms'}</button>
        <a href="#hotels" className="text-link">Change stay</a>
      </>}
    </Empty>
  }

  return <div className="stack">
    <Heading title={booking ? 'Your booking' : 'Book your stay'} action={<a className="button outline" href="#bookings">All my bookings</a>}>
      {booking ? 'What the hotel provider answered.' : 'Check the final price and terms, then add your guests.'}
    </Heading>
    <TestMode />
    {elsewhere.length > 0 && <p className="banner"><Icon name="info" /><span>You already sent {elsewhere.length === 1 ? 'a test booking' : 'test bookings'} for {elsewhere.map(item => item.quote.hotel_name ?? 'another stay').join(' and ')}. Changing your trip or hotel doesn’t change {elsewhere.length === 1 ? 'that booking' : 'those bookings'}. <a className="text-link" href="#bookings">See your bookings</a></span></p>}
    <div ref={shown}>{content()}</div>
  </div>
}

/** Every booking of this traveler, also from earlier trips. */
export function BookingsPage({ onUpdate }: { onUpdate: (booking: Booking) => void }) {
  const [bookings, setBookings] = useState<Booking[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    listBookings().then(result => { if (active) setBookings(result) }, failure => { if (active) setError(messageOf(failure)) })
    return () => { active = false }
  }, [attempt])

  return <div className="stack">
    <a className="text-link back" href="#booking">Back to booking</a>
    <Heading title="My bookings">The test bookings made with your account, also from earlier trips.</Heading>
    <TestMode />
    {error ? <Empty icon="cloud_off" title="Your bookings couldn’t be loaded"><p className="error" role="alert">{error}</p>
      <button type="button" className="button primary" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Try again</button></Empty> :
      !bookings ? <p role="status">Loading your bookings…</p> :
      bookings.length === 0 ? <Empty icon="luggage" title="No bookings yet"><p>A stay you book appears here.</p><a className="button primary" href="#hotels">Browse stays</a></Empty> :
      <div className="budget-grid">{bookings.map(booking => <BookingCard key={booking.booking_id} booking={booking} onUpdate={updated => {
        setBookings(all => all?.map(item => item.booking_id === updated.booking_id ? updated : item) ?? null)
        onUpdate(updated)
      }} />)}</div>}
  </div>
}
