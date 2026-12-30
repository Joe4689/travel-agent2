import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent, type ReactNode, type Ref } from 'react'
import type { ChatResponse, TripSpec } from './api'
import { countryName, currencyName, dateRange, destination, Heading, Icon, Lines, lodgingLabel, money, plural, roomLines, TripBanner } from './design'
import options from './options.json'
import { draftRooms, guestCount, interestOptions, noteProblem, tripNote, tripParts, unsavedChanges, type RoomDraft, type TripChanges } from './tripNote'

export type Turn = { message: string; reply: string; failed?: boolean }
export type Status = ChatResponse['status']
/** Sends one chat message; gives the trip as the agent saved it, or null when it failed. */
export type SendNote = (message: string) => Promise<TripSpec | null>

const pendingFields = [
  ['country', 'Destination'], ['start_date', 'Travel dates'], ['num_days', 'Duration'],
  ['budget_amount', 'Trip budget'], ['budget_currency', 'Currency'], ['party_size', 'Travelers'],
] as const

function budgetLabel(trip: TripSpec | null) {
  return trip?.budget_amount == null ? '' : money(trip.budget_amount, trip.budget_currency) +
    (trip.budget_scope === 'per_person' ? ' per person' : ' total')
}

export function Summary({ trip, status, canReview }: { trip: TripSpec | null; status: Status; canReview: boolean }) {
  const missing = pendingFields.filter(([key]) => trip?.[key] == null)
  const rooms = roomLines(trip)
  const collected: Array<[string, ReactNode]> = [
    ['Destination', destination(trip)], ['Travel dates', dateRange(trip)],
    ['Duration', trip?.num_days ? plural(trip.num_days, 'day') : ''],
    ['Budget & currency', budgetLabel(trip) || trip?.budget_currency],
    ['Travelers', trip?.party_size ? plural(trip.party_size, 'traveler') : ''],
    ['Hotel rooms', rooms.length > 0 && <Lines items={rooms} />],
    ['Guest nationality', trip?.guest_nationality && countryName(trip.guest_nationality)],
    ['Accommodation budget', lodgingLabel(trip)],
    ['Hotel class', trip?.hotel_stars ? plural(trip.hotel_stars, 'star') : ''],
    ['Minimum guest score', trip?.min_review_score == null ? '' : trip.min_review_score + ' / 10'],
  ]
  const known = collected.filter(([, value]) => value)
  const ready = pendingFields.length - missing.length
  const phase = status === 'confirmed' ? ['Confirmed', 'confirmed'] : canReview ? ['Ready to confirm', 'review'] : ['Collecting details', 'collecting']
  return <aside className="card summary" id="trip-summary" tabIndex={-1} aria-label="Persistent trip summary">
    <TripBanner trip={trip} label={status === 'confirmed' ? 'Confirmed journey' : status === 'error' ? 'Turn failed' : 'Draft journey'} />
    <div className="card-body">
      <div className="row"><h2>Trip specifications</h2><span className={'status-pill ' + phase[1]}>{phase[0]}</span></div>
      <div className="progress">
        <div className="row muted"><span>Essentials</span><span>{ready} of {pendingFields.length} ready</span></div>
        <div className="progress-track" role="progressbar" aria-label="Essential trip details" aria-valuemin={0}
          aria-valuemax={pendingFields.length} aria-valuenow={ready}><span style={{ width: ready / pendingFields.length * 100 + '%' }} /></div>
      </div>
      {known.length > 0 && <dl className="summary-lines">
        {known.map(([label, value]) => <div key={label}><dt><Icon name="check_circle" />{label}</dt><dd>{value}</dd></div>)}
      </dl>}
      {trip && trip.interests.length > 0 && <ul className="chips interests" aria-label="Interests">
        {trip.interests.map(interest => <li className="chip" key={interest}>{interest}</li>)}
      </ul>}
      {missing.length > 0 && <div className="still-needed"><h3>Still needed</h3>
        <ul>{missing.map(([key, label]) => <li key={key}><span>{label}</span><span className="chip sand">Missing</span></li>)}</ul>
      </div>}
      {canReview && <a className="button primary full" href="#confirmation">Review trip confirmation</a>}
      {status === 'confirmed' && <a className="button primary full" href="#overview">View trip overview</a>}
    </div>
  </aside>
}

