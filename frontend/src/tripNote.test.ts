import { describe, expect, it } from 'vitest'
import cases from '../../tests/golden/form_messages.json'
import type { TripSpec } from './api'
import { emptyTrip, rome } from './testData'
import { hasUnsentDetails } from './planning'
import { carryInterests, draftRooms, guestCount, noteProblem, tripNote, tripParts, unsavedChanges, type TripChanges } from './tripNote'

const note = (changes: TripChanges, trip = emptyTrip) => tripNote(tripParts(changes, trip))

// tests/test_form_messages.py checks that the backend saves every value of these messages.
describe('messages the backend is known to understand', () => {
  it.each(cases)('$name', ({ trip, changes, message, saved }) => {
    const before = { ...emptyTrip, ...trip } as TripSpec
    const filled = changes as TripChanges
    expect(note(filled, before)).toBe(message)
    expect(noteProblem(filled, before)).toBe('')
    const parts = tripParts(filled, before)
    expect(unsavedChanges(parts, filled, { ...before, ...saved } as TripSpec)).toEqual({ labels: [], kept: {} })
  })
})

describe('trip note', () => {
  it('leaves out what was not changed', () => {
    expect(note({ city: ' ', days: '', rooms: draftRooms(rome), interests: ['history'], lodgingScope: 'per_person' }, rome)).toBe('')
    expect(noteProblem({}, rome)).toBe('Change at least one detail before sending.')
  })

  it('writes a country, a single day and a single traveler', () => {
    expect(note({ country: 'Japan', days: '1', travelers: '1' })).toBe('The destination country is Japan. The trip is 1 day. There is 1 traveler.')
  })

  it('keeps the known currency and a per-person trip budget', () => {
    expect(note({ budget: '1500.50' }, { ...rome, budget_scope: 'per_person' })).toBe('My trip budget is 1500.5 GBP per person.')
  })

  it('never carries an old amount into a new currency', () => {
    expect(note({ currency: 'JPY', lodgingScope: 'total' }, rome)).toBe('Change my budget currency to JPY.')
  })

  it('asks for an amount with "per person" instead of dropping the choice', () => {
    const changes: TripChanges = { city: 'Rome', lodgingScope: 'per_person' }
    expect(noteProblem(changes, emptyTrip)).toBe('Enter an accommodation budget too, so that “Per person” has an amount.')
    expect(noteProblem({ ...changes, lodging: '900' }, emptyTrip)).toBe('')
    expect(noteProblem({ city: 'Rome', lodgingScope: 'total' }, emptyTrip)).toBe('')
  })

  it('knows when the chat already saved what the form holds', () => {
    expect(hasUnsentDetails({ city: 'rome', country: 'Italy', days: '4' }, rome)).toBe(false)
    expect(hasUnsentDetails({ city: 'Rome', days: '5' }, rome)).toBe(true)
  })

  it('carries interests over from the chat', () => {
    expect(carryInterests({ interests: ['food'] }, [], ['history'])).toEqual({ interests: ['history', 'food'] })
    expect(carryInterests({ interests: ['food', 'history'] }, ['history'], [])).toEqual({ interests: ['food'] })
    expect(carryInterests({ days: '4' }, [], ['history'])).toEqual({ days: '4' })
  })

  it('counts adults and children as travelers', () => {
    expect(guestCount([{ adults: '2', ages: ['5', '9'] }, { adults: '1', ages: [] }])).toBe(5)
  })

  it('refuses a message the agent would misread or that is too long', () => {
    const perPerson = { ...rome, budget_scope: 'per_person' as const }
    expect(noteProblem({ budget: '1000', lodging: '1000', lodgingScope: 'total' }, perPerson)).toMatch(/one at a time/)
    expect(noteProblem({ budget: '1000', lodging: '1000', lodgingScope: 'per_person' }, perPerson)).toBe('')
    const rooms = Array.from({ length: 60 }, () => ({ adults: '2', ages: ['5'] }))
    expect(noteProblem({ rooms }, rome)).toMatch(/too much for one message/)
  })
})

describe('unsaved changes', () => {
  it('names and keeps only what the agent missed', () => {
    const changes: TripChanges = { city: 'Paris', country: 'France', nationality: 'JP', lodging: '700', currency: 'EUR', budget: '3000' }
    const parts = tripParts(changes, rome)
    const after = { ...rome, region: 'Paris', country: 'France', budget_amount: 3000, budget_currency: 'EUR', accommodation_budget_amount: null }
    expect(unsavedChanges(parts, changes, after)).toEqual({
      labels: ['nationality', 'accommodation budget'], kept: { nationality: 'JP', lodging: '700', currency: 'EUR' },
    })
  })

  it('accepts names the backend rewrites, and rooms in any order', () => {
    const uk: TripChanges = { country: 'UK' }
    expect(unsavedChanges(tripParts(uk, rome), uk, { ...rome, country: 'United Kingdom' }).labels).toEqual([])
    const changes: TripChanges = { rooms: [{ adults: '1', ages: [] }, { adults: '2', ages: ['9', '5'] }] }
    const after = { ...rome, party_size: 5, rooms: [{ adults: 2, children_ages: [5, 9] }, { adults: 1, children_ages: [] }] }
    expect(unsavedChanges(tripParts(changes, rome), changes, after).labels).toEqual([])
  })

  it('keeps the rooms when only their traveler count was missed', () => {
    const changes: TripChanges = { rooms: [{ adults: '2', ages: [] }] }
    const after = { ...rome, rooms: [{ adults: 2, children_ages: [] }] }
    const { labels, kept } = unsavedChanges(tripParts(changes, rome), changes, after)
    expect(labels).toEqual(['travelers'])
    expect(note(kept, after)).toBe('There are 2 travelers.')
  })
})
