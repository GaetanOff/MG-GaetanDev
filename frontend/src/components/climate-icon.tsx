import clsx from 'clsx'
import { Fan, Flame, Snowflake, Thermometer } from 'lucide-react'
import type { ComponentType } from 'react'
import { StatusBadge } from '@/components/status-badge'
import { type ClimateEffect, EFFECTS } from '@/lib/climate'

function Defrost({ className }: { className?: string }) {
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
      <path d="M2.5 9C8 4.5 16 4.5 21.5 9L19 16c-4.5-2.5-9.5-2.5-14 0ZM8 11v8M12 10.5V20M16 11v8" />
    </svg>
  )
}

const ICONS: Record<ClimateEffect, ComponentType<{ className?: string }>> = {
  heat: Flame,
  cool: Snowflake,
  fan: Fan,
  defrost: Defrost,
  on: Thermometer,
}

const MOTION: Record<ClimateEffect, string> = {
  heat: 'flicker',
  cool: 'animate-[spin_9s_linear_infinite]',
  fan: 'animate-[spin_1.4s_linear_infinite]',
  defrost: 'breathe',
  on: 'breathe',
}

interface ClimateIconProps {
  effect: ClimateEffect
  /** L'icône bouge tant que la voiture dit que ça tourne. */
  running?: boolean
  className?: string
}

export function ClimateIcon({ effect, running, className }: ClimateIconProps) {
  const Icon = ICONS[effect]
  return <Icon className={clsx(className, running && MOTION[effect])} aria-hidden />
}

export function ClimateBadge({ effect }: { effect: ClimateEffect }) {
  return (
    <StatusBadge
      tint={EFFECTS[effect].tint}
      icon={<ClimateIcon effect={effect} running className="size-4" />}
    >
      {EFFECTS[effect].badge}
    </StatusBadge>
  )
}
