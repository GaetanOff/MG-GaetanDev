import clsx from 'clsx'
import type { VehicleValues } from '@/lib/api'
import { formatTenth } from '@/lib/format'

const LOW_TYRE_BAR = 2

const OPENINGS = [
  ['door_driver', 'porte conducteur'],
  ['door_passenger', 'porte passager'],
  ['door_rear_left', 'porte arrière gauche'],
  ['door_rear_right', 'porte arrière droite'],
  ['boot', 'coffre'],
  ['bonnet', 'capot'],
  ['window_driver', 'vitre conducteur'],
  ['window_passenger', 'vitre passager'],
  ['window_rear_left', 'vitre arrière gauche'],
  ['window_rear_right', 'vitre arrière droite'],
] as const satisfies readonly (readonly [keyof VehicleValues, string])[]

const isMasculine = (label: string) => label === 'coffre' || label === 'capot'

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** Résume les ouvertures sans jamais affirmer ce que la voiture ne dit pas. */
export function describeOpenings(values: VehicleValues): { text: string; open: boolean } {
  const known = OPENINGS.filter(([key]) => values[key] !== undefined)
  if (known.length === 0) return { text: 'État des portes inconnu', open: false }
  const open = known.filter(([key]) => values[key] === true).map(([, label]) => label)
  if (open.length === 0) {
    const hasDoors = values.door_driver !== undefined
    return { text: hasDoors ? 'Portes et coffre fermés' : 'Rien de signalé ouvert', open: false }
  }
  if (open.length === 1) {
    const [label = ''] = open
    return { text: `${capitalize(label)} ${isMasculine(label) ? 'ouvert' : 'ouverte'}`, open: true }
  }
  const ending = open.some(isMasculine) ? 'ouverts' : 'ouvertes'
  const list = `${open.slice(0, -1).join(', ')} et ${open.at(-1)}`
  return { text: `${capitalize(list)} ${ending}`, open: true }
}

interface DoorProps {
  open: boolean | undefined
  x: number
  y: number
  length: number
  side: 'left' | 'right'
}

/** Charnière à l'avant : la porte pivote vers l'extérieur. */
function Door({ open, x, y, length, side }: DoorProps) {
  return (
    <line
      x1={x}
      y1={y}
      x2={x}
      y2={y + length}
      strokeWidth={open ? 5 : 3.5}
      strokeLinecap="round"
      className={clsx(
        'transition-[rotate,stroke] duration-500 ease-out-soft',
        open ? 'stroke-warn' : open === undefined ? 'stroke-line' : 'stroke-muted',
      )}
      style={{
        transformBox: 'view-box',
        transformOrigin: `${x}px ${y}px`,
        rotate: open ? (side === 'left' ? '42deg' : '-42deg') : '0deg',
      }}
    />
  )
}

function Tyre({ label, bar, className }: { label: string; bar?: number; className?: string }) {
  const low = bar !== undefined && bar < LOW_TYRE_BAR
  return (
    <div className={className}>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className={clsx('display mt-0.5 text-2xl', low && 'text-warn')}>
        {bar === undefined ? '–' : formatTenth(bar)}
        <span className="ml-1 text-sm tracking-normal text-muted">bar</span>
      </dd>
    </div>
  )
}

/** Siège avant vu à travers le toit, seulement quand il chauffe. */
function WarmSeat({ x }: { x: number }) {
  return (
    <g className="seat-glow fill-heat">
      <rect x={x - 17} y="186" width="34" height="44" rx="13" fillOpacity="0.2" />
      <rect x={x - 11} y="193" width="22" height="20" rx="6" fillOpacity="0.75" />
      <rect x={x - 11} y="215" width="22" height="8" rx="4" />
    </g>
  )
}

