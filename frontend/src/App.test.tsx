import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { App } from './App'

let chat: () => Response

beforeEach(() => {
  sessionStorage.clear()
  window.location.hash = 'planner'
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('/health') ? Response.json({ status: 'ok' }) : chat()))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function send(message: string) {
  render(<App />)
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
  send('Japan, 300000 yen')
  expect(await screen.findByText('What day would you like the trip to start?')).toBeTruthy()
  const summary = within(screen.getByRole('complementary', { name: 'Persistent trip summary' }))
  expect(summary.getByText('JPY 300,000 total')).toBeTruthy()
  expect(composer().value).toBe('')
})

it('says how long to wait after a 429 and keeps the draft', async () => {
  chat = () => Response.json({ detail: 'Too many requests.' }, { status: 429, headers: { 'Retry-After': '30' } })
  send('Japan, 300000 yen')
  expect((await screen.findByRole('alert')).textContent).toContain('Please wait 30 seconds and try again.')
  expect(composer().value).toBe('Japan, 300000 yen')
})
