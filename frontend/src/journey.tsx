import type { Booking, DailyPlan, Hotel, TripSpec } from './api'
import { isActive } from './booking'
import { dateRange, destination, Empty, Heading, Icon, money, plural, TripBanner } from './design'
import { HotelNeeds, missingHotelDetails, unsentNote, type Status } from './planning'

function stayLength(trip: TripSpec | null) {
  return trip?.num_days && trip.num_days > 1 ? plural(trip.num_days - 1, 'night') : ''
}

function tripFacts(trip: TripSpec | null) {
  return [dateRange(trip), trip?.num_days && plural(trip.num_days, 'day'), trip?.party_size && plural(trip.party_size, 'traveler')].filter(Boolean).join(' · ')
}

function Stars({ hotel }: { hotel: Hotel }) {
  return hotel.stars == null ? 'Star rating unavailable' : plural(hotel.stars, 'star')
}

function Reason({ hotel }: { hotel: Hotel }) {
  if (!hotel.recommendation_reason) return null
  return <p className="reason"><Icon name="auto_awesome" /><span><strong>Why it’s recommended</strong> {hotel.recommendation_reason}</span></p>
}

function StarRow({ hotel }: { hotel: Hotel }) {
  if (hotel.stars == null || hotel.stars < 1) return <p className="eyebrow">Star rating unavailable</p>
  return <p className="star-row"><span className="sr-only">{plural(hotel.stars, 'star')} hotel</span>
    {Array.from({ length: Math.min(Math.floor(hotel.stars), 5) }, (_, index) => <Icon key={index} name="star" />)}
    {hotel.stars < 5 && hotel.stars % 1 >= 0.5 && <Icon name="star_half" />}
  </p>
}

// Derived from the quoted full-stay total; the backend checks out after num_days - 1 nights.
function nightlyRate(trip: TripSpec | null, hotel: Hotel) {
  const nights = trip?.num_days && trip.num_days > 1 ? trip.num_days - 1 : null
  const total = Number(hotel.stay_total)
  return nights && Number.isFinite(total) ? Math.round(total / nights * 100) / 100 : null
}

export const noFilters = { name: '', stars: '', score: '', price: '', sort: 'recommended' }
export type HotelFilters = typeof noFilters

const sorts: Record<string, { label: string; order?: (a: Hotel, b: Hotel) => number }> = {
  recommended: { label: '' },
  price: { label: 'lowest stay total first', order: (a, b) => Number(a.stay_total) - Number(b.stay_total) },
  score: { label: 'highest guest score first', order: (a, b) => Number(b.guest_score ?? -1) - Number(a.guest_score ?? -1) },
  stars: { label: 'most stars first', order: (a, b) => (b.stars ?? -1) - (a.stars ?? -1) },
}

