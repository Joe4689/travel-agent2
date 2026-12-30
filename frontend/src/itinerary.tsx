import { PlannerError, type DailyPlan, type DayPlan, type Hotel, type PlanPlace, type PlanRequest, type TravelLeg, type TripSpec } from './api'
import { destination, Empty, Heading, Icon, plural } from './design'
import type { Status } from './planning'

// POST /plan refuses longer trips.
export const maxPlanDays = 14

const times = [['morning', 'Morning'], ['lunch', 'Lunch'], ['afternoon', 'Afternoon'], ['dinner', 'Dinner']] as const
const placeTypes = { restaurant: 'Restaurant', mall: 'Shopping', attraction: 'Attraction' }

/** What POST /plan needs, or null while the trip can't be planned. Two equal requests give the same plan. */
export function planRequest(trip: TripSpec | null, status: Status, hotel?: Hotel): PlanRequest | null {
  const country = trip?.country?.trim()
  if (!trip || !hotel || !country || !trip.num_days || trip.num_days > maxPlanDays || status !== 'confirmed') return null
  return {
    city: trip.region?.trim() || country,
    country,
    num_days: trip.num_days,
    start_date: trip.start_date,
    interests: trip.interests,
    hotel_id: hotel.hotel_id,
    hotel_name: hotel.name.slice(0, 200), // the longest name that the backend accepts
    latitude: hotel.latitude ?? null,
    longitude: hotel.longitude ?? null,
  }
}

export function planFailure(failure: unknown) {
  if (failure instanceof PlannerError && failure.status === 404) {
    return 'We couldn’t find places to visit near this hotel. Choose another stay, or change your interests with the concierge.'
  }
  if (failure instanceof PlannerError && failure.status && failure.status >= 500) {
    return 'The itinerary service is unavailable right now. Please try again shortly.'
  }
  return failure instanceof Error ? failure.message : 'Could not create your itinerary. Please try again.'
}

function distance(meters: number | null) {
  if (meters == null) return ''
  return ' (' + (meters < 1000 ? meters + ' m' : new Intl.NumberFormat('en', { maximumFractionDigits: 1 }).format(meters / 1000) + ' km') + ')'
}

function duration(minutes: number) {
  if (minutes < 1) return 'under 1 min'
  const hours = Math.floor(minutes / 60)
  return [hours && hours + ' h', minutes % 60 && minutes % 60 + ' min'].filter(Boolean).join(' ')
}

/** Walking or driving, whichever is known. An unknown time is never shown as zero. */
function travel(walkMinutes: number | null, walkMeters: number | null, driveMinutes: number | null, driveMeters: number | null) {
  return [
    walkMinutes != null && duration(walkMinutes) + ' walk' + distance(walkMeters),
    driveMinutes != null && duration(driveMinutes) + ' drive' + distance(driveMeters),
  ].filter(Boolean).join(' or ')
}

function Leg({ leg, prefix = '' }: { leg: TravelLeg | null; prefix?: string }) {
  const text = leg && travel(leg.walk_time_minutes, leg.walk_distance_meters, leg.drive_time_minutes, leg.drive_distance_meters)
  return <p className="leg"><Icon name="directions_walk" /><span>{prefix}{text || 'Travel time unavailable'}</span></p>
}

function Place({ place }: { place: PlanPlace }) {
  const cuisine = place.cuisine?.split(';').map(item => item.trim().replaceAll('_', ' ')).filter(Boolean).join(', ')
  return <>
    <div className="chips"><span className="chip">{placeTypes[place.type]}</span>{place.famous && <span className="chip sand">Famous sight</span>}</div>
    <h3>{place.name}</h3>
    {place.address && <p className="address"><Icon name="location_on" />{place.address}</p>}
    {cuisine && <p className="muted">Cuisine: {cuisine}</p>}
    {place.opening_hours && <p className="muted">Opening hours: {place.opening_hours}</p>}
    {place.website && <a className="text-link" href={place.website} target="_blank" rel="noopener noreferrer">Website<span className="sr-only"> of {place.name} (opens in a new tab)</span></a>}
  </>
}