/** Vue de dessus, avant en haut : portes, coffre, vitre conducteur et pneus. */
export function BodyMap({ values }: { values: VehicleValues }) {
  const windowOpen = values.window_driver
  return (
    <div className="grid grid-cols-[1fr_auto_1fr] items-stretch justify-center gap-x-4 sm:gap-x-8">
      <dl className="flex flex-col justify-between py-9 text-right">
        <Tyre label="Avant gauche" bar={values.tyre_front_left_bar} />
        <Tyre label="Arrière gauche" bar={values.tyre_rear_left_bar} />
      </dl>
      <svg viewBox="0 0 200 372" className="h-68 w-auto" role="img" aria-label={describeOpenings(values).text}>
        <defs>
          <linearGradient id="caisse">
            <stop offset="0" stopColor="#1c2024" />
            <stop offset="0.5" stopColor="#3a4148" />
            <stop offset="1" stopColor="#1c2024" />
          </linearGradient>
          <linearGradient id="toit">
            <stop offset="0" stopColor="#272c31" />
            <stop offset="0.5" stopColor="#4a525a" />
            <stop offset="1" stopColor="#272c31" />
          </linearGradient>
        </defs>
        <g className="fill-[#30363c]">
          <rect x="33" y="74" width="13" height="44" rx="5" />
          <rect x="154" y="74" width="13" height="44" rx="5" />
          <rect x="33" y="258" width="13" height="44" rx="5" />
          <rect x="154" y="258" width="13" height="44" rx="5" />
        </g>
        <path
          d="M100 34c30 0 46 7 51 26 5 20 6 42 6 66l1 144c0 30-3 50-10 60-9 9-29 11-48 11s-39-2-48-11c-7-10-10-30-10-60l1-144c0-24 1-46 6-66 5-19 21-26 51-26Z"
          className="fill-[url(#caisse)] stroke-[#565f68]"
          strokeWidth="1.25"
        />
        <g className="fill-bg stroke-[#454d55]" strokeWidth="1">
          <path d="M57 140c16-15 70-15 86 0l-10 30c-16-6-50-6-66 0Z" />
          <path d="M67 288c16 6 50 6 66 0l8 20c-14 10-68 10-82 0Z" />
        </g>
        <path d="M67 176c16-5 50-5 66 0v106c-16 5-50 5-66 0Z" className="fill-[url(#toit)]" />
        {values.seat_heat_left && <WarmSeat x={84} />}
        {values.seat_heat_right && <WarmSeat x={116} />}
        <path
          d="M57 58c4-8 9-12 16-14M143 58c-4-8-9-12-16-14"
          className="fill-none stroke-accent"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
        <path
          d="M66 52c8-5 20-7 34-7s26 2 34 7M56 130c14-14 74-14 88 0"
          className="fill-none stroke-[#565f68]"
          strokeWidth="1"
        />
        <path d="M43 142l-13 7c-3 2-2 6 1 6l12-1ZM157 142l13 7c3 2 2 6-1 6l-12-1Z" className="fill-[#30363c]" />
        <Door open={values.door_driver} x={44} y={154} length={62} side="left" />
        <Door open={values.door_rear_left} x={43.5} y={224} length={52} side="left" />
        <Door open={values.door_passenger} x={156} y={154} length={62} side="right" />
        <Door open={values.door_rear_right} x={156.5} y={224} length={52} side="right" />
        {windowOpen !== undefined && (
          <path
            d="M58 160l5 18v40h-7Z"
            className={clsx(windowOpen ? 'fill-warn' : 'fill-bg stroke-line')}
          />
        )}
        <line
          x1="66"
          x2="134"
          y1="336"
          y2="336"
          strokeWidth={values.boot ? 5 : 3.5}
          strokeLinecap="round"
          className={clsx(
            'transition-[translate,stroke] duration-500 ease-out-soft',
            values.boot ? 'stroke-warn' : values.boot === undefined ? 'stroke-line' : 'stroke-muted',
          )}
          style={{ translate: values.boot ? '0 20px' : '0 0' }}
        />
      </svg>
      <dl className="flex flex-col justify-between py-9">
        <Tyre label="Avant droit" bar={values.tyre_front_right_bar} />
        <Tyre label="Arrière droit" bar={values.tyre_rear_right_bar} />
      </dl>
    </div>
  )
}
