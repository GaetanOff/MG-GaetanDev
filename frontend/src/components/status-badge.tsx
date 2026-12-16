import type { ReactNode } from 'react'

interface StatusBadgeProps {
  icon: ReactNode
  tint: string
  children: ReactNode
}

/** Annonce discrète de ce qui tourne dans la voiture, à sa couleur. */
export function StatusBadge({ icon, tint, children }: StatusBadgeProps) {
  return (
    <p
      style={{ color: tint }}
      className="fade-in flex w-fit items-center gap-1.5 rounded-full bg-current/12 py-1.5 pr-3 pl-2.5 text-sm font-medium"
    >
      {icon}
      <span>{children}</span>
    </p>
  )
}