const currencies = options.currencies.map(code => [code, code + ' · ' + currencyName(code)])
const nationalities = options.nationalities.map(code => [code, countryName(code)]).sort((a, b) => a[1].localeCompare(b[1]))

function RoomsEditor({ rooms, onChange }: { rooms: RoomDraft[]; onChange: (rooms: RoomDraft[]) => void }) {
  const update = (index: number, room: RoomDraft) => onChange(rooms.map((item, at) => at === index ? room : item))
  return <div className="rooms">
    {rooms.map((room, index) => {
      const name = 'Room ' + (index + 1)
      return <fieldset className="room" key={index}>
        <legend>{name}</legend>
        <label>Adults<input type="number" min="1" max="20" required value={room.adults} aria-label={name + ' adults'}
          onChange={event => update(index, { ...room, adults: event.target.value })} /></label>
        {room.ages.map((age, child) => <div className="child" key={child}>
          <label>Child {child + 1} age<input type="number" min="0" max="17" required value={age} aria-label={name + ' child ' + (child + 1) + ' age'}
            onChange={event => update(index, { ...room, ages: room.ages.map((item, at) => at === child ? event.target.value : item) })} /></label>
          <button type="button" className="text-link" aria-label={'Remove child ' + (child + 1) + ' from ' + name.toLowerCase()}
            onClick={() => update(index, { ...room, ages: room.ages.filter((_, at) => at !== child) })}>Remove</button>
        </div>)}
        <div className="controls">
          <button type="button" className="text-link" aria-label={'Add child to ' + name.toLowerCase()}
            onClick={() => update(index, { ...room, ages: [...room.ages, ''] })}>Add child</button>
          <button type="button" className="text-link" aria-label={'Remove ' + name.toLowerCase()}
            onClick={() => onChange(rooms.filter((_, at) => at !== index))}>Remove room</button>
        </div>
      </fieldset>
    })}
    <button type="button" className="button outline" onClick={() => onChange([...rooms, { adults: '2', ages: [] }])}><Icon name="add" />Add room</button>
  </div>
}

