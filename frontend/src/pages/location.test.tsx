import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Vehicle } from '@/lib/api'
import { LocationPage } from '@/pages/location'

const vehicle: Vehicle = {
  name: 'MG3 Hybrid+',
  model_year: null,
  series: null,
  color: null,
  vin_suffix: '000001',
  values: { latitude: 44.86, longitude: -0.55, position_at: '2026-12-19T12:30:00Z' },
  doors_observed_at: null,
  locked_observed_at: null,
  position_unconfirmed: false,
  range_outdated: false,
  commands: [],
}
let shown = vehicle

vi.mock('@/lib/queries', () => ({
  useDashboard: () => ({ data: { vehicle: shown }, error: null, refetch: () => {} }),
  useAppConfig: () => ({ data: { map_style_url: 'https://carte.test/style' } }),
}))
vi.mock('@/components/command-confirm', () => ({
  useConfirmedCommand: () => ({ run: () => {}, busy: false, sheet: null }),
}))
// Elle charge le service worker, absent ici.
vi.mock('@/components/unavailable', () => ({ Unavailable: () => null }))
vi.mock('@/components/location-map', () => ({ default: () => null }))

describe('position de la voiture', () => {
  afterEach(cleanup)

  it('ne dit rien de plus quand le GPS l’a mesurée', () => {
    shown = vehicle
    render(<LocationPage />)
    expect(screen.getByText(/^Relevée /)).toBeDefined()
    expect(screen.queryByText(/Non confirmée/)).toBeNull()
  })

  it.each([
    [{}, /Non confirmée : le GPS n'a pas été capté à l'arrivée.*avant le dernier trajet/],
    [{ engine_running: true }, 'Non confirmée : la voiture a roulé depuis.'],
  ])('signale celle d’avant le dernier trajet : %o', (values, text) => {
    shown = { ...vehicle, position_unconfirmed: true, values: { ...vehicle.values, ...values } }
    render(<LocationPage />)
    expect(screen.getByText(text)).toBeDefined()
  })
})
