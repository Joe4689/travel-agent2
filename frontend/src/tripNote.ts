import type { TripSpec } from './api'

export const interestOptions = ['history', 'food', 'nature', 'shopping', 'adventure', 'beaches'] as const
export type Interest = (typeof interestOptions)[number]
export type RoomDraft = { adults: string; ages: string[] }

/** What the traveler filled in; anything missing or blank stays as it is. */
export interface TripChanges {
  city?: string
  country?: string
  nationality?: string // ISO country code
  start?: string
  days?: string
  travelers?: string
  rooms?: RoomDraft[]
  budget?: string
  currency?: string
  lodging?: string
  lodgingScope?: TripSpec['accommodation_budget_scope']
  interests?: Interest[]
}

type Part = { label: string; keys: Array<keyof TripChanges>; text: string; saved: (trip: TripSpec) => boolean }

const same = (a: string | null | undefined, b: string | null | undefined) => (a ?? '').trim().toLowerCase() === (b ?? '').trim().toLowerCase()
const list = (items: Array<string | number>) => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1)
const roomsKey = (rooms: Array<{ adults: number; children_ages: number[] }>) =>
  rooms.map(room => room.adults + ':' + [...room.children_ages].sort((a, b) => a - b)).sort().join('|')

export function draftRooms(trip: TripSpec): RoomDraft[] {
  return (trip.rooms ?? []).map(room => ({ adults: String(room.adults), ages: room.children_ages.map(String) }))
}

export function guestCount(rooms: RoomDraft[]) {
  return rooms.reduce((total, room) => total + Number(room.adults) + room.ages.length, 0)
}

/**
 * The backend has no form endpoint: the agent reads these sentences like any chat message, and
 * drops a value when agents/grounding.py can't find it in the text. So the wording matters.
 * tests/golden/form_messages.json holds examples that both test suites check.
 */
export function tripParts(changes: TripChanges, trip: TripSpec): Part[] {
  const parts: Part[] = []
  const city = changes.city?.trim()
  const country = changes.country?.trim()
  // the backend rewrites names ("UK" becomes "United Kingdom"), so any change counts as saved
  const countrySaved = (after: TripSpec) => !country || same(after.country, country) || !same(after.country, trip.country)
  if (city || country) parts.push({
    label: 'destination', keys: ['city', 'country'],
    text: city && country ? 'The destination is ' + city + ', ' + country : city ? 'The destination city is ' + city : 'The destination country is ' + country,
    saved: after => (!city || same(after.region, city)) && countrySaved(after),
  })

  if (changes.start) {
    const date = new Intl.DateTimeFormat('en-US', { dateStyle: 'long', timeZone: 'UTC' }).format(new Date(changes.start + 'T00:00:00Z'))
    parts.push({ label: 'start date', keys: ['start'], text: 'The trip starts on ' + date, saved: after => after.start_date === changes.start })
  }
  const days = Number(changes.days)
  if (days) parts.push({ label: 'duration', keys: ['days'], text: 'The trip is ' + days + ' day' + (days === 1 ? '' : 's'), saved: after => after.num_days === days })

  const rooms = changes.rooms?.map(room => ({ adults: Number(room.adults), children_ages: room.ages.map(Number) }))
  const roomsChanged = !!rooms?.length && roomsKey(rooms) !== roomsKey(trip.rooms ?? [])
  const travelers = changes.rooms?.length ? guestCount(changes.rooms) : Number(changes.travelers)
  if (travelers && travelers !== trip.party_size) parts.push({
    label: 'travelers', keys: ['travelers', 'rooms'], text: travelers === 1 ? 'There is 1 traveler' : 'There are ' + travelers + ' travelers',
    saved: after => after.party_size === travelers,
  })
  if (rooms && roomsChanged) parts.push({
    label: 'hotel rooms', keys: ['rooms'],
    // Numbered rooms, and children only where there are some: "no children" makes the agent ask for ages.
    text: rooms.map(({ adults, children_ages: ages }, index) => 'Room ' + (index + 1) + ': ' + adults + ' adult' + (adults === 1 ? '' : 's') +
      (ages.length ? (ages.length === 1 ? ' and a child aged ' : ' and children aged ') + list(ages) : '')).join('. '),
    saved: after => roomsKey(after.rooms ?? []) === roomsKey(rooms),
  })

  // The code, because names such as "Bosnia and Herzegovina" are cut off at "and".
  if (changes.nationality) parts.push({
    label: 'nationality', keys: ['nationality'], text: 'My nationality is ' + changes.nationality,
    saved: after => after.guest_nationality === changes.nationality,
  })

  const currency = changes.currency || trip.budget_currency
  const inCurrency = currency ? ' ' + currency : ''
  const currencySaved = (after: TripSpec) => !currency || after.budget_currency === currency
  const budget = Number(changes.budget)
  // String(Number()) because the agent looks for the parsed number's own spelling.
  if (budget) parts.push({
    label: 'trip budget', keys: ['budget', 'currency'],
    text: 'My trip budget is ' + budget + inCurrency + (trip.budget_scope === 'per_person' ? ' per person' : ' in total'),
    saved: after => after.budget_amount === budget && currencySaved(after),
  })
  const scope = changes.lodgingScope ?? trip.accommodation_budget_scope
  // a new scope alone repeats the saved amount, unless that was in another currency
  const rescoped = scope !== trip.accommodation_budget_scope && currency === trip.budget_currency ? trip.accommodation_budget_amount : null
  const lodging = Number(changes.lodging) || rescoped || 0
  // Never "in total" here: that would also turn a per-person trip budget into a total.
  if (lodging) parts.push({
    label: 'accommodation budget', keys: ['lodging', 'lodgingScope', 'currency'],
    text: 'My accommodation budget is ' + lodging + inCurrency + (scope === 'per_person' ? ' per person' : '') + ' for the full stay',
    saved: after => after.accommodation_budget_amount === lodging && after.accommodation_budget_scope === scope && currencySaved(after),
  })

  if (changes.interests) {
    const chosen = changes.interests
    const added = chosen.filter(interest => !trip.interests.includes(interest))
    const removed = trip.interests.filter(interest => !chosen.includes(interest))
    const text = [added.length && 'We love ' + list(added), removed.length && 'We are not interested in ' + list(removed)].filter(Boolean).join('. ')
    if (text) parts.push({
      label: 'interests', keys: ['interests'], text,
      saved: after => added.every(interest => after.interests.includes(interest)) && !removed.some(interest => after.interests.includes(interest)),
    })
  }

  if (changes.currency && !budget && !lodging) parts.push({
    label: 'currency', keys: ['currency'],
    text: (parts.length ? 'My budget currency is ' : 'Change my budget currency to ') + changes.currency,
    saved: currencySaved,
  })
  return parts
}