function DetailsForm({ trip, pending, onSend }: { trip: TripSpec; pending: boolean; onSend: SendNote }) {
  const [changes, setChanges] = useState<TripChanges>({})
  const [notice, setNotice] = useState('')
  const set = (values: TripChanges) => { setChanges(current => ({ ...current, ...values })); setNotice('') }
  const field = (name: 'city' | 'country' | 'nationality' | 'start' | 'days' | 'travelers' | 'budget' | 'currency' | 'lodging') =>
    ({ name, value: changes[name] ?? '', onChange: (event: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => set({ [name]: event.target.value }) })
  const rooms = changes.rooms ?? draftRooms(trip)
  const interests = changes.interests ?? trip.interests
  const scope = changes.lodgingScope ?? trip.accommodation_budget_scope ?? 'total'
  const newCurrency = !!changes.currency && !!trip.budget_currency && changes.currency !== trip.budget_currency

  async function update(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const problem = noteProblem(changes, trip)
    if (problem) return setNotice(problem)
    const parts = tripParts(changes, trip)
    const after = await onSend(tripNote(parts))
    if (!after) return // the chat shows what went wrong, and the form keeps everything
    const { labels, kept } = unsavedChanges(parts, changes, after)
    setChanges(kept)
    setNotice(labels.length ? 'Not saved yet: ' + labels.join(', ') + '. Check the concierge’s reply, then send again.' : 'All your updates were saved.')
  }

  return <details className="card details-form">
    <summary>Refine your trip details</summary>
    <form onSubmit={update}>
      <p className="muted">Fill in any details you’d like to add or change. Your update goes to the concierge. Finding hotels needs a city, your nationality, the rooms and an accommodation budget.</p>
      <fieldset disabled={pending} className="detail-inputs">
        <label>City or area<input {...field('city')} maxLength={80} placeholder={trip.region ?? 'City'} /></label>
        <label>Destination country<input {...field('country')} maxLength={80} placeholder={trip.country ?? 'Country'} /></label>
        <label>Travel start date<input {...field('start')} type="date" /></label>
        <label>Duration in days<input {...field('days')} type="number" min="1" max="60" placeholder={String(trip.num_days ?? '')} /></label>
        {rooms.length > 0
          ? <div className="field"><label>Travelers<input key="counted" readOnly value={guestCount(rooms)} aria-describedby="travelers-hint" /></label>
            <p id="travelers-hint" className="muted">Counted from your rooms</p></div>
          : <label>Travelers<input key="typed" {...field('travelers')} type="number" min="1" max="20" placeholder={String(trip.party_size ?? '')} /></label>}
        <label>Guest nationality<select {...field('nationality')}>
          <option value="">{trip.guest_nationality ? 'Keep ' + countryName(trip.guest_nationality) : 'Choose a nationality'}</option>
          {nationalities.map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select></label>
        <fieldset className="wide">
          <legend>Hotel rooms</legend>
          <RoomsEditor rooms={rooms} onChange={value => set({ rooms: value })} />
        </fieldset>
        <label>Trip budget<input {...field('budget')} type="number" min="0.01" step="0.01" placeholder={String(trip.budget_amount ?? '')} /></label>
        <div className="field"><label>Budget currency<select {...field('currency')} aria-describedby="currency-hint">
          <option value="">{trip.budget_currency ? 'Keep ' + trip.budget_currency : 'Choose a currency'}</option>
          {currencies.map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select></label>
          <p id="currency-hint" className="muted">{newCurrency && 'Enter your budgets again in ' + changes.currency + '. Amounts aren’t converted.'}</p></div>
        <div className="field"><label>Accommodation budget<input {...field('lodging')} type="number" min="0.01" step="0.01" aria-describedby="lodging-hint" placeholder={String(trip.accommodation_budget_amount ?? '')} /></label>
          <p id="lodging-hint" className="muted">For the full stay, not per night</p></div>
        <label>Accommodation budget is<select value={scope} onChange={event => set({ lodgingScope: event.target.value as TripChanges['lodgingScope'] })}>
          <option value="total">Total for everyone</option><option value="per_person">Per person</option></select></label>
        <fieldset className="wide">
          <legend>Interests</legend>
          <div className="controls interests">{interestOptions.map(interest => <label className="check" key={interest}>
            <input type="checkbox" checked={interests.includes(interest)}
              onChange={event => set({ interests: event.target.checked ? [...interests, interest] : interests.filter(item => item !== interest) })} />{interest}</label>)}</div>
        </fieldset>
      </fieldset>
      <div className="controls">
        <button type="submit" className="button primary" disabled={pending}>Send updates</button>
        <p role="status" className="muted">{notice}</p>
      </div>
    </form>
  </details>
}

function upcomingDate(monthsAhead: number) {
  const date = new Date()
  date.setDate(10)
  date.setMonth(date.getMonth() + monthsAhead)
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }).format(date)
}

// Starter prompts only fill the composer; nothing is sent until the traveler chooses to.
function starters() {
  return [
    ['flight_takeoff', 'A city break', 'I’d like a 5-day trip to Kyoto, Japan starting ' + upcomingDate(5) + ' for 2 people. Our budget is 3,000 euros in total and we love food and history.'],
    ['villa', 'Find a hotel', 'Plan 4 days in Rome, Italy from ' + upcomingDate(6) + ' for 2 adults in 1 room. Total budget 2,000 GBP, with 900 GBP for accommodation.'],
    ['forest', 'Somewhere outdoors', 'We are 4 friends hoping to spend a week hiking in Switzerland, starting ' + upcomingDate(7) + ', with 6,000 GBP in total.'],
  ] as const
}

function Thinking() {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 12_000)
    return () => clearTimeout(timer)
  }, [])
  return <div className="message concierge">
    <span className="avatar" aria-hidden="true"><Icon name="auto_awesome" /></span>
    <div className="bubble thinking">
      <span className="dots" aria-hidden="true"><i /><i /><i /></span>
      <span role="status">{slow ? 'Still thinking — the local model can take up to a minute.' : 'Your concierge is thinking…'}</span>
    </div>
  </div>
}

