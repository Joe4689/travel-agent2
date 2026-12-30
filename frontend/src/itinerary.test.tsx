import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import { hotel, rome, user } from './testData'

const other = { ...hotel, hotel_id: 'h2', name: 'Beta', latitude: null, longitude: null }
const session = { id: 'session-1', userId: 'u1', turns: [{ message: 'yes', reply: 'Confirmed.' }], trip: rome, status: 'confirmed', hotels: [hotel, other], selectedHotelId: 'h1' }

function leg(minutes: number | null, meters: number | null) {
  return { from_place: 'a', to_place: 'b', walk_distance_meters: meters, walk_time_minutes: minutes, drive_distance_meters: meters, drive_time_minutes: minutes && 5, recommended_mode: null }
}
function slot(time: string, name: string, place: object = {}, travel: object = leg(12, 900)) {
  return { time_of_day: time, type: 'attraction', travel_from_previous: travel, estimated_cost: null, place: {
    id: name, name, type: 'attraction', address: '', latitude: 41.9, longitude: 12.5, opening_hours: null, website: null, cuisine: null, famous: false, ...place,
  } }
}
// The format that FastAPI sends from schemas/plan.py.
const dayOne = {
  day: 1, date: '2027-06-10', return_to_hotel: leg(65, 5200),
  total_walk_distance_meters: 15000, total_walk_time_minutes: 180, total_drive_distance_meters: null, total_drive_time_minutes: null,
  slots: [
    slot('morning', 'Colosseum', { famous: true, address: 'Piazza Test 1', opening_hours: 'Mo-Su 09:00-19:00', website: 'https://example.com/colosseum' }),
    slot('lunch', 'Trattoria', { type: 'restaurant', cuisine: 'italian;fine_dining', website: 'javascript:alert(1)' }, leg(null, null)),
    slot('afternoon', 'Galleria', { type: 'mall' }),
    slot('dinner', 'Osteria', { type: 'restaurant' }),
  ],
}
const dayTwo = { ...dayOne, day: 2, date: '2027-06-11', slots: [slot('morning', 'Pantheon')], total_walk_time_minutes: null }
function planAnswer(changes: object = {}) {
  return Response.json({
    city: 'Rome', country: 'Italy', num_days: 4, status: 'ready', warnings: [], days: [dayOne, dayTwo],
    anchor_hotel: { hotel_id: 'h1', name: 'Alpha', latitude: 41.9, longitude: 12.5 }, ...changes,
  })
}

const plan = vi.fn<(body: unknown) => Response | Promise<Response>>()

/** The app of a logged-in traveler, once the backend has said who that is. */
async function show() {
  const view = render(<App />)
  await waitFor(() => { if (screen.queryByText('Checking your login…')) throw new Error('still checking') })
  return view
}
async function open(changes: object = {}, page = 'itinerary') {
  sessionStorage.setItem('travel-planner-session', JSON.stringify({ ...session, ...changes }))
  window.location.hash = page
  return await show()
}
const create = () => fireEvent.click(screen.getByRole('button', { name: 'Create my itinerary' }))
const day = async (number: number) => within(await screen.findByRole('article', { name: 'Day ' + number }))
async function go(page: string) {
  await act(async () => { window.location.hash = page; window.dispatchEvent(new HashChangeEvent('hashchange')) })
}

