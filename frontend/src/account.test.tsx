import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import type { User } from './api'
import { hotel, rome, user } from './testData'

const omar: User = { user_id: 'u2', full_name: 'Omar Test', email: 'omar@example.com' }
const trip = {
  id: 'session-1', userId: 'u1', turns: [{ message: 'yes', reply: 'Trip confirmed.' }], trip: rome, status: 'confirmed',
  hotels: [hotel], selectedHotelId: 'h1',
}

/** A stand-in for the backend: `loggedIn` is what its login cookie would say. */
let loggedIn: User | null
let api: Record<string, () => Response | Promise<Response>>
let sent: Array<[string, unknown]>
const calls = (route: string) => sent.filter(([key]) => key === route).map(([, body]) => body)
const problem = (detail: unknown, status: number, headers = {}) => () => Response.json({ detail }, { status, headers })

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  window.location.hash = ''
  loggedIn = null
  sent = []
  api = {
    'GET /auth/session': () => Response.json({ user: loggedIn }),
    'POST /auth/login': () => Response.json({ user: loggedIn = user }),
    'POST /auth/signup': () => Response.json({ user: loggedIn = user }, { status: 201 }),
    'POST /auth/logout': () => Response.json({ user: loggedIn = null }),
    'GET /health': () => Response.json({ status: 'ok' }),
    'GET /bookings': () => loggedIn ? Response.json([]) : problem('Please log in to continue.', 401)(),
    'POST /chat': () => Response.json({ reply: 'What day would you like the trip to start?', status: 'collecting', trip_spec: { country: 'Japan' }, hotels: [] }),
  }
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

async function open(page: string) {
  window.location.hash = page
  const view = render(<App />)
  await waitFor(() => expect(screen.queryByText('Checking your login…')).toBeNull())
  return view
}
async function go(page: string) {
  await act(async () => { window.location.hash = page; window.dispatchEvent(new HashChangeEvent('hashchange')) })
}
const title = (name: string) => screen.findByRole('heading', { level: 1, name })
const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label)
const fill = (values: Record<string, string>) => {
  for (const [label, value] of Object.entries(values)) fireEvent.change(field(label), { target: { value } })
}
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const errorOf = (label: string) => document.getElementById(field(label).getAttribute('aria-describedby') ?? '')?.textContent
const account = { 'Full name': ' Maya Test ', Email: ' maya@example.com ', Password: 'blue-ferry-42', 'Confirm password': 'blue-ferry-42' }
const login = { Email: 'maya@example.com', Password: 'blue-ferry-42' }
const workspace = () => screen.findByRole('navigation', { name: 'Trip navigation' })

describe('signing up', () => {
  it('creates the account and opens the planner', async () => {
    await open('signup')
    await title('Create your account')
    fill(account)
    press('Create account')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Creating your account…' }).disabled).toBe(true)
    await workspace()
    expect(calls('POST /auth/signup')).toEqual([{ full_name: 'Maya Test', email: 'maya@example.com', password: 'blue-ferry-42' }])
    expect(window.location.hash).toBe('#planner')
    expect(screen.getByText('Maya Test')).toBeTruthy()
    expect(JSON.stringify([{ ...sessionStorage }, { ...localStorage }])).not.toContain('blue-ferry')
  })

  it.each([
    ['Full name', { 'Full name': '  ' }, 'Enter your full name.'],
    ['Email', { Email: '' }, 'Enter your email.'],
    ['Email', { Email: 'maya@example' }, 'Enter an email address such as name@example.com.'],
    ['Password', { Password: '', 'Confirm password': '' }, 'Choose a password.'],
    ['Password', { Password: 'short-1', 'Confirm password': 'short-1' }, 'Use at least 8 characters.'],
    ['Confirm password', { 'Confirm password': '' }, 'Enter the password again.'],
    ['Confirm password', { 'Confirm password': 'blue-ferry-43' }, 'The two passwords are not the same.'],
  ])('refuses a wrong %s before sending it (%o)', async (label, changes, message) => {
    await open('signup')
    fill({ ...account, ...changes })
    press('Create account')
    expect(errorOf(label)).toBe(message)
    expect(document.activeElement).toBe(field(label))
    expect(calls('POST /auth/signup')).toEqual([])
    fill({ [label]: 'x' })
    expect(field(label).getAttribute('aria-invalid')).toBe('false')
  })

  it.each([
    ['Email', problem('An account with this email already exists. Please log in instead.', 409), 'An account with this email already exists. Please log in instead.'],
    ['Password', problem([{ loc: ['body', 'password'], msg: 'Value error, is too easy to guess' }], 422), 'Password is too easy to guess.'],
  ])('shows what the backend refuses next to %s and keeps the entries', async (label, answer, message) => {
    api['POST /auth/signup'] = answer
    await open('signup')
    fill(account)
    press('Create account')
    await waitFor(() => expect(errorOf(label)).toBe(message))
    expect(document.activeElement).toBe(field(label))
    expect(field('Full name').value).toBe(account['Full name'])
    expect(screen.queryByRole('navigation', { name: 'Trip navigation' })).toBeNull()
  })
})