export function Hotels({ trip, hotels, status, reply, compared, selected, filters, searching = false, error = '',
  canReview = false, unsent = false, onFilters, onCompare, onClearCompared, onSelect, onPreferences, onAddDetails, onSearchAgain }: {
  trip: TripSpec | null; hotels: Hotel[]; status: Status; reply?: string; compared: Hotel[]; selected?: Hotel;
  filters: HotelFilters; searching?: boolean; error?: string; canReview?: boolean; unsent?: boolean; onFilters: (filters: HotelFilters) => void
  onCompare: (hotel: Hotel) => void; onClearCompared: () => void; onSelect: (hotel: Hotel) => void
  onPreferences: () => void; onAddDetails: (field: string) => void; onSearchAgain: () => void
}) {
  const incomplete = missingHotelDetails(trip).length > 0
  const { name, stars, score, price, sort } = filters
  const set = (changes: Partial<HotelFilters>) => onFilters({ ...filters, ...changes })
  const filtered = !!(name.trim() || stars || score || price)
  const clear = () => onFilters({ ...noFilters, sort })
  const { label: sortLabel, order } = sorts[sort] ?? sorts.recommended
  const results = hotels.filter(hotel => (hotel.name + ' ' + (hotel.address ?? '')).toLowerCase().includes(name.trim().toLowerCase()) &&
    (!stars || hotel.stars === Number(stars)) &&
    (!score || (hotel.guest_score != null && Number(hotel.guest_score) >= Number(score))) &&
    (!price || Number(hotel.stay_total) <= Number(price)))
  // The backend only sends reasons when the AI ranked the offers; otherwise they come by guest score.
  const personalized = hotels.some(hotel => hotel.recommendation_reason)
  if (order) results.sort(order)

  return <div className="stack">
    <Heading eyebrow={['Tailored accommodations', dateRange(trip)].filter(Boolean).join(' · ')}
      title={destination(trip) ? 'Curated stays for ' + destination(trip) : 'Discover your stay'}>
      {tripFacts(trip) || 'Review accommodation options for your confirmed trip.'}
    </Heading>
    {hotels.length === 0 && searching ? <Empty icon="travel_explore" title="Working on your trip">
      <p className="thinking" role="status"><span className="dots" aria-hidden="true"><i /><i /><i /></span>Waiting for your concierge…</p>
      <p className="muted">A hotel search can take up to a minute.</p>
    </Empty> : hotels.length === 0 ? <Empty icon="villa" title={status === 'confirmed' ? 'Accommodation for your journey' : 'Confirm your trip to continue'}>
      {status === 'confirmed' && error && <p className="error" role="alert">{error}</p>}
      {status !== 'confirmed' ? <p>{canReview ? 'Your trip details are ready. Confirm them to search for hotels.' : 'Return to your planner to complete and confirm your trip details.'}</p> :
        incomplete ? <p>Your trip is confirmed. The hotel search only needs these details:</p> : !error && <p>{reply}</p>}
      {/* only what this trip lacks, never what the traveler already gave */}
      {status === 'confirmed' && incomplete && <div className="still-needed"><HotelNeeds trip={trip} onAdd={onAddDetails} /></div>}
      {unsent && <p>{unsentNote}</p>}
      {status === 'confirmed' ? <div className="controls">
        {!incomplete && <button className="button primary" onClick={onSearchAgain}>Search again</button>}
        <button className={'button ' + (incomplete ? 'primary' : 'outline')} onClick={onPreferences}>{incomplete ? 'Add hotel details' : 'Set accommodation preferences'}</button>
      </div> : <a href={canReview ? '#confirmation' : '#planner'} className="button primary">{canReview ? 'Review and confirm' : 'Return to planner'}</a>}
    </Empty> : <>
      {searching && <p className="thinking" role="status"><span className="dots" aria-hidden="true"><i /><i /><i /></span>Updating your trip. These stays may change.</p>}
      <section className="card filters" aria-label="Filter hotel results">
        <label>Hotel name or address
          <input type="search" placeholder="Any hotel" value={name} onChange={event => set({ name: event.target.value })} />
        </label>
        <label>Maximum stay total{trip?.budget_currency && ' (' + trip.budget_currency + ')'}
          <input type="number" min="0" step="0.01" placeholder="Any price" value={price} onChange={event => set({ price: event.target.value })} />
        </label>
        <label>Hotel stars<select value={stars} onChange={event => set({ stars: event.target.value })}><option value="">All ratings</option>
          {[...new Set(hotels.map(hotel => hotel.stars))].filter(value => value != null).sort((a, b) => b - a).map(value => <option key={value} value={value}>{plural(value, 'star')}</option>)}
        </select></label>
        <label>Guest score<select value={score} onChange={event => set({ score: event.target.value })}><option value="">All scores</option>
          {[7, 8, 9].map(value => <option key={value} value={value}>{value}+</option>)}
        </select></label>
        <label>Sort by<select value={sort} onChange={event => set({ sort: event.target.value })}><option value="recommended">Recommendation order</option>
          <option value="price">Lowest stay total</option><option value="score">Highest guest score</option><option value="stars">Most stars</option></select></label>
        {filtered && results.length > 0 && <button className="button outline" onClick={clear}>Clear filters</button>}
        <button className="button outline" onClick={onPreferences}>Edit search preferences</button>
      </section>
      <p role="status" className="muted">Showing {results.length} of {hotels.length} {hotels.length === 1 ? 'offer' : 'offers'}, {sortLabel ? sortLabel : personalized ? 'recommended by AI for your interests' : 'ranked by guest score'}. Select up to three to compare. Prices are full-stay totals for all your rooms.</p>
      {results.length === 0 && <Empty icon="search" title="No stays match these filters"><button className="button outline" onClick={clear}>Clear filters</button></Empty>}
      <div className="hotel-grid">{results.map(hotel => {
        const checked = compared.some(item => item.hotel_id === hotel.hotel_id)
        const rank = hotels.indexOf(hotel) + 1
        const isSelected = selected?.hotel_id === hotel.hotel_id
        const perNight = nightlyRate(trip, hotel)
        return <article className={'card stay-card' + (isSelected ? ' is-selected' : '')} key={hotel.hotel_id}>
          <div className="stay-mark">
            {sort === 'recommended' && <span className="rank">{rank === 1 ? 'Top pick' : '#' + rank}</span>}
            {isSelected && <span className="rank selected-tag"><Icon name="check" />Your stay</span>}
            <Icon name="villa" />
          </div>
          <div className="card-body">
            <StarRow hotel={hotel} />
            <h2>{hotel.name}</h2>
            {hotel.address && <p className="address"><Icon name="location_on" />{hotel.address}</p>}
            {hotel.guest_score == null ? <p className="muted">Guest score unavailable</p> :
              <p className="score"><span className="score-badge">{hotel.guest_score}</span> guest score out of 10</p>}
            <Reason hotel={hotel} />
          </div>
          <div className="card-actions">
            <div><strong className="price">{money(hotel.stay_total, hotel.currency)}</strong>
              <p className="muted">{[stayLength(trip) || 'Full stay', perNight && '≈ ' + money(perNight, hotel.currency) + ' / night'].filter(Boolean).join(' · ')}</p></div>
            <div className="controls">
              <label className="check"><input type="checkbox" checked={checked} disabled={!checked && compared.length >= 3} onChange={() => onCompare(hotel)} />Compare<span className="sr-only"> {hotel.name}</span></label>
              <button className="button primary" disabled={selected?.hotel_id === hotel.hotel_id} onClick={() => onSelect(hotel)}>{selected?.hotel_id === hotel.hotel_id ? 'Selected' : 'Select stay'}</button>
            </div>
          </div>
        </article>
      })}</div>
      {compared.length > 0 && <section className="card compare-bar" aria-label="Stays to compare">
        <p><strong>{compared.length} of 3 to compare</strong><span className="names">{compared.map(hotel => hotel.name).join(' · ')}</span></p>
        <div className="controls"><button className="text-link" onClick={onClearCompared}>Clear</button>
          {compared.length >= 2 ? <a className="button primary" href="#compare"><Icon name="compare_arrows" />Compare selected ({compared.length})</a> : <span className="muted">Choose one more</span>}</div>
      </section>}
    </>}
  </div>
}