beforeEach(() => {
  sessionStorage.clear()
  plan.mockReset().mockImplementation(() => planAnswer())
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) =>
    url === '/api/plan' ? plan(JSON.parse(String(init?.body))) :
      url === '/api/auth/session' ? Response.json({ user }) : Response.json({ status: 'ok' })))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('creating an itinerary', () => {
  it('sends the trip and the hotel only when asked', async () => {
    await open()
    expect(plan).not.toHaveBeenCalled()
    create()
    await day(1)
    expect(plan).toHaveBeenCalledExactlyOnceWith({
      city: 'Rome', country: 'Italy', num_days: 4, start_date: '2027-06-10', interests: ['history'],
      hotel_id: 'h1', hotel_name: 'Alpha', latitude: 41.9, longitude: 12.5,
    })
  })

  it('uses the country without a city, and the hotel name without coordinates', async () => {
    await open({ trip: { ...rome, region: null }, selectedHotelId: 'h2' })
    create()
    await day(1)
    expect(plan).toHaveBeenCalledWith(expect.objectContaining({ city: 'Italy', country: 'Italy', hotel_name: 'Beta', latitude: null, longitude: null }))
  })

  it('shows that it is loading, also after visiting another page, and asks once', async () => {
    let finish = (_: Response) => {}
    plan.mockReturnValue(new Promise(resolve => { finish = resolve }))
    await open()
    create()
    expect(screen.getByRole('status').textContent).toContain('Creating your itinerary…')
    expect(screen.queryByRole('button', { name: 'Create my itinerary' })).toBeNull()
    await go('overview')
    await go('itinerary')
    expect(screen.getByRole('status').textContent).toContain('Creating your itinerary…')
    await act(async () => finish(planAnswer()))
    await day(1)
    expect(screen.queryByText('Creating your itinerary…')).toBeNull()
    expect(plan).toHaveBeenCalledTimes(1)
  })

  it('ignores an answer for a hotel that is no longer selected', async () => {
    const answers: Array<(response: Response) => void> = []
    plan.mockImplementation(() => new Promise(resolve => answers.push(resolve)))
    await open()
    create()
    await go('hotels')
    fireEvent.click(screen.getByRole('button', { name: 'Select stay' }))
    await go('itinerary')
    create()
    await act(async () => answers[1](planAnswer({ anchor_hotel: { name: 'Beta' } })))
    await act(async () => answers[0](planAnswer()))
    expect(screen.getByText('Starting from Beta each day.')).toBeTruthy()
  })
})

describe('the plan', () => {
  it('shows each stop with its details and travel times', async () => {
    await open()
    create()
    const first = await day(1)
    expect(screen.getByText('Starting from Alpha each day.')).toBeTruthy()
    expect(first.getByText(/^Thursday,? 10 Jun 2027$/)).toBeTruthy()
    expect(first.getAllByRole('heading', { level: 3 }).map(item => item.textContent)).toEqual(['Colosseum', 'Trattoria', 'Galleria', 'Osteria'])
    const [morning, lunch] = first.getAllByRole('listitem').map(item => within(item))
    for (const text of ['Morning', 'Famous sight', 'Attraction', 'Piazza Test 1', 'Opening hours: Mo-Su 09:00-19:00', '12 min walk (900 m) or 5 min drive (900 m)']) {
      expect(morning.getByText(text)).toBeTruthy()
    }
    expect(morning.getByRole('link').getAttribute('href')).toBe('https://example.com/colosseum')
    for (const text of ['Restaurant', 'Cuisine: italian, fine dining', 'Travel time unavailable']) expect(lunch.getByText(text)).toBeTruthy()
    expect(first.getByText('Back to the hotel: 1 h 5 min walk (5.2 km) or 5 min drive (5.2 km)')).toBeTruthy()
    expect(first.getByText('Travel for the whole day: 3 h walk (15 km)')).toBeTruthy()
  })

  it('never links to an address that is not a website', async () => {
    await open()
    create()
    const [, lunch] = (await day(1)).getAllByRole('listitem')
    expect(within(lunch).queryByRole('link')).toBeNull()
    expect(document.body.innerHTML).not.toContain('javascript:')
  })

  it('explains a partial plan and shows the gaps as free time', async () => {
    const warning = 'There weren\'t enough open places nearby to fill 1 of 4 days (day 2).'
    plan.mockImplementation(() => planAnswer({ status: 'partial', warnings: [warning] }))
    await open()
    create()
    const second = await day(2)
    expect(second.getAllByText('Free time')).toHaveLength(3)
    expect(second.getByText('Total travel time unavailable')).toBeTruthy()
    const notice = within(screen.getByRole('region', { name: 'About this itinerary' }))
    expect(notice.getByText('Some days have free time')).toBeTruthy()
    expect(notice.getByText(warning)).toBeTruthy()
  })

  it('shows a warning about a complete plan without calling it partial', async () => {
    plan.mockImplementation(() => planAnswer({ warnings: ['The famous sights may be missing.'] }))
    await open()
    create()
    expect(await screen.findByText('The famous sights may be missing.')).toBeTruthy()
    expect(screen.queryByText('Some days have free time')).toBeNull()
  })
})