function dayDate(date: string | null) {
  const value = new Date(date + 'T00:00:00Z')
  return Number.isNaN(value.getTime()) ? '' :
    new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(value)
}

function Day({ day }: { day: DayPlan }) {
  const total = travel(day.total_walk_time_minutes, day.total_walk_distance_meters, day.total_drive_time_minutes, day.total_drive_distance_meters)
  const title = 'day-' + day.day
  return <article className="card day" aria-labelledby={title}>
    <header className="day-heading">
      <h2 id={title}>Day {day.day}</h2>
      {dayDate(day.date) && <p className="muted">{dayDate(day.date)}</p>}
    </header>
    <ol className="stops">{times.map(([time, label]) => {
      const slot = day.slots.find(item => item.time_of_day === time)
      return <li key={time}>
        <p className="eyebrow">{label}</p>
        {slot ? <div><Leg leg={slot.travel_from_previous} /><Place place={slot.place} /></div> : <p className="muted">Free time</p>}
      </li>
    })}</ol>
    {day.slots.length > 0 && <footer className="day-footer">
      <Leg leg={day.return_to_hotel} prefix="Back to the hotel: " />
      <p className="muted">{total ? 'Travel for the whole day: ' + total : 'Total travel time unavailable'}</p>
    </footer>}
  </article>
}

export function Itinerary({ trip, status, selected, plan, pending, error, onCreate }: {
  trip: TripSpec | null; status: Status; selected?: Hotel; plan?: DailyPlan; pending: boolean; error: string; onCreate: () => void
}) {
  const days = trip?.num_days ?? 0
  return <div className="stack">
    <Heading eyebrow={destination(trip) || undefined} title="Daily itinerary">
      {plan ? 'Starting from ' + plan.anchor_hotel.name + ' each day.' : 'Sights, activities and meals for each day, planned around your hotel.'}
    </Heading>
    {status !== 'confirmed' ? <Empty icon="calendar_month" title="Confirm your trip first">
      <p>Your itinerary uses your confirmed destination, dates and interests.</p>
      <a href="#planner" className="button primary">Go to the planner</a>
    </Empty> : days > maxPlanDays ? <Empty icon="calendar_month" title={'Itineraries cover up to ' + maxPlanDays + ' days'}>
      <p>Your trip is {plural(days, 'day')} long. To get a daily itinerary, shorten the trip to {maxPlanDays} days or fewer.</p>
      <a href="#planner" className="button primary">Edit trip details</a>
    </Empty> : !selected ? <Empty icon="villa" title="Select a hotel first">
      <p>Each day starts and ends at your hotel, so choose where you’ll stay.</p>
      <a href="#hotels" className="button primary">Browse stays</a>
    </Empty> : plan ? <>
      {(plan.status === 'partial' || plan.warnings.length > 0) && <section className="card card-body plan-notice" aria-label="About this itinerary">
        <Icon name="info" /><div>
          {plan.status === 'partial' && <h2>Some days have free time</h2>}
          {plan.warnings.map(warning => <p key={warning}>{warning}</p>)}
        </div>
      </section>}
      <div className="days">{plan.days.map(day => <Day day={day} key={day.day} />)}</div>
      <p className="muted">Travel times are estimates, and opening hours can change, so check before you go. Powered by <a className="text-link" href="https://www.geoapify.com/" target="_blank" rel="noopener noreferrer">Geoapify</a>.
        {' '}Map data © <a className="text-link" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a>.</p>
    </> : <Empty icon="calendar_month" title={'Plan your ' + plural(days, 'day') + ' around ' + selected.name}>
      {pending ? <div role="status"><p className="thinking"><span className="dots" aria-hidden="true"><i /><i /><i /></span>Creating your itinerary…</p>
        <p className="muted">The first itinerary for an area can take a minute or so.</p></div> : <>
        {error && <p role="alert" className="error">{error}</p>}
        <button type="button" className="button primary" onClick={onCreate}>{error ? 'Try again' : 'Create my itinerary'}</button>
        {error && <a href="#hotels" className="text-link">Change stay</a>}
      </>}
    </Empty>}
  </div>
}
