import type { Hotel, TripSpec, User } from './api'

export const emptyTrip: TripSpec = {
  country: null, region: null, guest_nationality: null, start_date: null, num_days: null, budget_amount: null,
  accommodation_budget_amount: null, accommodation_budget_scope: 'total', budget_currency: null, budget_scope: 'total',
  party_size: null, hotel_stars: null, min_review_score: null, interests: [], from_memory: [], rooms: null,
}

export const rome: TripSpec = {
  ...emptyTrip, country: 'Italy', region: 'Rome', guest_nationality: 'EG', start_date: '2027-06-10', num_days: 4,
  budget_amount: 2000, accommodation_budget_amount: 450, accommodation_budget_scope: 'per_person', budget_currency: 'GBP',
  party_size: 4, interests: ['history'], rooms: [{ adults: 2, children_ages: [5] }, { adults: 1, children_ages: [] }],
}

export const hotel: Hotel = {
  hotel_id: 'h1', name: 'Alpha', stars: 4, guest_score: '8.7', stay_total: '600.00', currency: 'GBP', address: 'Via Test 1',
  latitude: 41.9, longitude: 12.5, offer_id: 'offer-1', recommendation_reason: 'Colosseum (museum) — 0.4 km',
}

export const user: User = { user_id: 'u1', full_name: 'Maya Test', email: 'maya@example.com' }
