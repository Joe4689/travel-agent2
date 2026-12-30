import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import { hotel, rome, user } from './testData'

const second = { ...hotel, hotel_id: 'h2', name: 'Beta', offer_id: 'offer-2' }
const session = {
  id: 'session-1', userId: 'u1', turns: [{ message: 'yes', reply: 'Trip confirmed.' }], trip: rome, status: 'confirmed',
  hotels: [hotel, second], selectedHotelId: 'h1',
}
// The format that FastAPI sends from schemas/booking.py.
const stay = {
  hotel_id: 'h1', hotel_name: 'Alpha', checkin: '2027-06-10', checkout: '2027-06-13',
  rooms: [
    { number: 1, adults: 2, children: 1, name: 'Double Room', board: 'Breakfast' },
    { number: 2, adults: 1, children: 0, name: 'Single Room', board: null },
  ],
  total: '600.00', pay_now: '580.00', pay_at_hotel: '20.00', currency: 'GBP', refundable: true, test_mode: true,
  cancellation_rules: [{ room: 1, after: '2027-06-08 00:00:00', timezone: 'GMT', amount: '90', currency: 'GBP', type: 'amount' }],
}
const quote = { ...stay, quote_id: 'q1', terms_changed: false }
const booking = {
  ...stay, booking_id: 'q1', status: 'confirmed', provider_booking_id: 'b1', hotel_confirmation_code: 'HC1', cancellation_fee: null, refund_amount: null,
}

type Reply = () => Response | Promise<Response>
/** Answers by method and path; a request without an answer fails the test. */
let api: Record<string, Reply>
let sent: Array<[string, unknown]>
const calls = (route: string) => sent.filter(([key]) => key === route)

