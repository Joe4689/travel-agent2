import { useEffect, useRef, type ReactNode } from 'react'
import type { TripSpec, User } from './api'
import { destinationLink, destinations } from './destinations'

export const pages = ['planner', 'confirmation', 'hotels', 'compare', 'booking', 'bookings', 'overview', 'itinerary', 'budget'] as const
export type Page = (typeof pages)[number]

export function Icon({ name }: { name: string }) {
  return <span className="icon" aria-hidden="true">{name}</span>
}

export function Brand() {
  return <a className="brand" href="#home"><Icon name="explore" />Travel Planner</a>
}

const navigation = [
  ['planner', 'Plan trip'], ['hotels', 'Hotels'], ['booking', 'Booking'], ['overview', 'Trip overview'],
  ['itinerary', 'Itinerary'], ['budget', 'Budget'],
] as const

export function Header({ page, hasTrip, hotelCount, pending, onReset, user, loggingOut, onLogOut }: {
  page: Page; hasTrip: boolean; hotelCount: number; pending: boolean; onReset: () => void
  user: User; loggingOut: boolean; onLogOut: () => void
}) {
  const current = page === 'confirmation' ? 'planner' : page === 'compare' ? 'hotels' : page === 'bookings' ? 'booking' : page
  const nav = useRef<HTMLElement>(null)
  // on a phone the links scroll sideways, so keep the current one in view
  useEffect(() => {
    const link = nav.current?.querySelector<HTMLElement>('[aria-current]')
    if (nav.current && link) nav.current.scrollLeft = link.offsetLeft - nav.current.offsetLeft - (nav.current.clientWidth - link.offsetWidth) / 2
  }, [current])
  return <header className="workspace-header"><div className="frame workspace-nav">
    <Brand />
    <nav aria-label="Trip navigation" ref={nav}>
      {navigation.map(([key, label]) => <a key={key} href={'#' + key} aria-current={key === current ? 'page' : undefined}>
        {label}{key === 'hotels' && hotelCount > 0 && <span className="nav-count">{hotelCount}<span className="sr-only"> stays found</span></span>}
      </a>)}
    </nav>
    <div className="header-actions">
      {hasTrip && <button className="button outline reset" type="button" disabled={pending} onClick={onReset}>New trip</button>}
      <span className="account" title={user.email}><Icon name="account_circle" /><span className="sr-only">Logged in as </span><span className="account-name">{user.full_name}</span></span>
      <button className="text-link log-out" type="button" disabled={loggingOut} onClick={onLogOut}>{loggingOut ? 'Logging out…' : 'Log out'}</button>
    </div>
  </div></header>
}

const steps = [
  ['planner', 'Share your trip details', 'Go to the planner'], ['confirmation', 'Confirm your trip', 'Review and confirm'],
  ['hotels', 'Choose your stay', 'Browse stays'], ['booking', 'Book your stay', 'Go to booking'],
  ['itinerary', 'Create your itinerary', 'Go to your itinerary'],
] as const

/** Where the traveler is in the whole plan, and the way to the next step. `done` follows the order of the steps. */
export function TripProgress({ page, done }: { page: Page; done: boolean[] }) {
  const at = done.indexOf(false)
  const [target, title, action] = steps[at] ?? ['overview', 'Your trip is ready', 'See your trip overview']
  return <section className="trip-progress" aria-label="Trip progress"><div className="frame">
    <p>{at >= 0 && <><strong>Step {at + 1} of {steps.length}</strong> · </>}{title}</p>
    <span className="progress-steps" aria-hidden="true">{steps.map(([key], index) =>
      <i key={key} className={done[index] ? 'done' : index === at ? 'current' : undefined} />)}</span>
    {page !== target && <a className="text-link" href={'#' + target}>{action}</a>}
  </div></section>
}

export function photo(asset: string) {
  return import.meta.env.BASE_URL + (asset === 'santorini' ? 'aegean.jpg' : 'stitch-' + asset + '.jpg')
}