export function Planner({ trip, status, turns, canReview, draft, pending, pendingMessage, error, lodging, composer, destinationContext,
  hotelCount, online, onRetryConnection, onDraft, onSend }: {
  trip: TripSpec | null; status: Status; turns: Turn[]; canReview: boolean; draft: string; pending: boolean; pendingMessage: string;
  error: string; lodging: boolean; composer: Ref<HTMLTextAreaElement>; onDraft: (value: string) => void;
  destinationContext: { name: string; note: string } | null; hotelCount: number; online: boolean | null;
  onRetryConnection: () => void; onSend: SendNote
}) {
  const transcript = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight
  }, [turns.length, pending])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void onSend(draft)
  }

  function sendOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      if (!pending && draft.trim()) event.currentTarget.form?.requestSubmit()
    }
  }

  const lastTurn = turns.at(-1)
  const settled = !pending && !!lastTurn && !lastTurn.failed
  return <div className="planning-grid">
    <section className="stack">
      <Heading eyebrow={trip ? 'Refining your journey' : 'Concierge planning'} title={trip ? 'Shape your journey' : 'Let’s plan somewhere wonderful.'}>
        {trip ? 'Review the details as they come together, or add anything that’s missing.' : 'Tell us where you’d like to go and what you have in mind.'}
      </Heading>
      <button className="text-link summary-jump" type="button" onClick={() => {
        const summary = document.getElementById('trip-summary')
        summary?.scrollIntoView()
        summary?.focus({ preventScroll: true })
      }}>Jump to trip summary</button>
      <div className="card chat">
        <div className="transcript" role="log" aria-label="Planning conversation" ref={transcript} tabIndex={0}>
          {turns.length === 0 && !pending && <div className="chat-welcome">
            <span className="avatar large" aria-hidden="true"><Icon name="auto_awesome" /></span>
            <h2>Hello, I’m your travel concierge.</h2>
            <p className="muted">Tell me where you’d like to go, when, for how long, how many of you are travelling, and your budget. I’ll ask for anything that’s missing.</p>
            <ul className="starters" aria-label="Example requests">
              {starters().map(([icon, title, text]) => <li key={title}>
                <button type="button" className="starter" onClick={() => onDraft(text)}>
                  <Icon name={icon} /><span><strong>{title}</strong><span className="muted">{text}</span></span>
                </button>
              </li>)}
            </ul>
          </div>}
          {turns.map((turn, index) => <div className="turn" key={index}>
            <div className="message traveler">
              <div className="bubble"><span className="sr-only">You: </span>{turn.message}</div>
            </div>
            <div className={'message concierge' + (turn.failed ? ' failed' : '')}>
              <span className="avatar" aria-hidden="true"><Icon name={turn.failed ? 'error' : 'auto_awesome'} /></span>
              <div className="bubble"><span className="sr-only">Concierge: </span>{turn.reply}</div>
            </div>
          </div>)}
          {pending && <div className="turn">
            {pendingMessage && <div className="message traveler"><div className="bubble sending">{pendingMessage}</div></div>}
            <Thinking />
          </div>}
          {settled && status === 'confirmed' && hotelCount > 0 && <a className="chat-callout" href="#hotels">
            <Icon name="villa" /><span><strong>{hotelCount === 1 ? '1 stay' : hotelCount + ' stays'} matched your trip</strong>
            <span className="muted">Compare live offers and choose one for your budget.</span></span><Icon name="arrow_forward" />
          </a>}
          {settled && canReview && <a className="chat-callout" href="#confirmation">
            <Icon name="fact_check" /><span><strong>Your trip details are ready</strong>
            <span className="muted">Review the summary and confirm, or simply reply “yes”.</span></span><Icon name="arrow_forward" />
          </a>}
        </div>
        <form onSubmit={submit} className="composer">
          {online === false && <div className="banner" role="alert">
            <Icon name="cloud_off" /><p>The travel planner service isn’t reachable. Make sure the FastAPI backend is running.</p>
            <button type="button" className="text-link" onClick={onRetryConnection}>Check again</button>
          </div>}
          {destinationContext && <div className="row guide-context">
            <p><strong>Destination inspiration</strong> · {destinationContext.name}</p>
            {draft && !draft.includes(destinationContext.name) && <button className="text-link" type="button" disabled={pending}
              onClick={() => onDraft(destinationContext.note)}>Replace draft with destination note</button>}
          </div>}
          <label htmlFor="trip-message" className={turns.length && !lodging ? 'sr-only' : undefined}>
            {lodging ? 'Accommodation preferences' : turns.length ? 'Continue planning' : 'Describe your ideal trip'}
          </label>
          {error && <p className="error" role="alert"><Icon name="error" />{error}</p>}
          <div className="composer-field">
            <textarea id="trip-message" ref={composer} rows={2} required maxLength={1000} readOnly={pending}
              value={draft} onChange={event => onDraft(event.target.value)} onKeyDown={sendOnEnter} aria-describedby="message-hint message-length"
              placeholder={lodging ? 'Include your full-stay budget, star rating, or minimum guest score.' : turns.length ? 'Reply to your concierge…' : 'Where would you like to go?'} />
            <button className="button primary send" disabled={pending || !draft.trim()} aria-label={pending ? 'Sending' : 'Send message'}>
              <Icon name={pending ? 'hourglass_top' : 'send'} />
            </button>
          </div>
          <div className="row composer-meta">
            <p id="message-hint" className="muted">{lodging ? 'Use an explicit currency and mention accommodation when giving your lodging budget.' : 'Enter to send · Shift + Enter for a new line'}</p>
            <span id="message-length" className={'muted' + (draft.length > 900 ? ' warn' : '')}>{draft.length} / 1,000</span>
          </div>
        </form>
      </div>
      {trip && <DetailsForm trip={trip} pending={pending} onSend={onSend} />}
    </section>
    <Summary trip={trip} status={status} canReview={canReview} />
  </div>
}

