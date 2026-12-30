import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { TripSummary } from '@/components/trip-row'
import type { Trip } from '@/lib/api'
import { formatTime } from '@/lib/format'

const trip: Trip = {
  id: 1,
  started_at: '2026-12-21T16:57:00Z',
  ended_at: '2026-12-21T17:00:00Z',
  start_unknown: false,
  distance_km: 25,
  start_odometer_km: 1585,
  end_odometer_km: 1610,
  fuel_start_pct: 60,
  fuel_end_pct: 57,
  refuelled: false,
  in_progress: false,
  consumption: null,
}
const start = formatTime(trip.started_at)
const end = formatTime(trip.ended_at)

describe('horaires d’un trajet', () => {
  afterEach(cleanup)

  it.each([
    [{}, `Entre ${start} et ${end}`],
    [{ in_progress: true }, `En cours, depuis ${start} environ`],
    [{ start_unknown: true }, `Arrivée à ${end}, départ inconnu`],
    [{ start_unknown: true, in_progress: true }, 'En cours, départ inconnu'],
  ])('%o', (change, text) => {
    render(<TripSummary trip={{ ...trip, ...change }} />)
    expect(screen.getByText(text)).toBeDefined()
  })
})
