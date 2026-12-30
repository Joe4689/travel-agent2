import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Hotel, TripSpec } from './api'
import { money } from './design'
import { Comparison, Hotels, noFilters } from './journey'
import { hotel, rome } from './testData'

afterEach(cleanup)

const plain: Hotel = { ...hotel, hotel_id: 'h2', name: 'Beta', address: null, recommendation_reason: null }

const onClearCompared = vi.fn(), onSearchAgain = vi.fn(), onRemove = vi.fn()

function Page({ hotels, compared = [], trip = rome, ...rest }: { hotels: Hotel[]; compared?: Hotel[]; trip?: TripSpec; searching?: boolean; error?: string }) {
  const [filters, setFilters] = useState(noFilters)
  return <Hotels trip={trip} hotels={hotels} status="confirmed" reply="The hotel provider timed out." compared={compared} filters={filters} onFilters={setFilters}
    onCompare={() => {}} onClearCompared={onClearCompared} onSelect={() => {}} onPreferences={() => {}} onAddDetails={() => {}} onSearchAgain={onSearchAgain} {...rest} />
}
function show(hotels: Hotel[], rest: Partial<Parameters<typeof Page>[0]> = {}) {
  render(<Page hotels={hotels} {...rest} />)
}

it('shows the address and the reason on the hotel they belong to', () => {
  show([hotel, plain])
  const [alpha, beta] = screen.getAllByRole('article').map(card => within(card))
  expect(alpha.getByText('Via Test 1')).toBeTruthy()
  expect(alpha.getByText('Colosseum (museum) — 0.4 km')).toBeTruthy()
  expect(beta.queryByText('Why it’s recommended')).toBeNull()
  expect(screen.getByRole('status').textContent).toContain('recommended by AI for your interests')
})

it('shows half stars, also in words', () => {
  show([{ ...hotel, stars: 4.5 }, plain])
  const [half, whole] = screen.getAllByRole('article').map(card => card.querySelector('.star-row')!)
  expect(half.textContent).toContain('4.5 stars hotel')
  expect(half.textContent).toContain('star_half')
  expect(whole.textContent).toContain('4 stars hotel')
  expect(whole.textContent).not.toContain('star_half')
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

it('says what a hotel search still needs, for any city and currency', () => {
  show([], { trip: { ...rome, region: null } })
  expect(screen.getByRole('button', { name: 'Add city' })).toBeTruthy()
  expect(document.body.textContent).not.toMatch(/New York|USD|nationality/)
  cleanup()
  show([])
  expect(document.querySelector('.still-needed')).toBeNull()
})

it('compares addresses and reasons', () => {
  render(<Comparison hotels={[hotel, plain]} trip={rome} onSelect={() => {}} onRemove={onRemove} />)
  expect(screen.getByRole('row', { name: /^Address Via Test 1 Unavailable$/ })).toBeTruthy()
  expect(screen.getByRole('row', { name: /recommended Colosseum \(museum\) — 0.4 km No specific match found$/ })).toBeTruthy()
})

describe('finding a stay', () => {
  const hotels: Hotel[] = [
    { ...hotel, name: 'Alpha', stay_total: '600.00', guest_score: '7.1', stars: 3 },
    { ...hotel, hotel_id: 'h2', name: 'Beta', stay_total: '400.5', guest_score: '9.2', stars: 4, address: 'Harbour Street' },
    { ...hotel, hotel_id: 'h3', name: 'Gamma', stay_total: '500', guest_score: null, stars: null },
  ]
  const names = () => screen.queryAllByRole('article').map(card => within(card).getByRole('heading', { level: 2 }).textContent)
  const pick = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

  it.each([
    ['price', ['Beta', 'Gamma', 'Alpha']], ['score', ['Beta', 'Alpha', 'Gamma']], ['stars', ['Beta', 'Alpha', 'Gamma']],
  ])('sorts by %s, with unknown values last', (sort, expected) => {
    show(hotels)
    pick('Sort by', sort)
    expect(names()).toEqual(expected)
  })

  it('searches names and addresses, and clears every filter but the order', () => {
    show(hotels)
    pick('Sort by', 'price')
    expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull()
    pick('Hotel name or address', ' harbour ')
    expect(names()).toEqual(['Beta'])
    expect(screen.getByRole('status').textContent).toContain('Showing 1 of 3 offers')
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(names()).toEqual(['Beta', 'Gamma', 'Alpha'])
    pick(/Maximum stay total/, '100')
    expect(screen.getByText('No stays match these filters')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(names()).toHaveLength(3)
  })

  it('keeps the comparison in reach', () => {
    show(hotels, { compared: hotels.slice(0, 1) })
    const bar = within(screen.getByRole('region', { name: 'Stays to compare' }))
    expect(bar.getByText('Choose one more')).toBeTruthy()
    fireEvent.click(bar.getByRole('button', { name: 'Clear' }))
    expect(onClearCompared).toHaveBeenCalled()
    cleanup()
    show(hotels, { compared: hotels.slice(0, 2) })
    expect(screen.getByRole('link', { name: /Compare selected \(2\)/ }).getAttribute('href')).toBe('#compare')
  })

  it('can remove a stay from the comparison', () => {
    render(<Comparison hotels={hotels.slice(0, 2)} trip={rome} onSelect={() => {}} onRemove={onRemove} />)
    fireEvent.click(screen.getByRole('button', { name: 'Remove Beta from the comparison' }))
    expect(onRemove).toHaveBeenCalledWith(hotels[1])
  })
})

describe('without offers', () => {
  it('can search again once the trip has every hotel detail', () => {
    show([])
    expect(screen.getByText('The hotel provider timed out.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Search again' }))
    expect(onSearchAgain).toHaveBeenCalled()
    cleanup()
    show([], { trip: { ...rome, guest_nationality: null } })
    expect(screen.queryByRole('button', { name: 'Search again' })).toBeNull()
  })

  it('shows that it is searching, and why a search failed', () => {
    show([], { searching: true })
    expect(screen.getByRole('status').textContent).toBe('Waiting for your concierge…')
    cleanup()
    show([], { error: 'Could not reach the travel planner.' })
    expect(screen.getByRole('alert').textContent).toBe('Could not reach the travel planner.')
  })
})

it.each([
  [789.6, 'GBP', 'GBP 789.60'], ['789.60', 'GBP', 'GBP 789.60'], ['600.00', 'GBP', 'GBP 600'], [300000, 'JPY', 'JPY 300,000'],
  ['12.345', 'KWD', 'KWD 12.345'], [5, null, '5'],
])('writes %s %s the same way everywhere', (amount, currency, text) => {
  expect(money(amount, currency)).toBe(text)
})