describe('logging in', () => {
  it('goes on to the page that was asked for', async () => {
    await open('budget')
    await title('Welcome back')
    await waitFor(() => expect(window.location.hash).toBe('#login'))
    expect(document.title).toBe('Log in · Travel Planner')
    fill(login)
    press('Log in')
    await workspace()
    await waitFor(() => expect(window.location.hash).toBe('#budget'))
  })

  it.each([
    ['a wrong password', problem('The email or password is incorrect.', 401), 'The email or password is incorrect.'],
    ['too many tries', problem('Too many requests.', 429, { 'Retry-After': '30' }), 'Please wait 30 seconds and try again.'],
    ['no connection', () => { throw new TypeError('Failed to fetch') }, 'Could not reach the travel planner.'],
  ])('explains %s and can be sent again', async (_, answer, message) => {
    const works = api['POST /auth/login']
    api['POST /auth/login'] = answer
    await open('login')
    fill(login)
    press('Log in')
    expect((await screen.findByRole('alert')).textContent).toContain(message)
    api['POST /auth/login'] = works
    press('Log in')
    await workspace()
  })

  it('links to signing up and back, and can show the password', async () => {
    await open('login')
    expect(screen.getByRole('link', { name: 'Create an account' }).getAttribute('href')).toBe('#signup')
    expect(field('Password').type).toBe('password')
    fireEvent.click(field('Show password'))
    expect(field('Password').type).toBe('text')
    await go('signup')
    await title('Create your account')
    expect(screen.getAllByRole('link', { name: 'Log in' })[0].getAttribute('href')).toBe('#login')
  })

  it('keeps the destination that was chosen before', async () => {
    await open('home')
    await go('destination/kyoto')
    const plan = document.querySelector<HTMLAnchorElement>('main a[href="#planner"]')!
    fireEvent.click(plan)
    await go('planner')
    await title('Welcome back')
    fill(login)
    press('Log in')
    await workspace()
    expect(screen.getByRole<HTMLTextAreaElement>('textbox', { name: /ideal trip|continue planning/i }).value).toContain('Kyoto')
  })
})

