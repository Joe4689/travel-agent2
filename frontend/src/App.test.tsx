import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import { emptyTrip, hotel, rome, user } from './testData'

let chat: () => Response

beforeEach(() => {
  sessionStorage.clear()
  window.location.hash = 'planner'
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('/health') ? Response.json({ status: 'ok' }) :
    url.endsWith('/auth/session') ? Response.json({ user }) : chat()))
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

/** The app of a logged-in traveler, once the backend has said who that is. */
async function show() {
  const view = render(<App />)
  await waitFor(() => { if (screen.queryByText('Checking your login…')) throw new Error('still checking') })
  return view
}
async function send(message: string) {
  await show()
  fireEvent.change(composer(), { target: { value: message } })
  fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
}

function composer() {
  return screen.getByRole<HTMLTextAreaElement>('textbox', { name: /describe your ideal trip|continue planning/i })
}

it('shows the reply and the trip in any currency', async () => {
  chat = () => Response.json({
    reply: 'What day would you like the trip to start?', status: 'collecting', hotels: [],
    trip_spec: { country: 'Japan', budget_amount: 300000, budget_currency: 'JPY' },
  })
  await send('Japan, 300000 yen')
  expect(await screen.findByText('What day would you like the trip to start?')).toBeTruthy()
  const summary = within(screen.getByRole('complementary', { name: 'Persistent trip summary' }))
  expect(summary.getByText('JPY 300,000 total')).toBeTruthy()
  expect(composer().value).toBe('')
})

it('says how long to wait after a 429 and keeps the draft', async () => {
  chat = () => Response.json({ detail: 'Too many requests.' }, { status: 429, headers: { 'Retry-After': '30' } })
  await send('Japan, 300000 yen')
  expect((await screen.findByRole('alert')).textContent).toContain('Please wait 30 seconds and try again.')
  expect(composer().value).toBe('Japan, 300000 yen')
})

it('guides a new traveler through a failed message, form recovery and the workspace', async () => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-02T12:00:00') })
  chat = () => Response.json({reply: "Sorry, I didn't catch that. Could you rephrase?", status:'collecting', trip_spec:null, hotels:[]})
  await send('maybe somewhere?')
  expect((await screen.findByRole('alert')).textContent).toContain('couldn’t process your message')
  expect(composer().value).toBe('maybe somewhere?')
  fireEvent.click(screen.getByRole('button', {name:/Enter details by hand/}))
  const fields = [['City or area','Rome'],['Destination country','Italy'],['Travel start date','2027-06-10'],
    ['Duration in days','5'],['Travelers','2'],['Trip budget','2000'],['Budget currency','EUR']]
  for (const [name,value] of fields) fireEvent.change(screen.getByLabelText(name),{target:{value}})
  chat = () => Response.json({reply:'Here is what I have: Italy. Is this right?', status:'collecting', hotels:[],
    trip_spec:{region:'Rome',country:'Italy',start_date:'2027-06-10',num_days:5,party_size:2,budget_amount:2000,budget_currency:'EUR'}})
  fireEvent.click(screen.getByRole('button',{name:'Send updates'}))
  await screen.findByText('All your updates were saved.')
  const panel = screen.getByRole('complementary',{name:'Persistent trip summary'})
  for (const value of ['Rome','Italy','2027','5 days','2 travelers','EUR','2,000','6 of 6']) expect(panel.textContent).toContain(value)
  for (const hash of ['hotels','overview','itinerary','budget','planner']) {
    window.location.hash = hash
    fireEvent(window, new Event('hashchange'))
    expect(document.querySelector('main')?.textContent?.trim()).toBeTruthy()
    expect(document.querySelector('nav [aria-current="page"]')?.getAttribute('href')).toBe('#'+hash)
  }
}, 30000)

const fallback = "Sorry, I didn't catch that. Could you rephrase?"
const summary = 'Here is what I have: Italy (Rome). Is this right?'
const lostTrip = 'The planner no longer has your trip details. Please enter them again.'
const answer = (reply: string, changes: object = {}) =>
  Response.json({ reply, status: 'collecting', trip_spec: rome, hotels: [], ...changes })

const reviewing = { id: 'session-1', userId: 'u1', turns: [{ message: 'Rome', reply: summary }], trip: rome, status: 'collecting', hotels: [] }
const second = { ...hotel, hotel_id: 'h2', name: 'Beta' }
const confirmed = {
  ...reviewing, turns: [{ message: 'yes', reply: 'Trip confirmed.' }], status: 'confirmed',
  hotels: [hotel, second], selectedHotelId: 'h1', comparisonIds: ['h1', 'h2'],
}

