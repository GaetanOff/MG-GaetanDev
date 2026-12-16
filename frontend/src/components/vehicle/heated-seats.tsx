import clsx from 'clsx'
import { type CSSProperties, useEffect, useRef } from 'react'
import { StatusBadge } from '@/components/status-badge'
import { type VehicleValues, isCommandActive } from '@/lib/api'
import { useCommandCenter } from '@/lib/command-center'

const HEAT = 'var(--color-heat)'

/** Résume les sièges qui chauffent. null : aucun, ou la voiture ne le dit pas. */
export function describeHeatedSeats({
  seat_heat_left: left,
  seat_heat_right: right,
}: Pick<VehicleValues, 'seat_heat_left' | 'seat_heat_right'>): string | null {
  if (left && right) return 'Sièges chauffants'
  if (left) return 'Siège conducteur'
  return right ? 'Siège passager' : null
}

function SeatIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden
    >
      <path d="M4.5 5a1.8 1.8 0 0 1 3.5-.6L10 13h7a2.5 2.5 0 0 1 0 5H8.9a2.5 2.5 0 0 1-2.4-1.9ZM8 21.5h9" />
      <path d="M13.5 3c-1.3 1.5 1.3 2.5 0 4.2-.5.6-.7 1-.6 1.6M18.5 3c-1.3 1.5 1.3 2.5 0 4.2-.5.6-.7 1-.6 1.6" />
    </svg>
  )
}

export function HeatedSeatsBadge({ values }: { values: VehicleValues }) {
  const text = describeHeatedSeats(values)
  if (!text) return null
  return (
    <StatusBadge tint={HEAT} icon={<SeatIcon className="breathe size-4" />}>
      {text}
      {text !== 'Sièges chauffants' && <span className="sr-only"> chauffant</span>}
    </StatusBadge>
  )
}

// D'un seul trait, de l'avant de l'assise jusqu'en haut du dossier : la chaleur monte.
const FILAMENT =
  'M30 130H90a5.5 5.5 0 0 0 0-11H38a13.5 13.5 0 0 1 0-27H82a6 6 0 0 0 0-12H40a6 6 0 0 1 0-12H79a6 6 0 0 0 0-12H43a6 6 0 0 1 0-12H74'

function SeatDrawing({ lit, pending }: { lit: boolean; pending: boolean }) {
  return (
    <svg viewBox="0 0 120 148" aria-hidden className="h-24 w-auto overflow-visible">
      <defs>
        <linearGradient id="cuir" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#4a525a" />
          <stop offset="1" stopColor="#262b30" />
        </linearGradient>
      </defs>
      <g className="stroke-[#59636c]" strokeWidth="1.25" fill="url(#cuir)">
        <path d="M52 24v14M68 24v14" strokeWidth="4" />
        <rect x="41" y="5" width="38" height="22" rx="9" />
        <path d="M37 33h46c8 0 12 5 13 13l5 43c1 9-4 14-12 14H31c-8 0-13-5-12-14l5-43c1-8 5-13 13-13Z" />
        <path d="M23 107h74c9 0 15 5 15 13v7c0 9-6 15-16 15H24c-10 0-16-6-16-15v-7c0-8 6-13 15-13Z" />
      </g>
      <path d={FILAMENT} fill="none" className="stroke-black/35" strokeWidth="3" strokeLinecap="round" />
      {pending && !lit && (
        <path d={FILAMENT} fill="none" stroke={HEAT} strokeWidth="3" strokeLinecap="round" className="seat-pending" />
      )}
      <g className={lit ? (pending ? 'seat-pending' : 'seat-glow') : undefined}>
        {/* Le halo est un second trait plus large : un flou saccaderait sur téléphone. */}
        {[11, 3].map((width) => (
          <path
            key={width}
            d={FILAMENT}
            pathLength={100}
            fill="none"
            stroke={width === 3 ? '#ffd2b8' : HEAT}
            strokeOpacity={width === 3 ? 1 : 0.32}
            strokeWidth={width}
            strokeLinecap="round"
            strokeDasharray="100 110"
            className={clsx('seat-filament', !lit && 'seat-cold')}
          />
        ))}
      </g>
    </svg>
  )
}

interface SeatProps {
  name: string
  label: string
  on: boolean | undefined
  pending: boolean
  disabled: boolean
  onChange: (on: boolean) => void
}

function Seat({ name, label, on, pending, disabled, onChange }: SeatProps) {
  const lit = on ?? false
  const button = useRef<HTMLButtonElement>(null)
  const pressed = useRef(false)
  // Le suivi de commande s'affiche en bas du téléphone : le siège touché doit rester visible.
  useEffect(() => {
    if (!pending || !pressed.current) return
    pressed.current = false
    button.current?.scrollIntoView({
      block: 'nearest',
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    })
  }, [pending])
  return (
    <button
      ref={button}
      type="button"
      role="switch"
      aria-checked={lit}
      aria-label={label}
      aria-busy={pending || undefined}
      disabled={disabled}
      onClick={() => {
        pressed.current = true
        onChange(!lit)
      }}
      style={{ '--teinte': HEAT } as CSSProperties}
      className={clsx(
        'tile flex min-w-0 scroll-mb-64 flex-col items-center px-3 pt-4 pb-3 disabled:cursor-default lg:scroll-mb-8',
        lit && 'seat-warm',
      )}
    >
      <SeatDrawing lit={lit} pending={pending} />
      <span className={clsx('mt-2.5 text-[0.9375rem] font-medium', disabled && !pending && 'text-muted')}>{name}</span>
      <span className={clsx('text-sm', lit || pending ? 'text-heat' : 'text-muted')}>
        {pending
          ? lit
            ? 'Extinction…'
            : 'Allumage…'
          : on === undefined
            ? 'État inconnu'
            : on
              ? 'Chauffe'
              : 'Éteint'}
      </span>
    </button>
  )
}

interface HeatedSeatsProps {
  values: VehicleValues
  disabled: boolean
  onChange: (seats: { left: boolean; right: boolean }) => void
}

/** Le filament ne s'allume pour de bon qu'une fois la voiture d'accord. */
export function HeatedSeats({ values, disabled, onChange }: HeatedSeatsProps) {
  const { command } = useCommandCenter()
  const left = values.seat_heat_left ?? false
  const right = values.seat_heat_right ?? false
  // Une commande règle les deux sièges : seul celui qui va changer est en attente.
  const wanted = command?.type === 'seat_heat' && isCommandActive(command) ? command.params : null
  return (
    <div className="grid grid-cols-2 gap-2.5">
      <Seat
        name="Conducteur"
        label="Siège conducteur chauffant"
        on={values.seat_heat_left}
        pending={wanted !== null && (wanted.left ?? false) !== left}
        disabled={disabled}
        onChange={(on) => onChange({ left: on, right })}
      />
      <Seat
        name="Passager"
        label="Siège passager chauffant"
        on={values.seat_heat_right}
        pending={wanted !== null && (wanted.right ?? false) !== right}
        disabled={disabled}
        onChange={(on) => onChange({ left, right: on })}
      />
    </div>
  )
}
