export interface TripSpec {
  country: string | null
  region: string | null
  guest_nationality: string | null // ISO country code, such as EG
  start_date: string | null
  num_days: number | null
  budget_amount: number | null
  accommodation_budget_amount: number | null
  accommodation_budget_scope: 'total' | 'per_person'
  budget_currency: string | null // ISO currency code, such as JPY
  budget_scope: 'total' | 'per_person'
  party_size: number | null
  hotel_stars: number | null
  min_review_score: number | null
  interests: Array<'history' | 'food' | 'nature' | 'shopping' | 'adventure' | 'beaches'>
  from_memory: string[]
  // one entry per hotel room; null until the traveler says how to split the group
  rooms: Array<{ adults: number; children_ages: number[] }> | null
}

export interface Hotel {
  hotel_id: string
  name: string
  stars: number | null
  guest_score: string | null
  stay_total: string
  currency: string
  address: string | null
  // both set or both null, as POST /plan expects them
  latitude: number | null
  longitude: number | null
  // what POST /bookings/quote needs; null when this stay cannot be booked here
  offer_id: string | null
  // the fact behind the AI ranking, such as a nearby museum
  recommendation_reason: string | null
}

export interface ChatResponse {
  reply: string
  trip_spec: TripSpec | null
  status: 'collecting' | 'confirmed' | 'error'
  hotels: Hotel[]
}

export interface PlanRequest {
  city: string
  country: string
  num_days: number
  start_date: string | null
  interests: TripSpec['interests']
  hotel_id: string
  hotel_name: string
  latitude: number | null
  longitude: number | null
}

export interface PlanPlace {
  id: string
  name: string
  type: 'restaurant' | 'mall' | 'attraction'
  address: string
  opening_hours: string | null // as OpenStreetMap writes them, such as Mo-Su 09:00-19:00
  website: string | null
  cuisine: string | null
  famous: boolean
}

export interface TravelLeg {
  walk_distance_meters: number | null
  walk_time_minutes: number | null
  drive_distance_meters: number | null
  drive_time_minutes: number | null
}

export interface PlanSlot {
  time_of_day: 'morning' | 'lunch' | 'afternoon' | 'dinner'
  place: PlanPlace
  travel_from_previous: TravelLeg | null
}

export interface DayPlan {
  day: number
  date: string | null
  slots: PlanSlot[] // a part of the day without a place is left out
  return_to_hotel: TravelLeg | null
  total_walk_distance_meters: number | null
  total_walk_time_minutes: number | null
  total_drive_distance_meters: number | null
  total_drive_time_minutes: number | null
}

export interface Guest {
  first_name: string
  last_name: string
}

/** What a price check or booking covers. Amounts stay strings, because the backend compares them exactly. */
export interface Stay {
  hotel_id: string | null
  hotel_name: string | null
  checkin: string | null
  checkout: string | null
  rooms: Array<{ number: number; adults: number | null; children: number; name: string | null; board: string | null }>
  total: string // pay_now + pay_at_hotel
  pay_now: string
  pay_at_hotel: string
  currency: string
  refundable: boolean | null
  // cancelling after this local time costs the amount
  cancellation_rules: Array<{ room: number; after: string; timezone: string | null; amount: string; currency: string | null; type: string | null }>
}

export interface Quote extends Stay {
  quote_id: string
  terms_changed: boolean // meals or cancellation terms differ from the search
}

export interface Booking extends Stay {
  booking_id: string // the same as the quote_id it was made from
  status: 'pending' | 'confirmed' | 'cancelled' | 'failed'
  provider_booking_id: string | null
  hotel_confirmation_code: string | null
  cancellation_fee: string | null
  refund_amount: string | null
}

export interface BookingRequest {
  quote_id: string
  accepted_total: string
  holder: Guest & { email: string }
  guests: Guest[] // the lead guest of each room, in the order of the quote's rooms
}