async function open(session: object, page = 'planner') {
  sessionStorage.setItem('travel-planner-session', JSON.stringify(session))
  window.location.hash = page
  await show()
}
async function go(page: string) {
  await act(async () => { window.location.hash = page; window.dispatchEvent(new HashChangeEvent('hashchange')) })
}
function type(message: string) {
  fireEvent.change(composer(), { target: { value: message } })
  fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
}
const alertText = async () => (await screen.findByRole('alert')).textContent
const confirmButton = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Confirm my trip' })
const page = () => document.querySelector('main')!.textContent

async function expectNoHotels() {
  for (const name of ['hotels', 'compare', 'overview', 'budget', 'itinerary', 'planner']) {
    await go(name)
    expect(page()).not.toMatch(/Alpha|Beta/)
    expect(page()).not.toMatch(/confirmed journey/i)
  }
  await go('confirmation')
  expect(confirmButton().disabled).toBe(true)
}

describe('a message that fails', () => {
  it('shows an error, asks no made-up question and keeps the text', async () => {
    chat = () => answer(fallback, { trip_spec: emptyTrip })
    await send('Paris, France for 5 days')
    expect(await alertText()).toContain('The planner couldn’t process your message, so nothing was changed. Please try again.')
    expect(page()).not.toMatch(/Which |How many |What date |What is your budget/)
    expect(composer().value).toBe('Paris, France for 5 days')
  })

  it('says so when confirming, and can be tried again', async () => {
    chat = () => answer(fallback)
    await open(reviewing, 'confirmation')
    fireEvent.click(confirmButton())
    expect(await alertText()).toContain('Your trip isn’t confirmed yet. The planner couldn’t process your message')
    expect(page()).not.toContain('Which trip detail')
    chat = () => answer('Trip confirmed.', { status: 'confirmed', hotels: [hotel] })
    fireEvent.click(confirmButton())
    expect(await screen.findByText('Your journey is confirmed')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it.each([
    ['a server error', () => answer('Something went wrong.', { status: 'error', trip_spec: null }), 'Something went wrong.'],
    ['an HTTP error', () => Response.json({ detail: 'Internal error.' }, { status: 500 }), 'Internal error.'],
    ['a lost connection', () => { throw new TypeError('Failed to fetch') }, 'Could not reach the travel planner.'],
    ['a rate limit', () => Response.json({ detail: 'Too many requests.' }, { status: 429, headers: { 'Retry-After': '30' } }), 'Please wait 30 seconds'],
  ])('says that the trip is not confirmed after %s', async (_, failure, reason) => {
    chat = failure
    await open(reviewing, 'confirmation')
    fireEvent.click(confirmButton())
    const text = await alertText()
    expect(text).toContain('Your trip isn’t confirmed yet. ')
    expect(text).toContain(reason)
    await waitFor(() => expect(confirmButton().disabled).toBe(false))
  })

  it('treats a typed yes as a confirmation and keeps it', async () => {
    chat = () => answer(fallback)
    await open(reviewing)
    type('yes')
    expect(await alertText()).toContain('Your trip isn’t confirmed yet. ')
    expect(page()).not.toContain('Which trip detail')
    expect(composer().value).toBe('yes')
  })

  it('does not call another message a confirmation', async () => {
    chat = () => answer(fallback)
    await open(reviewing)
    type('make it 5 days')
    expect(await alertText()).not.toContain('confirmed')
  })
})

it('says so when the planner asks to confirm once more', async () => {
  chat = () => answer(summary)
  await open(reviewing, 'confirmation')
  fireEvent.click(confirmButton())
  expect(await alertText()).toBe('Your trip isn’t confirmed yet. Please check the details and confirm again.')
})

describe('hotels of an earlier trip', () => {
  it('disappear when the server has lost the chat', async () => {
    chat = () => answer(fallback, { trip_spec: emptyTrip })
    await open(confirmed)
    type('make it 5 days')
    expect(await alertText()).toContain(lostTrip)
    await expectNoHotels()
  })

  it('leave nothing to confirm when the server lost the chat during the review', async () => {
    chat = () => answer(fallback, { trip_spec: emptyTrip })
    await open(reviewing, 'confirmation')
    fireEvent.click(confirmButton())
    expect(await alertText()).toBe('Your trip isn’t confirmed yet. ' + lostTrip)
    expect(confirmButton().disabled).toBe(true)
  })

  it('stay hidden in a mixed-up session saved earlier', async () => {
    await open({ ...confirmed, trip: emptyTrip })
    await expectNoHotels()
  })

  it('stay after a lost connection, because the trip is still the same', async () => {
    chat = () => { throw new TypeError('Failed to fetch') }
    await open(confirmed)
    type('make it 5 days')
    expect(await alertText()).toContain('Could not reach the travel planner.')
    await go('hotels')
    expect(page()).toContain('Beta')
    expect(screen.getByRole('button', { name: 'Selected' })).toBeTruthy()
  })

  // The backend forgets the offers after an hour or a restart, and then answers without them.
  it.each([['a side question', 'I can only help with planning your trip.'], ['a failed answer', fallback]])('stay after %s', async (_, reply) => {
    chat = () => answer(reply, { status: 'confirmed' })
    await open(confirmed)
    type('tell me a joke')
    await waitFor(() => expect(composer().readOnly).toBe(false))
    await go('hotels')
    expect(page()).toContain('Beta')
    expect(screen.getByRole('button', { name: 'Selected' })).toBeTruthy()
  })

  it('go when a new search finds nothing', async () => {
    chat = () => answer('Trip confirmed. I found no hotel offers that fit your filters.', { status: 'confirmed' })
    await open(confirmed)
    type('yes please')
    await waitFor(() => expect(composer().readOnly).toBe(false))
    await go('hotels')
    expect(page()).not.toContain('Beta')
  })

  it('are not hidden by a filter that was set for other stays', async () => {
    chat = () => answer('Trip confirmed. I found 1 matching hotel offer(s).', { status: 'confirmed', hotels: [{ ...second, hotel_id: 'h3', name: 'Gamma', stars: 3 }] })
    await open(confirmed, 'hotels')
    fireEvent.change(screen.getByLabelText('Hotel stars'), { target: { value: '4' } })
    fireEvent.change(screen.getByLabelText('Sort by'), { target: { value: 'price' } })
    await go('planner')
    type('yes')
    await waitFor(() => expect(composer().readOnly).toBe(false))
    await go('hotels')
    expect(page()).toContain('Gamma')
    expect(screen.getByLabelText<HTMLSelectElement>('Sort by').value).toBe('price')
  })
})

describe('the trip form', () => {
  const field = (name: string) => screen.getByLabelText<HTMLInputElement>(name)

  it('adds to the interests that the chat saved in the meantime', async () => {
    const trip = { ...rome, interests: [] }
    chat = () => answer(summary, { trip_spec: rome })
    await open({ ...reviewing, trip })
    fireEvent.click(screen.getByRole('button', { name: /Edit|Enter details by hand|Add or edit/ }))
    fireEvent.click(field('food'))
    type('we love history')
    await waitFor(() => expect(composer().readOnly).toBe(false))
    expect(field('history').checked && field('food').checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    await waitFor(() => expect(vi.mocked(fetch).mock.lastCall![1]?.body).toContain('We love food.'))
    expect(vi.mocked(fetch).mock.lastCall![1]?.body).not.toContain('not interested')
  })

  it('is empty after New trip', async () => {
    vi.stubGlobal('confirm', () => true)
    await open(reviewing)
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    expect(screen.getByText('Change at least one detail before sending.')).toBeTruthy()
    fireEvent.change(field('City or area'), { target: { value: 'Paris' } })
    fireEvent.change(field('Duration in days'), { target: { value: '99' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    expect(document.querySelectorAll('.field-error')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'New trip' }))
    expect(field('City or area').value).toBe('')
    expect(field('Duration in days').value).toBe('')
    expect(document.querySelectorAll('.field-error')).toHaveLength(0)
    expect(screen.queryByText('Change at least one detail before sending.')).toBeNull()
    expect(document.activeElement).toBe(composer())
  })

  it.each([
    ['nothing is known', emptyTrip, 'city'],
    ['only the city is known', { ...emptyTrip, region: 'Rome' }, 'country'],
  ])('opens at the right destination field when %s', async (_, trip, name) => {
    await open({ ...reviewing, trip })
    fireEvent.click(screen.getByRole('button', { name: 'Add Destination' }))
    expect(document.querySelector<HTMLDetailsElement>('#trip-fields')!.open).toBe(true)
    expect(document.activeElement?.getAttribute('name')).toBe(name)
  })
})

describe('hotel details', () => {
  const partly = { ...rome, region: null, rooms: null, guest_nationality: null }
  const needs = () => Array.from(document.querySelectorAll('.summary .still-needed li span'), item => item.textContent)

  it('are listed together, as soon as the trip has begun', async () => {
    await open({ ...reviewing, trip: partly })
    expect(needs()).toEqual(['City', 'Guest nationality', 'Hotel rooms'])
    fireEvent.click(screen.getByRole('button', { name: 'Add hotel rooms' }))
    expect(document.activeElement?.getAttribute('name')).toBe('rooms')
    cleanup()
    await open(reviewing)
    expect(needs()).toEqual([])
    cleanup()
    await open({ ...reviewing, trip: { ...rome, num_days: 1 } })
    expect(needs()).toEqual(['A trip of at least 2 days'])
  })

  it('can be added before confirming, and from the hotel page', async () => {
    await open({ ...reviewing, trip: { ...partly, region: 'Rome' } }, 'confirmation')
    expect(page()).toContain('No hotel offers yet. The search also needs: guest nationality, hotel rooms.')
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Add hotel details' })))
    await go('planner')
    expect(document.activeElement?.getAttribute('name')).toBe('nationality')
    cleanup()
    await open({ ...confirmed, hotels: [], trip: { ...rome, rooms: null } }, 'hotels')
    expect(page()).not.toMatch(/city|nationality/i)
    fireEvent.click(screen.getByRole('button', { name: 'Add hotel details' }))
    await go('planner')
    expect(document.activeElement?.getAttribute('name')).toBe('rooms')
  })
})

describe('choosing hotel details', () => {
  const needing = { ...confirmed, hotels: [], selectedHotelId: undefined, comparisonIds: [], trip: { ...rome, guest_nationality: null, rooms: null, accommodation_budget_amount: null, party_size: 2 } }
  const field = (name: string) => screen.getByLabelText<HTMLSelectElement>(name)
  const sent = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/chat')).map(([, init]) => JSON.parse(String(init!.body)).message)
  const notice = () => within(document.querySelector<HTMLElement>('#trip-fields')!).getByRole('status').textContent
  // A browser fires input, lets React redraw, and only then fires change. fireEvent.change alone hides what happens in between.
  function choose(name: string, value: string) {
    const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!
    const select = field(name)
    act(() => { setValue.call(select, value); select.dispatchEvent(new Event('input', { bubbles: true })) })
    act(() => { select.dispatchEvent(new Event('change', { bubbles: true })) })
  }

  it.each([['Guest nationality', 'EG'], ['Budget currency', 'EUR'], ['Accommodation budget is', 'total']])('works like a real browser for %s', async (name, value) => {
    await open(needing)
    choose(name, value)
    expect(field(name).value).toBe(value)
  })

  it('asks on the hotel page only for what is missing, each with its own way in', async () => {
    await open(needing, 'hotels')
    const needs = () => Array.from(document.querySelectorAll('main .still-needed li span'), item => item.textContent)
    expect(needs()).toEqual(['Guest nationality', 'Hotel rooms', 'Accommodation budget'])
    expect(page()).not.toMatch(/a city|two days/)
    fireEvent.click(screen.getByRole('button', { name: 'Add accommodation budget' }))
    await go('planner')
    expect(document.activeElement?.getAttribute('name')).toBe('lodging')
  })

  it('keeps an unsent choice while visiting other pages and after a refresh, and says so', async () => {
    await open(needing)
    choose('Guest nationality', 'EG')
    await go('hotels')
    expect(page()).toContain('You filled in trip details that haven’t been sent yet.')
    await go('confirmation')
    expect(page()).toContain('You filled in trip details that haven’t been sent yet.')
    await go('planner')
    expect(field('Guest nationality').value).toBe('EG')
    cleanup()
    await show()
    expect(field('Guest nationality').value).toBe('EG')
    expect(document.querySelector<HTMLDetailsElement>('#trip-fields')!.open).toBe(true)
    expect(notice()).toBe('You have changes that haven’t been sent yet.')
  })

  it('shows the saved nationality as chosen, and asks for the rest without it', async () => {
    chat = () => answer('Noted.', { status: 'confirmed', trip_spec: { ...needing.trip, guest_nationality: 'EG' } })
    await open(needing)
    choose('Guest nationality', 'EG')
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    await screen.findByText('All your updates were saved.')
    expect(sent()).toEqual(['My nationality is EG.'])
    expect(field('Guest nationality').selectedOptions[0].text).toBe('Egypt')
    // choosing the same again is no change
    choose('Guest nationality', 'JP')
    choose('Guest nationality', 'EG')
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    expect(notice()).toBe('Change at least one detail before sending.')
    await go('hotels')
    expect(page()).not.toMatch(/nationality|sent yet/i)
    expect(page()).toContain('Hotel rooms')
  })

  it('sends the hotel details once, says that it is searching and leads to the stays', async () => {
    let finish = (_: Response) => {}
    chat = () => new Promise<Response>(resolve => { finish = resolve }) as unknown as Response
    await open(needing)
    choose('Guest nationality', 'EG')
    fireEvent.click(screen.getByRole('button', { name: 'Add room' }))
    fireEvent.change(field('Accommodation budget'), { target: { value: '900' } })
    const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Send updates' })
    fireEvent.click(button)
    fireEvent.click(button)
    fireEvent.submit(button.form!)
    expect(notice()).toBe('Saving your details and searching for hotels. This can take up to a minute.')
    expect(button.disabled).toBe(true)
    await go('hotels')
    expect(page()).toContain('A hotel search can take up to a minute.')
    await go('planner')
    expect(field('Guest nationality').value).toBe('EG')
    const trip = { ...needing.trip, guest_nationality: 'EG', rooms: [{ adults: 2, children_ages: [] }], accommodation_budget_amount: 900 }
    await act(async () => finish(answer('Trip confirmed.', { status: 'confirmed', hotels: [hotel, second], trip_spec: { ...trip, accommodation_budget_scope: 'per_person' } })))
    expect(sent()).toEqual(['Room 1: 2 adults. My nationality is EG. My accommodation budget is 900 GBP per person for the full stay.'])
    expect(page()).not.toContain('haven’t been sent')
    await go('hotels')
    expect(screen.getAllByRole('article')).toHaveLength(2)
  })

  it('links to the stays, or to the confirmation when a change needs one', async () => {
    chat = () => answer('Trip confirmed.', { status: 'confirmed', hotels: [hotel, second], trip_spec: { ...rome, interests: ['history', 'food'] } })
    await open(confirmed)
    fireEvent.click(screen.getByRole('checkbox', { name: 'food' }))
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    expect((await screen.findByRole('link', { name: 'See 2 stays' })).getAttribute('href')).toBe('#hotels')
    chat = () => answer(summary, { trip_spec: { ...rome, guest_nationality: 'JP' } })
    choose('Guest nationality', 'JP')
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    expect((await screen.findByRole('link', { name: 'Review and confirm your trip' })).getAttribute('href')).toBe('#confirmation')
    await go('hotels')
    expect(within(screen.getByRole('main')).getByRole('link', { name: 'Review and confirm' }).getAttribute('href')).toBe('#confirmation')
  })

  it('searches after confirming, and never asks again for what was given', async () => {
    chat = () => answer('Trip confirmed.', { status: 'confirmed', hotels: [hotel, second] })
    await open(reviewing, 'confirmation')
    expect(page()).not.toContain('No hotel offers yet')
    fireEvent.click(confirmButton())
    await screen.findByText('Your journey is confirmed')
    await go('hotels')
    expect(screen.getAllByRole('article')).toHaveLength(2)
    expect(sent()).toEqual(['yes'])
  })

  it.each([
    ['a lost connection', () => { throw new TypeError('Failed to fetch') }, 'Could not reach the travel planner.'],
    ['a server error', () => Response.json({ detail: 'Internal error.' }, { status: 500 }), 'Internal error.'],
    ['a rate limit', () => Response.json({ detail: 'x' }, { status: 429, headers: { 'Retry-After': '30' } }), 'Please wait 30 seconds'],
  ])('keeps the choice and explains %s next to the button', async (_, failure, reason) => {
    chat = failure
    await open(needing)
    choose('Guest nationality', 'EG')
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    await waitFor(() => expect(notice()).toContain('Your entries are still here, so you can try again.'))
    expect(notice()).toContain(reason)
    expect(field('Guest nationality').value).toBe('EG')
    chat = () => answer('Noted.', { status: 'confirmed', trip_spec: { ...needing.trip, guest_nationality: 'EG' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send updates' }))
    await screen.findByText('All your updates were saved.')
  })

  it('says that shown stays may change while an update runs', async () => {
    chat = () => new Promise<Response>(() => {}) as unknown as Response
    await open(confirmed)
    type('make it 6 days')
    await go('hotels')
    expect(screen.getByText('Updating your trip. These stays may change.')).toBeTruthy()
    expect(screen.getAllByRole('article')).toHaveLength(2)
  })
})

describe('the trip progress', () => {
  const progress = () => screen.getByRole('region', { name: 'Trip progress' })

  it.each([
    ['nothing yet', { ...reviewing, turns: [], trip: null }, 'Step 1 of 5 · Share your trip details', '#planner'],
    ['details to review', reviewing, 'Step 2 of 5 · Confirm your trip', '#confirmation'],
    ['a confirmed trip', { ...confirmed, selectedHotelId: undefined }, 'Step 3 of 5 · Choose your stay', '#hotels'],
    ['a selected stay', confirmed, 'Step 4 of 5 · Book your stay', '#booking'],
    ['a stay that can’t be booked', { ...confirmed, hotels: [{ ...hotel, offer_id: null }] }, 'Step 5 of 5 · Create your itinerary', '#itinerary'],
  ])('shows the next step with %s', async (_, session, text, link) => {
    await open(session, 'budget')
    expect(progress().textContent).toContain(text)
    expect(within(progress()).getByRole('link').getAttribute('href')).toBe(link)
  })

  it('does not wait for steps that this trip can’t have', async () => {
    await open({ ...confirmed, hotels: [{ ...hotel, offer_id: null }], trip: { ...rome, num_days: 15 } }, 'budget')
    expect(progress().textContent).toContain('Your trip is ready')
  })
})

it('keeps the hotel filters while visiting another page, until a new trip', async () => {
  vi.stubGlobal('confirm', () => true)
  chat = () => answer('Trip confirmed.', { status: 'confirmed', hotels: [hotel, second] })
  await open(confirmed, 'hotels')
  fireEvent.change(screen.getByLabelText('Hotel name or address'), { target: { value: 'Beta' } })
  await go('overview')
  await go('hotels')
  expect(screen.getAllByRole('article')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: 'New trip' }))
  await open(confirmed, 'hotels')
  expect(screen.getAllByRole('article')).toHaveLength(2)
})

it('sends a traveler without a confirmed trip back to the planner, also after a failed message', async () => {
  chat = () => answer(fallback, { trip_spec: { ...rome, start_date: null } })
  await open({ ...reviewing, trip: { ...rome, start_date: null } })
  type('hmm')
  await screen.findByRole('alert')
  await go('hotels')
  expect(page()).toContain('Return to your planner to complete and confirm your trip details.')
  expect(page()).not.toContain('couldn’t process')
})

it('says that nothing changed when a confirmed trip gets an edit the planner missed', async () => {
  chat = () => answer('Trip confirmed. I found 2 matching hotel offer(s).', { status: 'confirmed', hotels: [hotel, second] })
  await open(confirmed)
  type('make it 6 days')
  expect(await screen.findByText('Your trip details stayed the same.')).toBeTruthy()
  chat = () => answer('Trip confirmed.', { status: 'confirmed', hotels: [hotel], trip_spec: { ...rome, num_days: 6 } })
  type('6 days please')
  await screen.findByText('Trip confirmed.')
  expect(screen.getAllByText('Your trip details stayed the same.')).toHaveLength(1)
})

it('only offers start dates and warns about trip lengths the backend would refuse to plan', async () => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-02T12:00:00') })
  await open(reviewing)
  const start = screen.getByLabelText<HTMLInputElement>(/Travel start date/)
  expect([start.min, start.max]).toEqual(['2027-01-02', '2028-01-02'])
  const days = screen.getByLabelText('Duration in days')
  fireEvent.change(days, { target: { value: '14' } })
  expect(page()).not.toContain('Daily itineraries cover')
  fireEvent.change(days, { target: { value: '15' } })
  expect(page()).toContain('Daily itineraries cover trips of up to 14 days.')
})

it('names each page in the browser tab', async () => {
  await open(confirmed, 'hotels')
  expect(document.title).toBe('Hotels · Travel Planner')
  await go('home')
  expect(document.title).toBe('Travel Planner')
})

it.each(['2027-01-02', '2027-06-09', '2027-06-11', '2027-08-31', '2027-12-31'])('suggests a date that can be planned on %s', async today => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(today + 'T12:00:00') })
  await show()
  const example = /^Rome, Italy for 5 days from (\d{1,2} [A-Z][a-z]+ \d{4}), 2 travelers, 2,000 EUR total$/.exec(composer().placeholder)
  const days = (new Date(example![1]).getTime() - Date.now()) / 86_400_000
  expect(days).toBeGreaterThan(0)
  expect(days).toBeLessThan(365)
})
