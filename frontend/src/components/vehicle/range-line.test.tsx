import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { RangeLine } from '@/components/vehicle/range-line'

describe('autonomie', () => {
  afterEach(cleanup)

  it.each([
    [false, "d'autonomie"],
    [true, "d'autonomie avant le dernier trajet"],
  ])('en retard : %s', (outdated, label) => {
    render(<RangeLine rangeKm={399} outdated={outdated} fuelPct={58} tankL={36} />)
    expect(screen.getByText('399')).toBeDefined()
    expect(screen.getByText(label)).toBeDefined()
  })
})
