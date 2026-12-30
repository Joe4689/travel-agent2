import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { bookStay, cancelBooking, checkHealth, getBooking, listBookings, PlannerError, quoteStay, sendChat } from './api'

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => vi.stubGlobal('fetch', fetchMock))
afterEach(() => {
  fetchMock.mockReset()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function answer(body: unknown, status = 200, headers?: HeadersInit) {
  return new Response(JSON.stringify(body), { status, headers })
}

// Field names and value formats as FastAPI sends them from schemas/chat.py and schemas/trip.py.
const hotel = {
  hotel_id: 'h1', name: 'Alpha', stars: 4.5, guest_score: '8.7', stay_total: '600.00', currency: 'GBP',
  address: 'Via Test 1', latitude: 41.9, longitude: 12.5, offer_id: 'offer-1',
  recommendation_reason: 'Colosseum (museum) — 0.4 km',
}
const trip = {
  country: 'Italy', region: 'Rome', guest_nationality: 'EG', start_date: '2027-06-10', num_days: 4,
  budget_amount: 2000, accommodation_budget_amount: 450, accommodation_budget_scope: 'per_person',
  budget_currency: 'JPY', budget_scope: 'total', party_size: 3, hotel_stars: null, min_review_score: null,
  interests: ['history'], from_memory: [], rooms: [{ adults: 2, children_ages: [5] }],
}

function chatAnswer(changes: object = {}) {
  return answer({ reply: 'Hello', status: 'confirmed', trip_spec: trip, hotels: [hotel], ...changes })
}

async function failure(call: Promise<unknown> = sendChat('session-1', 'hi')) {
  const error = await call.then(() => null, reason => reason)
  expect(error).toBeInstanceOf(PlannerError)
  return error as PlannerError
}

describe('chat contract', () => {
  it('posts the session and message', async () => {
    fetchMock.mockResolvedValue(chatAnswer())
    await sendChat('session-1', 'hi')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/chat')
    expect(init).toMatchObject({ method: 'POST', headers: { 'Content-Type': 'application/json' } })
    expect(JSON.parse(String(init?.body))).toEqual({ session_id: 'session-1', message: 'hi' })
    // omitting cookies would lose the chat and its bookings
    expect(init?.credentials).toBeUndefined()
  })

  it('keeps every hotel and trip field', async () => {
    fetchMock.mockResolvedValue(chatAnswer())
    const result = await sendChat('session-1', 'yes')
    expect(result.hotels).toEqual([hotel])
    expect(result.trip_spec).toEqual(trip)
  })

  it('reads missing optional fields as null, and as safe defaults', async () => {
    const { hotel_id, name, stay_total } = hotel
    fetchMock.mockResolvedValue(chatAnswer({ hotels: [{ hotel_id, name, stay_total }], trip_spec: { country: 'Italy' } }))
    const result = await sendChat('session-1', 'yes')
    expect(result.hotels[0]).toEqual({
      hotel_id, name, stay_total, stars: null, guest_score: null, currency: '', address: null,
      latitude: null, longitude: null, offer_id: null, recommendation_reason: null,
    })
    expect(result.trip_spec).toMatchObject({
      guest_nationality: null, rooms: null, budget_scope: 'total', accommodation_budget_scope: 'total',
      interests: [], from_memory: [],
    })
  })

  it.each([[41.9, null], [null, 12.5], ['41.9', '12.5']])('drops unusable coordinates %s, %s as a pair', async (latitude, longitude) => {
    fetchMock.mockResolvedValue(chatAnswer({ hotels: [{ ...hotel, latitude, longitude }] }))
    const [result] = (await sendChat('session-1', 'yes')).hotels
    expect([result.latitude, result.longitude]).toEqual([null, null])
  })

  it('keeps coordinates of zero and treats a blank offer as not bookable', async () => {
    fetchMock.mockResolvedValue(chatAnswer({ hotels: [{ ...hotel, latitude: 0, longitude: 0, offer_id: ' ' }] }))
    expect((await sendChat('session-1', 'yes')).hotels[0]).toMatchObject({ latitude: 0, longitude: 0, offer_id: null })
  })

  it('leaves out hotels it cannot show', async () => {
    fetchMock.mockResolvedValue(chatAnswer({ hotels: [null, { ...hotel, stay_total: null }, hotel] }))
    expect((await sendChat('session-1', 'yes')).hotels).toHaveLength(1)
  })

  it.each([null, [], { reply: 'Hello', status: 'unknown' }, { status: 'confirmed' }])('refuses an unexpected answer: %j', async body => {
    fetchMock.mockResolvedValue(answer(body))
    expect((await failure()).message).toBe('The planner returned an unexpected response.')
  })
})

describe('422', () => {
  it('explains a bad message in plain words', async () => {
    fetchMock.mockResolvedValue(answer({ detail: [{ loc: ['body', 'message'], msg: 'String should have at least 1 character' }] }, 422))
    const error = await failure()
    expect(error.message).toBe('Please enter a message between 1 and 1,000 characters.')
    expect(error.status).toBe(422)
  })

  it('lists other refused fields', async () => {
    fetchMock.mockResolvedValue(answer({ detail: [
      { loc: ['body', 'session_id'], msg: 'String should have at least 8 characters' },
      { loc: ['body', 'holder', 'email'], msg: 'Value error, must be an email address' },
      { loc: ['body'], msg: 'Value error, provide a location' },
      'nonsense',
    ] }, 422))
    const error = await failure()
    expect(error.fields).toEqual([
      { field: 'session_id', message: 'String should have at least 8 characters' },
      { field: 'holder.email', message: 'must be an email address' },
      { field: '', message: 'provide a location' },
    ])
    expect(error.message).toBe('Please check these details. session id: String should have at least 8 characters; ' +
      'holder.email: must be an email address; provide a location.')
  })

  it('shows a sentence from the backend unchanged', async () => {
    const detail = 'Send one lead guest for each of the 2 rooms.'
    fetchMock.mockResolvedValue(answer({ detail }, 422))
    expect(await failure()).toMatchObject({ message: detail, detail, fields: [] })
  })
})

describe('429', () => {
  const detail = 'Too many requests. Please wait and try again.'

  it.each([
    ['1', 1, '1 second'], ['42', 42, '42 seconds'], ['61', 61, '2 minutes'], ['7000', 7000, '2 hours'],
  ])('says how long to wait for Retry-After: %s', async (header, retryAfter, text) => {
    fetchMock.mockResolvedValue(answer({ detail }, 429, { 'Retry-After': header }))
    expect(await failure()).toMatchObject({
      status: 429, retryAfter, message: `Too many requests. Please wait ${text} and try again.`,
    })
  })

  it.each([undefined, 'soon', '0'])('copes with Retry-After: %s', async header => {
    fetchMock.mockResolvedValue(answer({ detail }, 429, header ? { 'Retry-After': header } : undefined))
    const error = await failure()
    expect(error.retryAfter).toBeUndefined()
    expect(error.message).toBe('Too many requests. Please wait a moment and try again.')
  })
})

describe('other failures', () => {
  it('adds a retry hint to server errors only once', async () => {
    fetchMock.mockResolvedValueOnce(answer({ detail: 'The LLM service is unavailable.' }, 503))
    expect((await failure()).message).toBe('The LLM service is unavailable. Please try again shortly.')
    fetchMock.mockResolvedValueOnce(answer({ detail: 'It is busy. Please try again in a moment.' }, 502))
    expect((await failure()).message).toBe('It is busy. Please try again in a moment.')
  })

  it('does not suggest retrying a refused request', async () => {
    fetchMock.mockResolvedValue(answer({ detail: 'A valid X-API-Key header is required.' }, 401))
    expect(await failure()).toMatchObject({ status: 401, message: 'A valid X-API-Key header is required.' })
  })

  it('checks whether the backend is running after a bare 5xx', async () => {
    fetchMock.mockResolvedValueOnce(new Response('', { status: 500 })).mockResolvedValueOnce(new Response('', { status: 500 }))
    expect((await failure()).message).toMatch(/^Could not reach the travel planner/)
    fetchMock.mockResolvedValueOnce(new Response('<html>', { status: 502 })).mockResolvedValueOnce(answer({ status: 'ok' }))
    expect((await failure()).message).toBe('The travel planner is unavailable (HTTP 502). Please try again.')
  })

  it('reports a lost connection and keeps the cause', async () => {
    const cause = new TypeError('Failed to fetch')
    fetchMock.mockRejectedValue(cause)
    const error = await failure()
    expect(error.message).toMatch(/^Could not reach the travel planner/)
    expect(error).toMatchObject({ status: undefined, cause })
  })

  it('reports an answer that is not JSON', async () => {
    fetchMock.mockResolvedValue(new Response('<html>'))
    expect((await failure()).message).toBe('The planner returned an unreadable response.')
  })
})

describe('timeouts', () => {
  const tooLong = 'The travel planner took too long to answer. Please try again.'
  const untilAborted = (signal?: AbortSignal | null) => new Promise<never>((_, reject) => {
    signal?.addEventListener('abort', () => reject(signal.reason))
  })

  beforeEach(() => vi.useFakeTimers())

  it('gives up on a silent backend after three minutes, not before', async () => {
    fetchMock.mockImplementation((_, init) => untilAborted(init?.signal))
    const done = vi.fn()
    const result = failure().finally(done)
    await vi.advanceTimersByTimeAsync(179_999)
    expect(done).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect((await result).message).toBe(tooLong)
  })

  it.each([200, 500])('also gives up when the body of an HTTP %i answer never arrives', async status => {
    fetchMock.mockImplementation(async (_, init) => {
      const response = new Response(null, { status })
      response.json = () => untilAborted(init?.signal)
      return response
    })
    const result = failure()
    await vi.advanceTimersByTimeAsync(180_000)
    expect((await result).message).toBe(tooLong)
  })

  it('leaves no timer behind after an answer', async () => {
    fetchMock.mockResolvedValue(chatAnswer())
    await sendChat('session-1', 'hi')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('calls the backend offline when health takes over five seconds', async () => {
    fetchMock.mockImplementation((_, init) => untilAborted(init?.signal))
    const result = checkHealth()
    await vi.advanceTimersByTimeAsync(5_000)
    expect(await result).toBe(false)
  })
})

describe('health', () => {
  it.each([
    [{ status: 'ok' }, 200, true], [{ status: 'starting' }, 200, false], [null, 200, false], [{ status: 'ok' }, 503, false],
  ])('reads %j with HTTP %i as %s', async (body, status, expected) => {
    fetchMock.mockResolvedValue(answer(body, status))
    expect(await checkHealth()).toBe(expected)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/health')
  })
})

describe('booking contract', () => {
  // as schemas/booking.py sends it
  const stay = {
    hotel_id: 'h1', hotel_name: null, checkin: '2027-06-10', checkout: '2027-06-13', rooms: [{ number: 1, adults: 2, children: 0, name: null, board: null }],
    total: '620.00', pay_now: '600.00', pay_at_hotel: '20.00', currency: 'GBP', refundable: null, cancellation_rules: [], test_mode: true,
  }
  const booking = { ...stay, booking_id: 'q/1', status: 'confirmed', provider_booking_id: null, hotel_confirmation_code: null, cancellation_fee: null, refund_amount: null }

  it('uses the right method, path and body for each call', async () => {
    fetchMock.mockImplementation(async (url, init) => answer(url === '/api/bookings' && !init?.method ? [booking] : { ...booking, quote_id: 'q1' }))
    const holder = { first_name: 'Test', last_name: 'Traveler' }
    const body = { quote_id: 'q1', accepted_total: '620.00', holder: { ...holder, email: 'test@example.com' }, guests: [holder] }
    await quoteStay('offer-1')
    await bookStay(body)
    await listBookings()
    await getBooking('q/1')
    await cancelBooking('q/1')
    expect(fetchMock.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url, init?.body ? JSON.parse(String(init.body)) : null])).toEqual([
      ['POST', '/api/bookings/quote', { offer_id: 'offer-1' }], ['POST', '/api/bookings', body], ['GET', '/api/bookings', null],
      ['GET', '/api/bookings/q%2F1', null], ['POST', '/api/bookings/q%2F1/cancel', {}],
    ])
  })

  it('keeps the price exactly as sent, because it has to be accepted unchanged', async () => {
    fetchMock.mockResolvedValue(answer({ ...stay, quote_id: 'q1', terms_changed: true }))
    expect(await quoteStay('offer-1')).toMatchObject({ total: '620.00', pay_at_hotel: '20.00', terms_changed: true })
  })

  it.each([
    ['not in test mode', { test_mode: false }], ['without a total', { total: null }], ['without rooms', { rooms: [] }],
    ['with an unknown status', { status: 'maybe' }], ['without an id', { booking_id: '' }],
  ])('refuses a booking %s', async (_, changes) => {
    fetchMock.mockResolvedValue(answer({ ...booking, ...changes }))
    expect((await failure(getBooking('q1'))).message).toBe('The booking service returned an unexpected response.')
  })

  it('says so when the backend is not running', async () => {
    fetchMock.mockImplementation(async () => new Response('', { status: 502 }))
    expect((await failure(listBookings())).message).toMatch(/^Could not reach the travel planner/)
  })
})