export function Comparison({ hotels, trip, selected, onSelect, onRemove }: {
  hotels: Hotel[]; trip: TripSpec | null; selected?: Hotel; onSelect: (hotel: Hotel) => void; onRemove: (hotel: Hotel) => void
}) {
  const rows = [
    ['Total stay price', (hotel: Hotel) => money(hotel.stay_total, hotel.currency)],
    ['Star classification', (hotel: Hotel) => hotel.stars == null ? 'Unavailable' : plural(hotel.stars, 'star')],
    ['Guest score', (hotel: Hotel) => hotel.guest_score == null ? 'Unavailable' : hotel.guest_score + ' / 10'],
    ['Address', (hotel: Hotel) => hotel.address ?? 'Unavailable'],
    ['Why it’s recommended', (hotel: Hotel) => hotel.recommendation_reason ?? 'No specific match found'],
    ['Trip budget after stay', (hotel: Hotel) => {
      const balance = budgetNumbers(trip, hotel).balance
      return balance == null ? 'Unavailable' : money(balance, hotel.currency)
    }],
  ] as const
  return <div className="stack">
    <a className="text-link back" href="#hotels">Back to all stays</a>
    <Heading title="Compare selected stays">{[stayLength(trip), tripFacts(trip)].filter(Boolean).join(' · ')}</Heading>
    {hotels.length < 2 ? <Empty icon="compare_arrows" title="Choose at least two stays"><a className="button primary" href="#hotels">Browse stays</a></Empty> :
      <div className="card comparison-scroll" role="region" tabIndex={0} aria-label="Scrollable hotel comparison">
        <table className="comparison">
          <thead><tr><th scope="col"><h2>Property overview</h2></th>{hotels.map(hotel => <th scope="col" key={hotel.hotel_id}>
            <h2>{hotel.name}</h2><button className="button outline" disabled={hotel.hotel_id === selected?.hotel_id} onClick={() => onSelect(hotel)}>
              {hotel.hotel_id === selected?.hotel_id ? 'Selected stay' : 'Select stay'}
            </button>
            <button className="text-link" aria-label={'Remove ' + hotel.name + ' from the comparison'} onClick={() => onRemove(hotel)}>Remove</button>
          </th>)}</tr></thead>
          <tbody>{rows.map(([label, getValue]) => <tr key={label}><th scope="row">{label}</th>{hotels.map(hotel => <td key={hotel.hotel_id}>{getValue(hotel)}</td>)}</tr>)}</tbody>
        </table>
      </div>}
  </div>
}