export function tripNote(parts: Part[]) {
  return parts.map(part => part.text + '.').join(' ')
}

/** The interests as chosen in the form, with those that the chat added or removed in the meantime. */
export function carryInterests(changes: TripChanges, before: string[], after: string[]): TripChanges {
  const { interests } = changes
  if (!interests) return changes
  return { ...changes, interests: interestOptions.filter(item => (before.includes(item) === after.includes(item) ? interests : after).includes(item)) }
}

/** Why this can't be sent as one message, or an empty string. */
export function noteProblem(changes: TripChanges, trip: TripSpec) {
  const parts = tripParts(changes, trip)
  if (!parts.length) return 'Change at least one detail before sending.'
  if (tripNote(parts).length > 1000) return 'That is too much for one message. Please send fewer details at a time.'
  const scope = changes.lodgingScope ?? trip.accommodation_budget_scope
  if (scope !== trip.accommodation_budget_scope && !parts.some(part => part.keys.includes('lodgingScope'))) {
    return 'Enter an accommodation budget too, so that “' + (scope === 'per_person' ? 'Per person' : 'Total for everyone') + '” has an amount.'
  }
  // the agent finds "per person" by the amount, so it can't tell two equal amounts apart
  if (Number(changes.budget) && Number(changes.budget) === Number(changes.lodging) && (scope === 'per_person') !== (trip.budget_scope === 'per_person')) {
    return 'Your trip and accommodation budgets are the same amount, but only one is per person. Please send them one at a time.'
  }
  return ''
}

/** The changes the agent didn't save, so the traveler can send them again. */
export function unsavedChanges(parts: Part[], changes: TripChanges, after: TripSpec) {
  const missed = parts.filter(part => !part.saved(after))
  const keys = new Set(missed.flatMap(part => part.keys))
  const kept = Object.fromEntries(Object.entries(changes).filter(([key]) => keys.has(key as keyof TripChanges))) as TripChanges
  return { labels: missed.map(part => part.label), kept }
}
