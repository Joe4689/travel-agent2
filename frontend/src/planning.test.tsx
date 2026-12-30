import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { TripSpec } from './api'
import { currencyName, countryName } from './design'
import options from './options.json'
import { Confirmation, Planner } from './planning'
import { emptyTrip, rome } from './testData'
import type { TripChanges } from './tripNote'

const onSend = vi.fn<(message: string) => Promise<TripSpec | null>>()

function planner(trip: TripSpec) {
  return <Page trip={trip} />
}
function Page({ trip }: { trip: TripSpec }) {
  const [changes, setChanges] = useState<TripChanges>({})
  return <Planner trip={trip} changes={changes} onChanges={setChanges} status="collecting" turns={[]} canReview={false} pending={false} pendingMessage="" error="" lodging={false}
    composer={null} hotelCount={0} online onRetryConnection={() => {}} destinationContext={null} draft="" onDraft={() => {}} onSend={onSend} />
}

const form = () => within(document.querySelector<HTMLElement>('.details-form')!)
const fill = (label: string, value: string) => fireEvent.change(form().getByLabelText(label), { target: { value } })
const press = (name: string) => fireEvent.click(form().getByRole('button', { name }))
const value = (label: string) => form().getByLabelText<HTMLInputElement>(label).value

beforeEach(() => { onSend.mockReset() })
afterEach(cleanup)

describe('details form', () => {
  it('sends every new field in one message', async () => {
    onSend.mockResolvedValue(rome)
    render(planner(emptyTrip))
    document.querySelector('details')!.open = true
    fill('City or area', 'Rome')
    fill('Destination country', 'Italy')
    fill('Guest nationality', 'EG')
    press('Add room')
    press('Add child to room 1')
    fill('Room 1 child 1 age', '5')
    press('Add room')
    fill('Room 2 adults', '1')
    fill('Trip budget', '2000')
    fill('Budget currency', 'GBP')
    fill('Accommodation budget', '450')
    fill('Accommodation budget is', 'per_person')
    fireEvent.click(form().getByRole('checkbox', { name: 'history' }))
    expect(value('Travelers')).toBe('4')
    press('Send updates')
    expect(onSend).toHaveBeenCalledExactlyOnceWith('The destination is Rome, Italy. There are 4 travelers. Room 1: 2 adults and a child aged 5. ' +
      'Room 2: 1 adult. My nationality is EG. My trip budget is 2000 GBP in total. My accommodation budget is 450 GBP per person for the full stay. We love history.')
    expect(await form().findByText('All your updates were saved.')).toBeTruthy()
    expect(value('City or area')).toBe('')
  })

  it('keeps and names what the concierge did not save', async () => {
    onSend.mockResolvedValue({ ...rome, region: 'Paris' })
    render(planner(rome))
    fill('City or area', 'Paris')
    fill('Guest nationality', 'JP')
    press('Send updates')
    await waitFor(() => expect(form().getByRole('status').textContent).toMatch(/^Not saved yet: nationality\./))
    expect([value('City or area'), value('Guest nationality')]).toEqual(['', 'JP'])
  })

  it('keeps everything when sending fails', async () => {
    onSend.mockResolvedValue(null)
    render(planner(rome))
    fill('Duration in days', '6')
    press('Send updates')
    await waitFor(() => expect(onSend).toHaveBeenCalled())
    expect(value('Duration in days')).toBe('6')
  })

  it('does not send an unchanged form or a child without an age', () => {
    render(planner(rome))
    press('Send updates')
    expect(form().getByRole('status').textContent).toBe('Change at least one detail before sending.')
    press('Add child to room 2')
    press('Send updates')
    expect(form().getByLabelText<HTMLInputElement>('Room 2 child 1 age').validity.valid).toBe(false)
    expect(onSend).not.toHaveBeenCalled()
  })

  it('starts from the saved rooms and interests, and can remove them', () => {
    onSend.mockResolvedValue(null)
    render(planner(rome))
    expect([value('Room 1 adults'), value('Room 1 child 1 age'), value('Room 2 adults')]).toEqual(['2', '5', '1'])
    press('Remove child 1 from room 1')
    press('Remove room 2')
    fireEvent.click(form().getByRole('checkbox', { name: 'history' }))
    press('Send updates')
    expect(onSend).toHaveBeenCalledWith('There are 2 travelers. Room 1: 2 adults. We are not interested in history.')
  })

  it('offers every currency and nationality of the backend by name', () => {
    render(planner(emptyTrip))
    const values = (label: string) => Array.from(form().getByLabelText<HTMLSelectElement>(label).options, option => option.value).filter(Boolean)
    expect(values('Budget currency')).toEqual(options.currencies)
    expect(values('Guest nationality').sort()).toEqual(options.nationalities)
    expect([currencyName('JPY'), countryName('EG')]).toEqual(['Japanese Yen', 'Egypt'])
  })

  it('warns that a new currency clears the amounts', () => {
    render(planner(rome))
    fill('Budget currency', 'JPY')
    expect(form().getByText(/Enter your budgets again in JPY/)).toBeTruthy()
  })
})

describe('trip summaries', () => {
  it.each([
    ['planner', () => { render(planner(rome)); return within(screen.getByRole('complementary')) }],
    ['confirmation', () => {
      render(<Confirmation trip={rome} status="collecting" canReview pending={false} error="" onConfirm={() => {}} />)
      return within(document.querySelector<HTMLElement>('.confirmation')!)
    }],
  ])('shows the hotel details on the %s page', (_, show) => {
    const page = show()
    expect(page.getAllByText('Rome, Italy').length).toBeGreaterThan(0)
    for (const text of ['Room 1: 2 adults, child aged 5', 'Room 2: 1 adult', 'Egypt', 'history', /^GBP 450 per person/]) expect(page.getByText(text)).toBeTruthy()
  })

  it('leaves out what is not known yet', () => {
    render(planner(emptyTrip))
    const summary = within(screen.getByRole('complementary'))
    for (const label of ['Hotel rooms', 'Guest nationality', 'Accommodation budget']) expect(summary.queryByText(label)).toBeNull()
  })
})