/** The parts of the POST /plan answer that the page shows. */
export interface DailyPlan {
  status: 'ready' | 'partial'
  warnings: string[]
  anchor_hotel: { name: string }
  days: DayPlan[]
}

// The local model can take a while on a cold start, so allow a generous wait.
const chatTimeout = 180_000
const healthTimeout = 5_000
// Finding a city's famous sights alone can take over a minute when the map service is slow.
const planTimeout = 180_000
// The backend waits up to 130 seconds for the hotel provider, then may look the booking up.
const bookingTimeout = 180_000

const accountTimeout = 30_000

const unreachable = 'Could not reach the travel planner. Check that the backend is running and try again.'

function apiBase() {
  return (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')
}

export interface FieldError {
  field: string // dotted path in the request, such as holder.email
  message: string
}

type ErrorInfo = { status?: number; detail?: string; retryAfter?: number; fields?: FieldError[]; cause?: unknown }

/** `message` can be shown as it is; the rest lets a page react to one kind of failure. */
export class PlannerError extends Error {
  readonly status?: number // HTTP status; missing when no answer arrived
  readonly detail: string // the backend's own sentence, if it sent one
  readonly retryAfter?: number // seconds to wait after a 429
  readonly fields: FieldError[] // what a 422 refused

  constructor(message: string, { status, detail = '', retryAfter, fields = [], cause }: ErrorInfo = {}) {
    super(message, { cause })
    this.name = 'PlannerError'
    this.status = status
    this.detail = detail
    this.retryAfter = retryAfter
    this.fields = fields
  }
}

// FastAPI sends invalid fields as [{ loc: ['body', 'num_days'], msg: '...' }].
function readFields(detail: unknown): FieldError[] {
  if (!Array.isArray(detail)) return []
  return detail.flatMap(item => typeof item?.msg !== 'string' ? [] : [{
    field: Array.isArray(item.loc) ? item.loc.slice(1).join('.') : '',
    message: item.msg.replace(/^Value error, /, ''),
  }])
}

function waitText(seconds: number) {
  const [value, unit] = seconds < 60 ? [seconds, 'second'] : seconds < 3600 ? [Math.ceil(seconds / 60), 'minute'] : [Math.ceil(seconds / 3600), 'hour']
  return value + ' ' + unit + (value === 1 ? '' : 's')
}

async function responseError(response: Response) {
  const { status } = response
  let body: { detail?: unknown } | null = null
  try {
    body = await response.json()
  } catch {
    // Proxies answer with HTML or nothing at all.
  }
  const detail = typeof body?.detail === 'string' ? body.detail : ''

  if (status === 429) {
    const seconds = Math.ceil(Number(response.headers.get('Retry-After')))
    const retryAfter = seconds > 0 ? seconds : undefined
    const wait = retryAfter ? waitText(retryAfter) : 'a moment'
    return new PlannerError('Too many requests. Please wait ' + wait + ' and try again.', { status, detail, retryAfter })
  }
  const fields = readFields(body?.detail)
  if (fields.length) {
    const listed = fields.map(({ field, message }) => (field ? field.replaceAll('_', ' ') + ': ' : '') + message).join('; ')
    return new PlannerError('Please check these details. ' + listed + '.', { status, fields })
  }
  if (detail) {
    const retry = status >= 500 && !/try again/i.test(detail) ? ' Please try again shortly.' : ''
    return new PlannerError(detail + retry, { status, detail })
  }
  return new PlannerError('The travel planner is unavailable (HTTP ' + status + '). Please try again.', { status })
}

let onLoginRefused = () => {}
/** Calls `listener` when the backend refuses a request because nobody is logged in any more. */
export function whenLoginRefused(listener: () => void) {
  onLoginRefused = listener
  return () => { onLoginRefused = () => {} }
}

/** One JSON call. Every failure is a PlannerError, and the timeout covers reading the body too. */
async function request(path: string, timeout: number, body?: object): Promise<unknown> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  try {
    let response: Response
    try {
      response = await fetch(apiBase() + path, {
        signal: controller.signal,
        ...(body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
      })
    } catch (cause) {
      throw new PlannerError(unreachable, { cause })
    }
    if (response.status === 401 && !path.startsWith('/auth/')) onLoginRefused()
    if (!response.ok) throw await responseError(response)
    try {
      return await response.json()
    } catch (cause) {
      throw new PlannerError('The planner returned an unreadable response.', { status: response.status, cause })
    }
  } catch (failure) {
    if (controller.signal.aborted) {
      throw new PlannerError('The travel planner took too long to answer. Please try again.', { cause: failure })
    }
    throw failure
  } finally {
    clearTimeout(timer)
  }
}

// FastAPI serialises Decimal fields as strings; accept numbers too.
function readHotel(value: unknown): Hotel | null {
  if (!value || typeof value !== 'object') return null
  const hotel = value as Record<string, unknown>
  const text = (field: unknown) => typeof field === 'string' ? field : typeof field === 'number' ? String(field) : null
  const stayTotal = text(hotel.stay_total)
  const filled = (field: unknown) => typeof field === 'string' && field.trim() ? field : null
  const located = typeof hotel.latitude === 'number' && typeof hotel.longitude === 'number'
  if (typeof hotel.hotel_id !== 'string' || typeof hotel.name !== 'string' || stayTotal == null) return null
  return {
    hotel_id: hotel.hotel_id,
    name: hotel.name,
    stars: typeof hotel.stars === 'number' ? hotel.stars : null,
    guest_score: text(hotel.guest_score),
    stay_total: stayTotal,
    currency: typeof hotel.currency === 'string' ? hotel.currency : '',
    address: filled(hotel.address),
    latitude: located ? hotel.latitude as number : null,
    longitude: located ? hotel.longitude as number : null,
    offer_id: filled(hotel.offer_id),
    recommendation_reason: filled(hotel.recommendation_reason),
  }
}

function readTrip(value: unknown): TripSpec | null {
  if (!value || typeof value !== 'object') return null
  const trip = value as TripSpec
  return {
    ...trip,
    guest_nationality: trip.guest_nationality ?? null,
    rooms: Array.isArray(trip.rooms) ? trip.rooms : null,
    interests: Array.isArray(trip.interests) ? trip.interests : [],
    from_memory: Array.isArray(trip.from_memory) ? trip.from_memory : [],
    budget_scope: trip.budget_scope === 'per_person' ? 'per_person' : 'total',
    accommodation_budget_scope: trip.accommodation_budget_scope === 'per_person' ? 'per_person' : 'total',
  }
}

// A dev or hosting proxy reports a stopped backend as a bare 5xx.
async function explainOutage(failure: unknown) {
  if (failure instanceof PlannerError && failure.status && failure.status >= 500 && !failure.detail && !(await checkHealth())) {
    return new PlannerError(unreachable, { status: failure.status })
  }
  return failure
}

export interface User {
  user_id: string
  full_name: string
  email: string
}

function readUser(answer: unknown): User | null {
  const user = record(answer).user
  if (user === null) return null
  const { user_id, full_name, email } = record(user)
  if (typeof user_id !== 'string' || !user_id || typeof full_name !== 'string' || typeof email !== 'string') {
    throw new PlannerError('The planner returned an unexpected response.')
  }
  return { user_id, full_name, email }
}

/** Who is logged in, according to the backend. The login itself is a cookie that scripts can't read. */
export async function loadUser() {
  try {
    return readUser(await request('/auth/session', accountTimeout))
  } catch (failure) {
    throw await explainOutage(failure)
  }
}

async function enter(path: string, body: object) {
  let user: User | null
  try {
    user = readUser(await request(path, accountTimeout, body))
  } catch (failure) {
    throw await explainOutage(failure)
  }
  if (!user) throw new PlannerError('The planner returned an unexpected response.')
  return user
}

export const signUp = (body: { full_name: string; email: string; password: string }) => enter('/auth/signup', body)
export const logIn = (body: { email: string; password: string }) => enter('/auth/login', body)

export async function logOut() {
  try {
    await request('/auth/logout', accountTimeout, {})
  } catch (failure) {
    throw await explainOutage(failure)
  }
}

export async function sendChat(sessionId: string, message: string): Promise<ChatResponse> {
  let answer: unknown
  try {
    answer = await request('/chat', chatTimeout, { session_id: sessionId, message })
  } catch (failure) {
    if (failure instanceof PlannerError) {
      const { status, fields } = failure
      if (fields.some(({ field }) => field === 'message')) {
        throw new PlannerError('Please enter a message between 1 and 1,000 characters.', { status, fields })
      }
    }
    throw await explainOutage(failure)
  }

  const data = answer as Record<string, unknown> | null
  const status = data?.status
  if (typeof data?.reply !== 'string' || (status !== 'collecting' && status !== 'confirmed' && status !== 'error')) {
    throw new PlannerError('The planner returned an unexpected response.')
  }
  const hotels = Array.isArray(data.hotels) ? data.hotels.map(readHotel).filter(hotel => hotel != null) : []
  return { reply: data.reply, status, trip_spec: readTrip(data.trip_spec), hotels }
}

type Json = Record<string, unknown>

function record(value: unknown): Json {
  return value && typeof value === 'object' ? value as Json : {}
}

function numberOrNull(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function textOrNull(value: unknown) {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

// Anyone can edit the map data, so a link could hold something like javascript:.
function webLink(value: unknown) {
  try {
    const url = new URL(String(value))
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}

function readLeg(value: unknown): TravelLeg | null {
  if (!value) return null
  const leg = record(value)
  return {
    walk_distance_meters: numberOrNull(leg.walk_distance_meters),
    walk_time_minutes: numberOrNull(leg.walk_time_minutes),
    drive_distance_meters: numberOrNull(leg.drive_distance_meters),
    drive_time_minutes: numberOrNull(leg.drive_time_minutes),
  }
}

function readSlot(value: unknown): PlanSlot[] {
  const slot = record(value)
  const place = record(slot.place)
  const name = textOrNull(place.name)
  const time = (['morning', 'lunch', 'afternoon', 'dinner'] as const).find(item => item === slot.time_of_day)
  if (!name || !time) return []
  return [{
    time_of_day: time,
    place: {
      id: String(place.id ?? name),
      name,
      type: (['restaurant', 'mall'] as const).find(item => item === place.type) ?? 'attraction',
      address: textOrNull(place.address) ?? '',
      opening_hours: textOrNull(place.opening_hours),
      website: webLink(place.website),
      cuisine: textOrNull(place.cuisine),
      famous: place.famous === true,
    },
    travel_from_previous: readLeg(slot.travel_from_previous),
  }]
}

export async function createPlan(body: PlanRequest): Promise<DailyPlan> {
  const data = record(await request('/plan', planTimeout, body))
  const hotelName = textOrNull(record(data.anchor_hotel).name)
  if (!hotelName || !Array.isArray(data.days) || !data.days.length) {
    throw new PlannerError('The planner returned an unexpected itinerary. Please try again.')
  }
  return {
    status: data.status === 'partial' ? 'partial' : 'ready',
    warnings: Array.isArray(data.warnings) ? data.warnings.filter(warning => typeof warning === 'string') : [],
    anchor_hotel: { name: hotelName },
    days: data.days.map((value, index) => {
      const day = record(value)
      return {
        day: numberOrNull(day.day) ?? index + 1,
        date: textOrNull(day.date),
        slots: Array.isArray(day.slots) ? day.slots.flatMap(readSlot) : [],
        return_to_hotel: readLeg(day.return_to_hotel),
        total_walk_distance_meters: numberOrNull(day.total_walk_distance_meters),
        total_walk_time_minutes: numberOrNull(day.total_walk_time_minutes),
        total_drive_distance_meters: numberOrNull(day.total_drive_distance_meters),
        total_drive_time_minutes: numberOrNull(day.total_drive_time_minutes),
      }
    }),
  }
}

function amountOrNull(value: unknown) {
  const text = typeof value === 'number' ? String(value) : textOrNull(value)
  return text && Number.isFinite(Number(text)) ? text : null
}

function readStay(data: Json): Stay {
  const [total, payNow, payAtHotel] = [data.total, data.pay_now, data.pay_at_hotel].map(amountOrNull)
  const currency = textOrNull(data.currency)
  // The backend only books in test mode; anything else must never look like a booking here.
  if (data.test_mode !== true || !total || !payNow || !payAtHotel || !currency || !Array.isArray(data.rooms) || !data.rooms.length) {
    throw new PlannerError('The booking service returned an unexpected response.')
  }
  return {
    hotel_id: textOrNull(data.hotel_id),
    hotel_name: textOrNull(data.hotel_name),
    checkin: textOrNull(data.checkin),
    checkout: textOrNull(data.checkout),
    rooms: data.rooms.map((value, index) => {
      const room = record(value)
      return {
        number: numberOrNull(room.number) ?? index + 1, adults: numberOrNull(room.adults), children: numberOrNull(room.children) ?? 0,
        name: textOrNull(room.name), board: textOrNull(room.board),
      }
    }),
    total, pay_now: payNow, pay_at_hotel: payAtHotel, currency,
    refundable: typeof data.refundable === 'boolean' ? data.refundable : null,
    cancellation_rules: (Array.isArray(data.cancellation_rules) ? data.cancellation_rules : []).flatMap(value => {
      const rule = record(value)
      const after = textOrNull(rule.after)
      const amount = amountOrNull(rule.amount)
      return after && amount ? [{
        room: numberOrNull(rule.room) ?? 1, after, timezone: textOrNull(rule.timezone), amount,
        currency: textOrNull(rule.currency), type: textOrNull(rule.type),
      }] : []
    }),
  }
}

function readBooking(value: unknown): Booking {
  const data = record(value)
  const id = textOrNull(data.booking_id)
  const status = (['pending', 'confirmed', 'cancelled', 'failed'] as const).find(item => item === data.status)
  if (!id || !status) throw new PlannerError('The booking service returned an unexpected response.')
  return {
    ...readStay(data), booking_id: id, status,
    provider_booking_id: textOrNull(data.provider_booking_id),
    hotel_confirmation_code: textOrNull(data.hotel_confirmation_code),
    cancellation_fee: amountOrNull(data.cancellation_fee),
    refund_amount: amountOrNull(data.refund_amount),
  }
}

async function bookingRequest(path: string, body?: object) {
  try {
    return await request('/bookings' + path, bookingTimeout, body)
  } catch (failure) {
    throw await explainOutage(failure)
  }
}

/** Asks for the current price and terms. This reserves nothing. */
export async function quoteStay(offerId: string): Promise<Quote> {
  const data = record(await bookingRequest('/quote', { offer_id: offerId }))
  const id = textOrNull(data.quote_id)
  if (!id) throw new PlannerError('The booking service returned an unexpected response.')
  return { ...readStay(data), quote_id: id, terms_changed: data.terms_changed === true }
}

/** Makes a test booking. Sending the same quote again never books twice. */
export async function bookStay(body: BookingRequest) {
  return readBooking(await bookingRequest('', body))
}

export async function listBookings(): Promise<Booking[]> {
  const data = await bookingRequest('')
  if (!Array.isArray(data)) throw new PlannerError('The booking service returned an unexpected response.')
  return data.map(readBooking)
}

export async function getBooking(id: string) {
  return readBooking(await bookingRequest('/' + encodeURIComponent(id)))
}

export async function cancelBooking(id: string) {
  return readBooking(await bookingRequest('/' + encodeURIComponent(id) + '/cancel', {}))
}

export async function checkHealth(): Promise<boolean> {
  try {
    const body = await request('/health', healthTimeout) as { status?: unknown } | null
    return body?.status === 'ok'
  } catch {
    return false
  }
}
