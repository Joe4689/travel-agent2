import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { Hotel } from './api'
import { Comparison, Hotels } from './journey'
import { hotel, rome } from './testData'

afterEach(cleanup)

const plain: Hotel = { ...hotel, hotel_id: 'h2', name: 'Beta', address: null, recommendation_reason: null }

function show(hotels: Hotel[]) {
  render(<Hotels trip={rome} hotels={hotels} status="confirmed" compared={[]} onCompare={() => {}} onSelect={() => {}} onPreferences={() => {}} />)
}

it('shows the address and the reason on the hotel they belong to', () => {
  show([hotel, plain])
  const [alpha, beta] = screen.getAllByRole('article').map(card => within(card))
  expect(alpha.getByText('Via Test 1')).toBeTruthy()
  expect(alpha.getByText('Colosseum (museum) — 0.4 km')).toBeTruthy()
  expect(beta.queryByText('Why it’s recommended')).toBeNull()
  expect(screen.getByRole('status').textContent).toContain('recommended by AI for your interests')
})

it('only claims an AI ranking when there was one', () => {
  show([plain])
  expect(screen.getByRole('status').textContent).toContain('ranked by guest score')
  expect(screen.queryByText(/by AI/)).toBeNull()
})

it('copes with offers saved before these fields existed', () => {
  const { address, recommendation_reason, ...old } = hotel
  show([old as Hotel])
  expect(screen.getByRole('heading', { name: 'Alpha' })).toBeTruthy()
})

it('says what a hotel search needs, for any city and currency', () => {
  show([])
  expect(screen.getByText(/^Hotel search needs a city, your nationality/)).toBeTruthy()
  expect(document.body.textContent).not.toMatch(/New York|USD/)
})

it('compares addresses and reasons', () => {
  render(<Comparison hotels={[hotel, plain]} trip={rome} onSelect={() => {}} />)
  expect(screen.getByRole('row', { name: /^Address Via Test 1 Unavailable$/ })).toBeTruthy()
  expect(screen.getByRole('row', { name: /recommended Colosseum \(museum\) — 0.4 km No specific match found$/ })).toBeTruthy()
})