export function Confirmation({ trip, status, canReview, pending, error, reply, onConfirm }: {
  trip: TripSpec | null; status: Status; canReview: boolean; pending: boolean; error: string; reply?: string; onConfirm: () => void
}) {
  const confirmed = status === 'confirmed'
  const preferences = [
    trip?.hotel_stars && plural(trip.hotel_stars, 'star'),
    trip?.min_review_score != null && 'Guest score ' + trip.min_review_score + '+',
    lodgingLabel(trip) && lodgingLabel(trip) + ' for the stay',
  ].filter(Boolean).join(' · ')
  return <div className="confirmation stack">
    <Heading eyebrow="Journey confirmation" title={confirmed ? 'Your journey is confirmed' : 'Review your journey details'}>
      {confirmed ? 'Review your confirmed details or continue to accommodation.' : 'Check the details below before confirming with your concierge.'}
    </Heading>
    <article className="card">
      <TripBanner trip={trip} label="Selected destination">{dateRange(trip) && <p>{dateRange(trip)}</p>}</TripBanner>
      <dl className="confirmation-grid">
        <div><dt>Destination</dt><dd>{destination(trip) || 'Needed'}</dd></div>
        <div><dt>Dates & duration</dt><dd>{[dateRange(trip), trip?.num_days && plural(trip.num_days, 'day')].filter(Boolean).join(' · ') || 'Needed'}</dd></div>
        <div><dt>Budget & currency</dt><dd>{budgetLabel(trip) || 'Needed'}</dd></div>
        <div><dt>Travelers</dt><dd>{trip?.party_size ? plural(trip.party_size, 'traveler') : 'Needed'}</dd></div>
        <div><dt>Hotel rooms</dt><dd>{trip?.rooms?.length ? <Lines items={roomLines(trip)} /> : 'None provided'}</dd></div>
        <div><dt>Guest nationality</dt><dd>{trip?.guest_nationality ? countryName(trip.guest_nationality) : 'None provided'}</dd></div>
        <div><dt>Interests</dt><dd className="capitalize">{trip?.interests.join(' · ') || 'None provided'}</dd></div>
        <div><dt>Hotel preferences</dt><dd>{preferences || 'None provided'}</dd></div>
      </dl>
      <div className="card-actions">
        {confirmed ? <p>Trip details have been confirmed by the concierge.</p> :
          <p>{canReview ? 'Confirming may return accommodation options for supported stays.' : 'Continue in the planner until the concierge asks you to confirm.'}</p>}
        {reply && !error && (confirmed || !canReview) && <p>{reply}</p>}
        <div className="controls"><a className="button outline" href="#planner">Edit details</a>
          {confirmed ? <a className="button primary" href="#hotels">Continue to accommodation</a> :
            <button className="button primary" onClick={onConfirm} disabled={!canReview || pending}>{pending ? 'Confirming…' : 'Confirm my trip'}</button>}
        </div>
        {pending && <p role="status">Waiting for your concierge…</p>}
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    </article>
  </div>
}