describe('protected pages', () => {
  it.each(['planner', 'confirmation', 'hotels', 'compare', 'booking', 'bookings', 'overview', 'itinerary', 'budget'])('asks to log in before showing %s', async page => {
    sessionStorage.setItem('travel-planner-session', JSON.stringify(trip))
    await open(page)
    await title('Welcome back')
    expect(document.body.textContent).not.toMatch(/Rome|Alpha/)
    expect(sent.map(([key]) => key)).toEqual(['GET /auth/session'])
  })

  it('shows the home page to everyone', async () => {
    await open('home')
    expect(await screen.findByRole('link', { name: 'Log in' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Sign up' })).toBeTruthy()
  })

  it('shows nothing private until the backend has answered', async () => {
    sessionStorage.setItem('travel-planner-session', JSON.stringify(trip))
    api['GET /auth/session'] = () => new Promise(() => {})
    window.location.hash = 'overview'
    render(<App />)
    expect(screen.getByRole('status').textContent).toBe('Checking your login…')
    expect(document.body.textContent).not.toContain('Rome')
  })

  it('says when the login can’t be checked, and tries again', async () => {
    loggedIn = user
    const works = api['GET /auth/session']
    api['GET /auth/session'] = () => { throw new TypeError('Failed to fetch') }
    await open('planner')
    expect((await screen.findByRole('alert')).textContent).toContain('Could not reach the travel planner.')
    api['GET /auth/session'] = works
    press('Try again')
    await workspace()
  })
})

describe('staying logged in', () => {
  beforeEach(() => {
    loggedIn = user
    sessionStorage.setItem('travel-planner-session', JSON.stringify(trip))
  })

  it('survives a refresh with the trip', async () => {
    const first = await open('overview')
    first.unmount()
    await open('overview')
    expect(document.querySelector('main')!.textContent).toContain('Rome')
    expect(calls('GET /auth/session')).toHaveLength(2)
  })

  it('skips the login page', async () => {
    await open('login')
    await workspace()
    await waitFor(() => expect(window.location.hash).toBe('#planner'))
  })

  it.each([['of another traveler', omar, trip], ['from before there were accounts', user, { ...trip, userId: undefined }]])('never shows a saved trip %s', async (_, who, saved) => {
    loggedIn = who
    sessionStorage.setItem('travel-planner-session', JSON.stringify(saved))
    await open('overview')
    await workspace()
    expect(document.body.textContent).not.toMatch(/Rome|Alpha/)
    expect(sessionStorage.getItem('travel-planner-session')).not.toContain('Rome')
  })

  it('asks to log in again when the login has ended, and brings the trip back', async () => {
    await open('overview')
    loggedIn = null
    await go('bookings')
    expect(await screen.findByText('Your login has ended. Please log in again.')).toBeTruthy()
    fill(login)
    press('Log in')
    await workspace()
    await go('overview')
    expect(document.querySelector('main')!.textContent).toContain('Rome')
  })

  it('keeps a message that could not be sent because the login had ended', async () => {
    await open('planner')
    const composer = () => screen.getByRole<HTMLTextAreaElement>('textbox', { name: /continue planning/i })
    fireEvent.change(composer(), { target: { value: 'make it 6 days' } })
    loggedIn = null
    api['POST /chat'] = problem('Please log in to continue.', 401)
    press('Send message')
    expect(await screen.findByText('Your login has ended. Please log in again.')).toBeTruthy()
    fill(login)
    press('Log in')
    await workspace()
    expect(composer().value).toBe('make it 6 days')
  })

  it('notices that another tab logged in as someone else', async () => {
    await open('overview')
    loggedIn = omar
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
    expect(await screen.findByText('Omar Test')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/Rome|Alpha/)
  })

  it('does not end the login over a missing access key', async () => {
    api['GET /bookings'] = problem('A valid X-API-Key header is required.', 401)
    await open('bookings')
    expect((await screen.findByRole('alert')).textContent).toContain('X-API-Key')
    expect(await workspace()).toBeTruthy()
  })
})

describe('logging out', () => {
  beforeEach(() => {
    loggedIn = user
    sessionStorage.setItem('travel-planner-session', JSON.stringify(trip))
  })

  it('ends the login and leaves nothing of the trip behind', async () => {
    await open('overview')
    press('Log out')
    await title('Welcome back')
    expect(calls('POST /auth/logout')).toHaveLength(1)
    expect(sessionStorage.getItem('travel-planner-session')).toBeNull()
    expect(screen.queryByText('Your login has ended. Please log in again.')).toBeNull()
    api['POST /auth/login'] = () => Response.json({ user: loggedIn = omar })
    fill(login)
    press('Log in')
    await workspace()
    expect(window.location.hash).toBe('#planner')
    // the empty planner names Rome in its examples
    expect(document.body.textContent).not.toMatch(/Trip confirmed|Alpha/)
    expect(JSON.parse(sessionStorage.getItem('travel-planner-session')!)).toMatchObject({ userId: 'u2', turns: [], trip: null })
  })

  it('drops an answer that arrives afterwards', async () => {
    let finish = (_: Response) => {}
    api['POST /chat'] = () => new Promise(resolve => { finish = resolve })
    await open('planner')
    fireEvent.change(screen.getByRole('textbox', { name: /ideal trip|continue planning/i }), { target: { value: 'make it Japan' } })
    press('Send message')
    press('Log out')
    await title('Welcome back')
    await act(async () => finish(Response.json({ reply: 'Japan it is.', status: 'collecting', trip_spec: rome, hotels: [] })))
    expect(sessionStorage.getItem('travel-planner-session')).toBeNull()
  })

  it('asks first when a trip would be cleared', async () => {
    vi.mocked(window.confirm).mockReturnValue(false)
    await open('overview')
    press('Log out')
    expect(calls('POST /auth/logout')).toEqual([])
    expect(document.querySelector('main')!.textContent).toContain('Rome')
  })

  it('does not pretend when it fails', async () => {
    api['POST /auth/logout'] = () => { throw new TypeError('Failed to fetch') }
    await open('overview')
    press('Log out')
    expect((await screen.findByRole('alert')).textContent).toContain('You are still logged in.')
    expect(await workspace()).toBeTruthy()
    expect(sessionStorage.getItem('travel-planner-session')).toContain('Rome')
  })
})