function budgetNumbers(trip: TripSpec | null, hotel?: Hotel) {
  const groupSize = trip?.budget_scope === 'per_person' ? trip.party_size : 1
  const cap = trip?.budget_amount != null && trip.budget_currency && groupSize
    ? Math.round(trip.budget_amount * groupSize * 100) / 100 : null
  const stay = hotel && hotel.currency === trip?.budget_currency ? Number(hotel.stay_total) : null
  const balance = cap != null && stay != null ? Math.round((cap - stay) * 100) / 100 : null
  return { cap, stay, balance }
}

const bookingLabels = { confirmed: 'Test booking confirmed', pending: 'Waiting for the hotel provider', cancelled: 'Test booking cancelled', failed: 'Booking not completed' }

export function Overview({ trip, status, selected, plan, booking }: {
  trip: TripSpec | null; status: Status; selected?: Hotel; plan?: DailyPlan; booking?: Booking
}) {
  const { cap, balance } = budgetNumbers(trip, selected)
  const milestones = [
    ['Trip brief', trip ? 'Details started' : 'Awaiting your first note', !!trip],
    ['Details confirmed', status === 'confirmed' ? 'Confirmed by the concierge' : 'Awaiting confirmation', status === 'confirmed'],
    ['Hotel selected', selected?.name ?? 'No stay selected', !!selected],
    ['Hotel booking', booking ? bookingLabels[booking.status] : 'Not booked yet', booking?.status === 'confirmed'],
    ['Daily itinerary', plan ? plural(plan.days.length, 'day') + ' planned' : 'Not created yet', !!plan],
  ] as const
  return <div className="stack">
    <section className="overview-hero card"><TripBanner trip={trip} heading="h1" label={status === 'confirmed' ? 'Confirmed journey' : 'Trip overview'}>
      {tripFacts(trip) && <p>{tripFacts(trip)}</p>}
      <div className="controls">
        <a className="button light" href="#planner">{trip ? 'Edit journey' : 'Plan your journey'}</a>
        {status === 'confirmed' && <a className="button light" href="#confirmation">Review confirmed details</a>}
      </div>
    </TripBanner></section>
    <section className="card card-body"><h2>Journey readiness</h2><ul className="milestones">
      {milestones.map(([title, text, done]) => <li key={title}><Icon name={done ? 'check_circle' : 'schedule'} /><div><strong>{title}</strong><p className="muted">{text}</p></div></li>)}
    </ul></section>
    <div className="overview-grid">
      <article className="card card-body stack">
        <p className="eyebrow">Selected accommodation</p><h2>{selected?.name ?? 'No stay selected'}</h2>
        {selected && <><p><Stars hotel={selected} />{selected.guest_score && ' · Guest score ' + selected.guest_score + ' / 10'}</p><p>{money(selected.stay_total, selected.currency)}{stayLength(trip) && ' · ' + stayLength(trip)}</p></>}
        <div className="controls">
          {selected && <a className="button primary" href="#booking">{isActive(booking) ? 'View booking' : 'Book this stay'}</a>}
          <a className="button outline" href="#hotels">{selected ? 'Change stay' : 'Browse stays'}</a>
          {selected && <a className="button outline" href="#itinerary">{plan ? 'View itinerary' : 'Plan your days'}</a>}
        </div>
      </article>
      <article className="card card-body stack budget-tint">
        <p className="eyebrow">Budget summary</p><h2>{cap == null ? 'Budget pending' : money(cap, trip?.budget_currency ?? null)}</h2>
        {balance != null && <p>{money(balance, trip?.budget_currency ?? null)} after the selected stay</p>}
        <a className="text-link" href="#budget">Full breakdown</a>
      </article>
    </div>
  </div>
}