describe('keeping the plan', () => {
  it('survives a page refresh without a new request', async () => {
    const page = await open()
    create()
    await day(1)
    page.unmount()
    await show()
    expect((await day(1)).getByText('Colosseum')).toBeTruthy()
    expect(plan).toHaveBeenCalledTimes(1)
    await go('overview')
    expect(screen.getByText('2 days planned')).toBeTruthy()
  })

  it('is hidden for another hotel, and back for the same one', async () => {
    await open()
    create()
    await day(1)
    await go('hotels')
    fireEvent.click(screen.getByRole('button', { name: 'Select stay' }))
    await go('itinerary')
    expect(screen.getByText('Plan your 4 days around Beta')).toBeTruthy()
    expect(screen.queryByRole('article')).toBeNull()
    await go('hotels')
    fireEvent.click(screen.getByRole('button', { name: 'Select stay' }))
    await go('itinerary')
    await day(1)
    expect(plan).toHaveBeenCalledTimes(1)
  })

  it('is hidden after the trip changed', async () => {
    const page = await open()
    create()
    await day(1)
    page.unmount()
    const saved = JSON.parse(sessionStorage.getItem('travel-planner-session')!)
    await open({ ...saved, trip: { ...rome, num_days: 3 } })
    expect(screen.getByRole('button', { name: 'Create my itinerary' })).toBeTruthy()
    expect(screen.queryByRole('article')).toBeNull()
  })
})

describe('failures', () => {
  it.each([
    ['no places (404)', () => Response.json({ detail: 'No places to visit were found within 5 km of Alpha. Try a larger radius or other activities.' }, { status: 404 }), /couldn’t find places to visit near this hotel/],
    ['the limit (429)', () => Response.json({ detail: 'Too many requests.' }, { status: 429, headers: { 'Retry-After': '7200' } }), /Please wait 2 hours and try again/],
    ['the service (503)', () => Response.json({ detail: 'GEOAPIFY_API_KEY is missing.' }, { status: 503 }), /^The itinerary service is unavailable right now/],
    ['an unexpected answer', () => Response.json({ days: [] }), /unexpected itinerary/],
    ['no connection', () => Promise.reject(new TypeError('Failed to fetch')), /Could not reach the travel planner/],
  ])('explains %s and can try again', async (_, answer, message) => {
    plan.mockImplementationOnce(answer)
    await open()
    create()
    expect((await screen.findByRole('alert')).textContent).toMatch(message)
    expect(document.body.textContent).not.toContain('GEOAPIFY_API_KEY')
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await day(1)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(plan).toHaveBeenCalledTimes(2)
  })
})

describe('before an itinerary is possible', () => {
  it.each([
    ['an unconfirmed trip', { status: 'collecting' }, 'Confirm your trip first', '#planner'],
    ['no hotel', { selectedHotelId: undefined }, 'Select a hotel first', '#hotels'],
    ['15 days', { trip: { ...rome, num_days: 15 } }, 'Itineraries cover up to 14 days', '#planner'],
  ])('points to the missing step with %s', async (_, changes, title, link) => {
    await open(changes)
    const page = within(screen.getByRole('main'))
    expect(page.getByRole('heading', { name: title })).toBeTruthy()
    expect(page.getByRole('link').getAttribute('href')).toBe(link)
    expect(page.queryByRole('button')).toBeNull()
    expect(plan).not.toHaveBeenCalled()
  })

  it('allows a trip of exactly 14 days', async () => {
    await open({ trip: { ...rome, num_days: 14 } })
    create()
    await day(1)
    expect(plan).toHaveBeenCalledWith(expect.objectContaining({ num_days: 14 }))
  })
})