export function Landing({ user }: { user: User | null | undefined }) {
  return <>
    <header className="landing-top"><div className="frame landing-nav"><Brand /><nav aria-label="Main navigation">
      <a href="#explore">Explore</a><a href="#how-it-works">How it works</a>
      {user === null && <><a href="#login">Log in</a><a href="#signup">Sign up</a></>}
      {user && <a href="#planner">My trip</a>}
    </nav></div></header>
    <main id="main-content" tabIndex={-1}>
    <section className="hero" id="home">
      <img className="hero-photo" src={photo('amalfi')} alt="" fetchPriority="high" />
      <div className="hero-shade" />
      <div className="frame hero-content">
        <p className="eyebrow">Your next journey starts here</p>
        <h1>The world is waiting.<br />Where will you go?</h1>
        <p>Discover places, plan meaningful experiences, and make every journey yours.</p>
        <a className="button primary" href="#planner">Plan your journey</a>
      </div>
    </section>
    <section className="frame editorial-section" id="explore">
      <div className="section-heading">
        <p className="eyebrow">Curated destinations</p>
        <h2>Places shaped by stillness and craft</h2>
      </div>
      <div className="destination-grid">
        {destinations.map(guide => <article className="card destination-card" key={guide.asset}>
          <img src={photo(guide.asset)} alt="" loading="lazy" />
          <div className="card-body">
            <p className="eyebrow">{guide.country}</p><h3>{guide.name}</h3><p>{guide.description}</p>
            <a href={destinationLink(guide)} className="text-link">Explore {guide.name}</a>
          </div>
        </article>)}
      </div>
    </section>
    <section className="process" id="how-it-works"><div className="frame editorial-section">
      <div className="section-heading"><p className="eyebrow">How it works</p><h2>Thoughtful planning, without the noise</h2></div>
      <div className="destination-grid">
        <article><Icon name="chat_bubble_outline" /><h3>Share your vision naturally</h3><p>Describe where you want to go, how long you have, and what you enjoy.</p></article>
        <article><Icon name="tune" /><h3>Refine the essentials</h3><p>Complete the dates, budget, and traveler count in one planning workspace.</p></article>
        <article><Icon name="villa" /><h3>Discover available stays</h3><p>For supported trips, compare hotel recommendations and total stay prices.</p></article>
      </div>
    </div></section>
    <section className="frame editorial-section"><div className="editorial-cta">
      <h2>Ready to shape your next journey?</h2><a href="#planner" className="button light">Plan your journey</a>
    </div></section>
    </main>
    <footer className="landing-footer"><div className="frame landing-nav"><Brand /><nav aria-label="Footer navigation"><a href="#explore">Destinations</a><a href="#how-it-works">How it works</a></nav></div></footer>
  </>
}

export function Heading({ eyebrow, title, children, action }: {
  eyebrow?: string; title: string; children?: ReactNode; action?: ReactNode
}) {
  return <header className="page-heading">
    <div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{children && <p className="intro">{children}</p>}</div>
    {action}
  </header>
}

export function destination(trip: TripSpec | null) {
  const region = trip?.region?.trim()
  const country = trip?.country?.trim()
  // The agent sometimes stores the country as the region too; show it once.
  if (region && country && region.toLowerCase() === country.toLowerCase()) return country
  return [region, country].filter(Boolean).join(', ')
}

export function tripPhoto(trip: TripSpec | null) {
  const region = trip?.region?.toLowerCase() ?? ''
  if (trip?.country === 'Italy' && region.includes('amalfi')) return photo('amalfi')
  const match = destinations.find(item => item.country === trip?.country && region === item.name.toLowerCase())
  return match ? photo(match.asset) : undefined
}

export function TripBanner({ trip, label, heading = 'h2', children }: {
  trip: TripSpec | null; label: string; heading?: 'h1' | 'h2'; children?: ReactNode
}) {
  const src = tripPhoto(trip)
  const Title = heading
  return <div className={'trip-banner' + (src ? ' has-photo' : '')}>
    {src && <img src={src} alt="" />}
    <div><p className="eyebrow">{label}</p><Title>{destination(trip) || 'Your journey'}</Title>{children}</div>
  </div>
}

export function dateRange(trip: TripSpec | null) {
  if (!trip?.start_date) return ''
  const start = new Date(trip.start_date + 'T00:00:00Z')
  const format = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
  if (!trip.num_days || trip.num_days === 1) return format.format(start)
  const end = new Date(start)
  end.setUTCDate(start.getUTCDate() + trip.num_days - 1)
  return format.formatRange(start, end)
}

export function money(amount: number | string, currency: string | null) {
  const number = Number(amount)
  // three decimals for the few currencies that have them, such as KWD
  const value = Number.isFinite(number) ? new Intl.NumberFormat('en', {
    minimumFractionDigits: Number.isInteger(number) ? 0 : 2, maximumFractionDigits: 3,
  }).format(Math.round(number * 1000) / 1000) : amount
  return currency ? currency + ' ' + value : value
}

const regionNames = new Intl.DisplayNames(['en'], { type: 'region' })
const currencyNames = new Intl.DisplayNames(['en'], { type: 'currency' })

export function countryName(code: string) {
  return regionNames.of(code) ?? code
}

export function currencyName(code: string) {
  return currencyNames.of(code) ?? code
}

export function roomLines(trip: TripSpec | null) {
  return (trip?.rooms ?? []).map((room, index) => 'Room ' + (index + 1) + ': ' + plural(room.adults, 'adult') +
    (room.children_ages.length ? ', ' + (room.children_ages.length === 1 ? 'child aged ' : 'children aged ') + room.children_ages.join(', ') : ''))
}

export function lodgingLabel(trip: TripSpec | null) {
  return trip?.accommodation_budget_amount == null ? '' : money(trip.accommodation_budget_amount, trip.budget_currency) +
    (trip.accommodation_budget_scope === 'per_person' ? ' per person' : ' total')
}

export function Lines({ items }: { items: string[] }) {
  return items.map(item => <span className="line" key={item}>{item}</span>)
}

export function plural(value: number, noun: string) {
  return value + ' ' + noun + (value === 1 ? '' : 's')
}

export function Empty({ icon, title, children }: { icon: string; title: string; children?: ReactNode }) {
  return <div className="card empty"><Icon name={icon} /><h2>{title}</h2>{children}</div>
}
