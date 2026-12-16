import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'

interface MessageProps {
  title: string
  children?: ReactNode
  action?: ReactNode
}

/** Écran vide ou en erreur : ce qui se passe, puis quoi faire. */
export function Message({ title, children, action }: MessageProps) {
  return (
    <div className="max-w-md py-10">
      <h2 className="text-lg font-medium">{title}</h2>
      {children && <p className="mt-1.5 text-muted">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function LoadError({ error, onRetry }: { error: Error; onRetry: () => void }) {
  if (error instanceof ApiError && error.code === 'no_vehicle') {
    return (
      <Message title="Pas encore de données">
        Cette page se remplira après la première synchronisation de votre voiture.
      </Message>
    )
  }
  return (
    <div role="alert">
      <Message
        title="Impossible de charger cette page"
        action={<Button onClick={onRetry}>Réessayer</Button>}
      >
        {error.message}
      </Message>
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={`skeleton ${className ?? ''}`} aria-hidden />
}

export function PageTitle({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 pt-3 pb-7 lg:pt-10">
      <h1 className="text-[2rem] leading-tight font-medium tracking-tight">{children}</h1>
      {aside}
    </div>
  )
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h2 className="text-lg font-medium">{children}</h2>
}
