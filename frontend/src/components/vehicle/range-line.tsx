import clsx from 'clsx'
import { formatInt } from '@/lib/format'

const LOW_FUEL_PCT = 12
const TICKS = 40

interface RangeLineProps {
  rangeKm: number | undefined
  /** MG donne encore l'autonomie d'avant le dernier trajet. */
  outdated: boolean
  fuelPct: number | undefined
  tankL: number
}

/** La jauge est graduée comme un instrument : un trait tous les 2,5 %, plus haut à chaque quart. */
export function RangeLine({ rangeKm, outdated, fuelPct, tankL }: RangeLineProps) {
  const low = fuelPct !== undefined && fuelPct <= LOW_FUEL_PCT
  const reached = fuelPct === undefined ? -1 : Math.round((fuelPct / 100) * TICKS)
  return (
    <section aria-label="Autonomie et carburant">
      <div className="flex items-end justify-between gap-4">
        <p>
          <span className="display text-[4.5rem] leading-[0.8] font-light lg:text-[5rem]">
            {rangeKm === undefined ? '–' : formatInt(rangeKm)}
          </span>
          <span className="ml-2 text-lg text-muted">km</span>
          <span className="mt-4 block text-sm text-muted">
            d'autonomie{outdated && ' avant le dernier trajet'}
          </span>
        </p>
        <p className="shrink-0 text-right">
          <span className={clsx('display text-[1.75rem] leading-none', low && 'text-warn')}>
            {fuelPct === undefined ? '–' : fuelPct}
            <span className="ml-1 text-base text-muted">%</span>
          </span>
          {fuelPct !== undefined && (
            <span className="mt-4 block text-sm text-muted">
              environ {formatInt((fuelPct * tankL) / 100)} L
            </span>
          )}
        </p>
      </div>
      <div
        role="meter"
        aria-label="Niveau de carburant"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={fuelPct}
        aria-valuetext={fuelPct === undefined ? 'inconnu' : `${fuelPct} %`}
        className="mt-6 flex h-7 items-end justify-between"
      >
        {Array.from({ length: TICKS + 1 }, (_, tick) => (
          <span
            key={tick}
            style={{ animationDelay: `${200 + tick * 16}ms` }}
            className={clsx(
              'w-[3px] origin-bottom rounded-full',
              tick % (TICKS / 4) === 0 ? 'h-full' : 'h-4.5',
              tick > reached ? 'bg-line' : low ? 'lit bg-warn' : 'lit bg-accent',
              tick === reached && !low && 'shadow-[0_0_12px_1px_rgb(221_226_230/0.7)]',
            )}
          />
        ))}
      </div>
      <div aria-hidden className="mt-2.5 flex justify-between text-xs text-muted">
        <span>Vide</span>
        <span>Plein</span>
      </div>
    </section>
  )
}
