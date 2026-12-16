import clsx from 'clsx'
import { motion } from 'motion/react'
import { formatInt } from '@/lib/format'

const LOW_FUEL_PCT = 12

interface RangeLineProps {
  rangeKm: number | undefined
  fuelPct: number | undefined
  tankL: number
}

/** La ligne de sol sous la voiture est la jauge : graduée en quarts, remplie au niveau réel. */
export function RangeLine({ rangeKm, fuelPct, tankL }: RangeLineProps) {
  const low = fuelPct !== undefined && fuelPct <= LOW_FUEL_PCT
  return (
    <section aria-label="Autonomie et carburant">
      <div className="flex items-end justify-between">
        <p>
          <span className="reading text-[4.25rem] leading-[0.82] font-light tracking-tight lg:text-[5.5rem]">
            {rangeKm === undefined ? '–' : formatInt(rangeKm)}
          </span>
          <span className="reading ml-2 text-lg text-muted">
            km<span className="narrow:sr-only"> d'autonomie</span>
          </span>
        </p>
        <p className="text-right">
          <span className={clsx('reading text-2xl', low && 'text-warn')}>
            {fuelPct === undefined ? '–' : fuelPct}
            <span className="ml-0.5 text-base text-muted">%</span>
          </span>
          {fuelPct !== undefined && (
            <span className="reading block text-sm text-muted">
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
        className="mt-5"
      >
        <div className="relative h-[3px] rounded-full bg-line">
          <motion.div
            className={clsx('h-full origin-left rounded-full', low ? 'bg-warn' : 'bg-accent')}
            style={{ width: `${fuelPct ?? 0}%` }}
            initial={{ scaleX: 0 }}
            animate={{ scaleX: 1 }}
            transition={{ duration: 0.9, delay: 0.25, ease: [0.22, 1, 0.36, 1] }}
          />
        </div>
        <div aria-hidden className="mt-1.5 flex justify-between">
          {[0, 1, 2, 3, 4].map((tick) => (
            <span
              key={tick}
              className={clsx('w-px bg-line', tick % 2 === 0 ? 'h-2.5' : 'h-1.5')}
            />
          ))}
        </div>
      </div>
      <div aria-hidden className="reading mt-1 flex justify-between text-xs text-muted">
        <span>Vide</span>
        <span>Plein</span>
      </div>
    </section>
  )
}