beforeEach(() => {
  sessionStorage.clear()
  sent = []
  api = { 'GET /auth/session': () => Response.json({ user }), 'GET /health': () => Response.json({ status: 'ok' }), 'POST /bookings/quote': () => Response.json(quote), 'POST /bookings': () => Response.json(booking) }
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('confirm', vi.fn(() => true))
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const key = (init?.method ?? 'GET') + ' ' + url.replace('/api', '')
    sent.push([key, init?.body ? JSON.parse(String(init.body)) : undefined])
    if (!api[key]) throw new Error('unexpected request: ' + key)
    return api[key]()
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

/** The app of a logged-in traveler, once the backend has said who that is. */
async function show() {
  const view = render(<App />)
  await waitFor(() => { if (screen.queryByText('Checking your login…')) throw new Error('still checking') })
  return view
}
async function open(changes: object = {}, page = 'booking') {
  sessionStorage.setItem('travel-planner-session', JSON.stringify({ ...session, ...changes }))
  window.location.hash = page
  return await show()
}
async function go(page: string) {
  await act(async () => { window.location.hash = page; window.dispatchEvent(new HashChangeEvent('hashchange')) })
}
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>('button', { name })
const press = (name: string | RegExp) => fireEvent.click(button(name))
const field = (scope: ReturnType<typeof group>, label: string) => scope.getByLabelText<HTMLInputElement>(label)
const page = () => document.querySelector('main')!.textContent!
const alertText = async () => (await screen.findByRole('alert')).textContent
const group = (name: string) => within(screen.getByRole('group', { name }))
const fill = (scope: ReturnType<typeof group>, label: string, value: string) => fireEvent.change(scope.getByLabelText(label), { target: { value } })
const problem = (detail: string, status: number) => () => Response.json({ detail }, { status })

async function checkPrice() {
  press('Check price and terms')
  await screen.findByRole('heading', { name: 'Guest information' })
}
function fillGuests() {
  const holder = group('Person making the booking')
  fill(holder, 'First name', ' Test ')
  fill(holder, 'Last name', 'Traveler')
  fill(holder, 'Email', 'test@example.com')
  const guest = group('Lead guest of room 2')
  fill(guest, 'First name', 'Sample')
  fill(guest, 'Last name', 'Guest')
  fireEvent.click(screen.getByRole('checkbox', { name: /I accept the total of GBP 600/ }))
}
async function book() {
  await checkPrice()
  fillGuests()
  press('Place test booking')
}

describe('the price check', () => {
  it('only asks when told to, and shows the price and terms', async () => {
    await open()
    expect(calls('POST /bookings/quote')).toHaveLength(0)
    await checkPrice()
    expect(calls('POST /bookings/quote')).toEqual([['POST /bookings/quote', { offer_id: 'offer-1' }]])
    const terms = within(screen.getByRole('region', { name: 'Price and terms' }))
    for (const text of ['Thu, 10 Jun 2027', 'Sun, 13 Jun 2027', 'Double Room · Breakfast · 2 adults, 1 child', 'Single Room · 1 adult', 'GBP 580', 'GBP 20', 'GBP 600']) {
      expect(terms.getByText(text)).toBeTruthy()
    }
    expect(terms.getByText('Room 1: after Tue, 8 Jun 2027 00:00 (GMT), cancelling costs GBP 90.')).toBeTruthy()
    expect(page()).toContain('Test mode.')
    expect(page()).not.toContain('The price went')
  })

  it('shows a new price here and on the other pages', async () => {
    api['POST /bookings/quote'] = () => Response.json({ ...quote, total: '650.50', pay_now: '630.50', terms_changed: true, refundable: null })
    await open()
    await checkPrice()
    expect(page()).toContain('The price went up from GBP 600 to GBP 650.50.')
    expect(page()).toContain('The meals or cancellation terms have changed')
    expect(page()).toContain('didn’t say whether this stay is refundable')
    for (const name of ['overview', 'budget', 'hotels']) {
      await go(name)
      expect(page()).toContain('GBP 650.50')
    }
  })

  it('survives a refresh, without the guest details', async () => {
    const first = await open()
    await checkPrice()
    fillGuests()
    expect(JSON.stringify(sessionStorage)).not.toMatch(/test@example|Traveler|Sample/)
    first.unmount()
    await show()
    expect(screen.getByRole('heading', { name: 'Guest information' })).toBeTruthy()
    expect(calls('POST /bookings/quote')).toHaveLength(1)
  })

  it('offers a new search when the offer is gone', async () => {
    api['POST /bookings/quote'] = problem('This offer is no longer available. Please search for hotels again.', 410)
    api['POST /chat'] = () => Response.json({ reply: 'Trip confirmed. I found 1 matching hotel offer(s).', status: 'confirmed', trip_spec: rome, hotels: [{ ...hotel, offer_id: 'offer-9' }] })
    await open()
    press('Check price and terms')
    expect(await alertText()).toContain('no longer available')
    press('Search again')
    await screen.findByText('Check the price of Alpha')
    expect(calls('POST /chat')).toEqual([['POST /chat', { session_id: 'session-1', message: 'yes' }]])
    api['POST /bookings/quote'] = () => Response.json(quote)
    await checkPrice()
    expect(calls('POST /bookings/quote').at(-1)).toEqual(['POST /bookings/quote', { offer_id: 'offer-9' }])
  })

  it.each([
    ['the provider is down', problem('The hotel provider is unavailable. Please try again in a moment.', 502), 'The hotel provider is unavailable.'],
    ['booking is not set up', problem('Booking only works with a LiteAPI sandbox key.', 503), 'Booking only works with a LiteAPI sandbox key.'],
    ['the limit is reached', () => Response.json({ detail: 'x' }, { status: 429, headers: { 'Retry-After': '20' } }), 'Please wait 20 seconds'],
    ['there is no connection', () => { throw new TypeError('Failed to fetch') }, 'Could not reach the travel planner.'],
    ['the answer is not a test', () => Response.json({ ...quote, test_mode: false }), 'unexpected response'],
    ['the answer has no price', () => Response.json({ ...quote, total: null }), 'unexpected response'],
  ])('explains it when %s, and can try again', async (_, answer, text) => {
    api['POST /bookings/quote'] = answer
    await open()
    press('Check price and terms')
    expect(await alertText()).toContain(text)
    api['POST /bookings/quote'] = () => Response.json(quote)
    press('Try again')
    expect(await screen.findByRole('heading', { name: 'Guest information' })).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })
})

describe('guest information', () => {
  it('names every missing detail and sends nothing', async () => {
    await open()
    await checkPrice()
    press('Place test booking')
    const holder = group('Person making the booking')
    expect(holder.getByText('Enter the first name.')).toBeTruthy()
    expect(holder.getByText('Enter an email address, such as name@example.com.')).toBeTruthy()
    expect(group('Lead guest of room 2').getByText('Enter the last name.')).toBeTruthy()
    expect(screen.getByText('Accept the price and terms to continue.')).toBeTruthy()
    expect(document.activeElement).toBe(field(holder, 'First name'))
    fill(holder, 'Email', 'nobody@example')
    press('Place test booking')
    expect(field(holder, 'Email').getAttribute('aria-invalid')).toBe('true')
    expect(calls('POST /bookings')).toHaveLength(0)
  })

  it('leaves the cursor in the field that is being corrected', async () => {
    await open()
    await checkPrice()
    press('Place test booking')
    const holder = group('Person making the booking')
    fill(holder, 'First name', 'T')
    expect(document.activeElement).toBe(field(holder, 'First name'))
    expect(holder.queryByText('Enter the first name.')).toBeNull()
    press('Clear details')
    expect(document.querySelectorAll('.field-error')).toHaveLength(0)
  })

  it('sends the accepted price and one lead guest for each room', async () => {
    await open()
    await book()
    expect(await screen.findByText('Test booking confirmed')).toBeTruthy()
    const holder = { first_name: 'Test', last_name: 'Traveler' }
    expect(calls('POST /bookings')).toEqual([['POST /bookings', {
      quote_id: 'q1', accepted_total: '600.00', holder: { ...holder, email: 'test@example.com' }, guests: [holder, { first_name: 'Sample', last_name: 'Guest' }],
    }]])
  })

  it('can name another lead guest for room 1', async () => {
    await open()
    await checkPrice()
    fillGuests()
    fireEvent.click(screen.getByRole('checkbox', { name: /lead guest of room 1/ }))
    press('Place test booking')
    expect(calls('POST /bookings')).toHaveLength(0)
    fill(group('Lead guest of room 1'), 'First name', 'Another')
    fill(group('Lead guest of room 1'), 'Last name', 'Person')
    press('Place test booking')
    await screen.findByText('Test booking confirmed')
    expect(calls('POST /bookings')[0][1]).toMatchObject({ guests: [{ first_name: 'Another', last_name: 'Person' }, { first_name: 'Sample' }] })
  })

  it('shows what the backend refused beside the field, and keeps the rest', async () => {
    api['POST /bookings'] = () => Response.json({ detail: [{ loc: ['body', 'holder', 'email'], msg: 'Value error, must be an email address' }] }, { status: 422 })
    await open()
    await book()
    expect(await alertText()).toContain('Nothing was booked.')
    const email = field(group('Person making the booking'), 'Email')
    expect(email.value).toBe('test@example.com')
    expect(email.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByText('must be an email address')).toBeTruthy()
  })
})

describe('the booking', () => {
  it('is sent once, also after visiting another page', async () => {
    let finish = (_: Response) => {}
    api['POST /bookings'] = () => new Promise(resolve => { finish = resolve })
    await open()
    await book()
    expect(button('Booking…').disabled).toBe(true)
    expect(button('New trip').disabled).toBe(true)
    await go('overview')
    await go('booking')
    expect(button('Booking…').disabled).toBe(true)
    await act(async () => finish(Response.json(booking)))
    expect(await screen.findByText('Test booking confirmed')).toBeTruthy()
    expect(page()).toContain('HC1')
    expect(calls('POST /bookings')).toHaveLength(1)
    await go('overview')
    expect(screen.getByRole('link', { name: 'View booking' })).toBeTruthy()
    expect(page()).toContain('Test booking confirmed')
  })

  it.each([
    ['a lost connection', () => { throw new TypeError('Failed to fetch') }],
    ['an unreadable answer', () => new Response('<html>')],
    ['an unexplained error', () => new Response('', { status: 500 })],
  ])('is never called failed or repeated after %s', async (_, answer) => {
    api['POST /bookings'] = answer
    api['GET /bookings/q1'] = () => Response.json(booking)
    await open()
    await book()
    expect(await alertText()).toContain('We couldn’t confirm whether your booking went through.')
    expect(screen.queryByRole('button', { name: 'Place test booking' })).toBeNull()
    press('Check booking status')
    expect(await screen.findByText('Test booking confirmed')).toBeTruthy()
    expect(calls('POST /bookings')).toHaveLength(1)
  })

  it('can be tried again once the backend knows nothing about it', async () => {
    api['POST /bookings'] = () => { throw new TypeError('Failed to fetch') }
    api['GET /bookings/q1'] = problem('This booking was not found.', 404)
    await open()
    await book()
    await screen.findByRole('alert')
    press('Check booking status')
    await screen.findByText('The booking service has no record of this booking. You can try again.')
    expect(button('Place test booking').disabled).toBe(false)
    expect(field(group('Person making the booking'), 'Email').value).toBe('test@example.com')
  })

  it('is looked up after a refresh in the middle of it', async () => {
    api['POST /bookings'] = () => new Promise(() => {})
    api['GET /bookings/q1'] = () => Response.json(booking)
    const first = await open()
    await book()
    first.unmount()
    await show()
    expect(await screen.findByText('Test booking confirmed')).toBeTruthy()
    expect(calls('POST /bookings')).toHaveLength(1)
  })

  it.each([
    ['the price changed', problem('The price is 620 GBP.', 409), 'The price has changed, so nothing was booked.', 'Try again'],
    ['the price check expired', problem('This booking was not found.', 404), 'This price check has expired', 'Try again'],
    ['the offer is gone', problem('This offer is no longer available.', 410), 'Nothing was booked. This offer is no longer available.', 'Search again'],
    ['the provider refused', problem('The hotel provider refused this booking.', 422), 'Nothing was booked. The hotel provider refused', 'Place test booking'],
    ['the provider is down', problem('The hotel provider is unavailable.', 502), 'Nothing was booked. The hotel provider is unavailable.', 'Place test booking'],
  ])('did not happen when %s', async (_, answer, text, next) => {
    api['POST /bookings'] = answer
    await open()
    await book()
    expect(await alertText()).toContain(text)
    expect(button(next)).toBeTruthy()
    expect(page()).not.toContain('Test booking confirmed')
  })

  it('stays pending until the provider answers', async () => {
    api['POST /bookings'] = () => Response.json({ ...booking, status: 'pending', provider_booking_id: null, hotel_confirmation_code: null }, { status: 202 })
    await open()
    await book()
    expect(await screen.findByText('Waiting for the hotel provider')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Cancel booking' })).toBeNull()
    api['GET /bookings/q1'] = () => Response.json({ ...booking, status: 'failed' })
    press('Check status')
    expect(await screen.findByText('Booking not completed')).toBeTruthy()
    press('Start a new booking')
    expect(button('Check price and terms')).toBeTruthy()
  })

  it('keeps the name of the hotel when the provider leaves it out', async () => {
    api['POST /bookings/quote'] = () => Response.json({ ...quote, hotel_name: null })
    api['POST /bookings'] = () => Response.json({ ...booking, hotel_name: null })
    await open()
    await book()
    expect(await screen.findByRole('article', { name: 'Test booking confirmed: Alpha' })).toBeTruthy()
  })

  it('can be cancelled, but only after asking', async () => {
    await open({ bookings: [{ offerId: 'offer-1', stay: '', seenTotal: '600.00', quote, sent: true, booking }] })
    vi.mocked(window.confirm).mockReturnValueOnce(false)
    press('Cancel booking')
    expect(calls('POST /bookings/q1/cancel')).toHaveLength(0)
    api['POST /bookings/q1/cancel'] = problem('The hotel refused the cancellation. The booking is still confirmed.', 409)
    press('Cancel booking')
    expect(await alertText()).toContain('still confirmed')
    api['POST /bookings/q1/cancel'] = () => Response.json({ ...booking, status: 'cancelled', cancellation_fee: '90', refund_amount: '510' })
    press('Cancel booking')
    expect(await screen.findByText('Cancellation fee: GBP 90. Refund: GBP 510.')).toBeTruthy()
    await go('overview')
    expect(screen.getByRole('link', { name: 'Book this stay' })).toBeTruthy()
  })

  it('is not mixed up with another hotel or a new trip', async () => {
    await open()
    await book()
    await screen.findByText('Test booking confirmed')
    await go('hotels')
    press('Select stay')
    await go('booking')
    expect(screen.getByText('Check the price of Beta')).toBeTruthy()
    expect(page()).toContain('You already sent a test booking for Alpha.')
    press('New trip')
    expect(vi.mocked(window.confirm).mock.lastCall![0]).toContain('Your test booking stays under My bookings.')
    await go('booking')
    expect(page()).not.toMatch(/Alpha|Beta/)
    expect(screen.getByText('Confirm your trip first')).toBeTruthy()
  })

  // The second booking is for the other hotel, with its own quote.
  async function chooseBeta() {
    api['POST /bookings/quote'] = () => Response.json({ ...quote, quote_id: 'q2', hotel_name: 'Beta' })
    api['POST /bookings'] = () => Response.json({ ...booking, booking_id: 'q2', hotel_name: 'Beta' })
    await go('hotels')
    press('Select stay')
    await go('booking')
  }

  it('is not forgotten when another hotel is checked and booked', async () => {
    await open()
    await book()
    await screen.findByText('Test booking confirmed')
    await chooseBeta()
    await checkPrice()
    expect(page()).toContain('You already sent a test booking for Alpha.')
    await go('hotels')
    press('Select stay')
    await go('booking')
    expect(page()).toContain('Test booking confirmed')
    expect(page()).toContain('Alpha')
    expect(screen.queryByRole('button', { name: 'Check price and terms' })).toBeNull()
  })

  it('takes a late cancellation without touching a newer booking or a new trip', async () => {
    let cancelled!: (response: Response) => void
    api['POST /bookings/q1/cancel'] = () => new Promise(resolve => { cancelled = resolve })
    await open()
    await book()
    await screen.findByText('Test booking confirmed')
    press('Cancel booking')
    await chooseBeta()
    await book()
    await screen.findByText('Test booking confirmed')
    await act(async () => cancelled(Response.json({ ...booking, status: 'cancelled' })))
    expect(page()).toContain('Test booking confirmed')
    expect(page()).not.toContain('Alpha')
    await go('hotels')
    press('Select stay')
    await go('booking')
    expect(page()).toContain('Test booking cancelled')

    press('Start a new booking')
    api['POST /bookings/quote'] = () => Response.json(quote)
    api['POST /bookings'] = () => Response.json(booking)
    await book()
    await screen.findByText('Test booking confirmed')
    press('Cancel booking')
    press('New trip')
    await act(async () => cancelled(Response.json({ ...booking, status: 'cancelled' })))
    expect(sessionStorage.getItem('travel-planner-session')).not.toContain('Alpha')
  })

  it('moves the keyboard to what replaced the button', async () => {
    await open()
    button('Check price and terms').focus()
    await checkPrice()
    expect(document.activeElement?.textContent).toBe('Alpha')
    fillGuests()
    button('Place test booking').focus()
    press('Place test booking')
    await screen.findByText('Test booking confirmed')
    expect(document.activeElement?.textContent).toBe('Test booking confirmed')
  })

  it('is still found when a new search gives the stay another offer', async () => {
    api['POST /chat'] = () => Response.json({ reply: 'Trip confirmed.', status: 'confirmed', trip_spec: rome, hotels: [{ ...hotel, offer_id: 'offer-9' }] })
    await open()
    await book()
    await screen.findByText('Test booking confirmed')
    await go('planner')
    fireEvent.change(document.querySelector('#trip-message')!, { target: { value: 'thanks' } })
    press('Send message')
    await screen.findByText(/Your trip details stayed the same/)
    await go('booking')
    expect(screen.getByText('Test booking confirmed')).toBeTruthy()
  })
})

describe('before a booking is possible', () => {
  it.each([
    ['an unconfirmed trip', { status: 'collecting' }, 'Confirm your trip first', '#planner'],
    ['no hotel', { selectedHotelId: undefined }, 'Select a hotel first', '#hotels'],
    ['a stay without an offer', { hotels: [{ ...hotel, offer_id: null }] }, 'Alpha can’t be booked here', '#hotels'],
  ])('points to the missing step with %s', async (_, changes, title, link) => {
    await open(changes)
    expect(screen.getByRole('heading', { name: title })).toBeTruthy()
    expect(document.querySelector('.empty a')?.getAttribute('href')).toBe(link)
    expect(sent.filter(([key]) => key.includes('bookings'))).toHaveLength(0)
  })
})

describe('my bookings', () => {
  const older = { ...booking, booking_id: 'q0', hotel_name: 'Earlier Inn', status: 'pending' }

  it('lists the bookings of earlier trips and keeps the trip up to date', async () => {
    api['GET /bookings'] = () => Response.json([booking, older])
    api['POST /bookings/q1/cancel'] = () => Response.json({ ...booking, status: 'cancelled' })
    api['GET /bookings/q0'] = () => Response.json({ ...older, status: 'confirmed' })
    await open({ bookings: [{ offerId: 'offer-1', stay: '', seenTotal: '600.00', quote, sent: true, booking }] }, 'bookings')
    const cards = await screen.findAllByRole('article')
    expect(cards).toHaveLength(2)
    fireEvent.click(within(cards[1]).getByRole('button', { name: 'Check status' }))
    await within(cards[1]).findByText('Test booking confirmed')
    fireEvent.click(within(cards[0]).getByRole('button', { name: 'Cancel booking' }))
    await within(cards[0]).findByText('The provider didn’t state a fee or refund.')
    await go('booking')
    expect(screen.getByText('Test booking cancelled')).toBeTruthy()
  })

  it('has an empty state, and can be loaded again after an error', async () => {
    api['GET /bookings'] = problem('A valid X-API-Key header is required.', 401)
    await open({}, 'bookings')
    await waitFor(async () => expect(await alertText()).toContain('X-API-Key'))
    api['GET /bookings'] = () => Response.json([])
    press('Try again')
    expect(await screen.findByText('No bookings yet')).toBeTruthy()
  })
})