export function Budget({ trip, selected }: { trip: TripSpec | null; selected?: Hotel }) {
  const currency = trip?.budget_currency ?? null
  const { cap, stay, balance } = budgetNumbers(trip, selected)
  const share = stay != null && cap != null && cap > 0 ? Math.round(stay / cap * 100) : null
  const display = (value: number | null) => value == null ? 'Pending' : money(value, currency)
  return <div className="stack">
    <Heading eyebrow={destination(trip) || undefined} title="Budget overview">
      See your trip budget and the effect of a selected stay on what remains.
    </Heading>
    <section className="budget-metrics">
      <article className="card card-body"><p>Full trip budget</p><h2>{display(cap)}</h2><p className="muted">{tripFacts(trip)}</p></article>
      <article className="card card-body"><p>Selected accommodation</p><h2>{display(stay)}</h2><p className="muted">{selected?.name ?? 'Select a stay to include its quote'}</p></article>
      <article className="card card-body budget-tint"><p>Balance after accommodation</p><h2>{display(balance)}</h2><p className="muted">{balance != null && balance < 0 ? 'The selected stay exceeds your trip budget' : 'Before other trip costs'}</p></article>
    </section>
    <section className="budget-grid">
      <article className="card card-body stack"><h2>Allocation split</h2>
        {share == null ? <p className="muted">Set a trip budget and select a stay in the same currency to see the split.</p> :
          <><div className="allocation-ring" style={{ background: `conic-gradient(var(--forest) ${Math.min(share, 100)}%, var(--stone) 0)` }}><span>{share}%</span></div>
          <p className="center">Share of the trip budget for the selected stay</p></>}
      </article>
      <article className="card card-body stack"><h2>Category breakdown</h2>
        <dl className="budget-lines">
          <div><dt>Accommodation</dt><dd>{display(stay)}</dd></div>
          <div><dt>Food & culinary</dt><dd>Unestimated</dd></div>
          <div><dt>Activities & culture</dt><dd>Unestimated</dd></div>
          <div><dt>Transportation</dt><dd>Unestimated</dd></div>
          <div><dt>Balance after accommodation</dt><dd>{display(balance)}</dd></div>
        </dl>
      </article>
    </section>
  </div>
}
