import clsx from 'clsx'
import type { Connection } from '@/lib/api'
import { formatAgo, formatTime } from '@/lib/format'
import { useNow } from '@/lib/freshness'

const LABELS: Record<Connection['status'], string> = {
  online: 'Connectée',
  syncing: 'Synchronisation',
  paused: 'En pause',
  error: 'Erreur de communication',
  unavailable: 'Voiture injoignable',
  stale: 'Données anciennes',
  not_configured: 'Compte MG à configurer',
}

const DOTS: Record<Connection['status'], string> = {
  online: 'bg-ok',
  syncing: 'bg-accent animate-pulse',
  paused: 'bg-muted',
  error: 'bg-danger',
  unavailable: 'bg-warn',
  stale: 'bg-warn',
  not_configured: 'bg-muted',
}

/** Date affichée : celle du relevé de la voiture, pas celle de la dernière requête. */
export function ConnectionStatus({ connection, lost }: { connection: Connection; lost: boolean }) {
  const { status, captured_at } = connection
  const now = useNow()
  return (
    <p role="status" className="flex min-w-0 items-center gap-3 pl-1 text-sm narrow:tight narrow:gap-2.5">
      <span aria-hidden className={clsx('size-2 shrink-0 rounded-full ring-4 ring-white/5', lost ? 'bg-muted' : DOTS[status])} />
      {/* Faute de place, l'ancienneté passe à la ligne. Son point séparateur est alors rogné à gauche. */}
      <span className="min-w-0 overflow-hidden leading-tight">
        <span className="-ml-3 flex flex-wrap">
          <span className="pl-3">{lost ? 'Serveur injoignable' : LABELS[status]}</span>
          {captured_at && (lost || status !== 'syncing') && (
            <span className="relative pl-3 whitespace-nowrap text-muted before:absolute before:left-1 before:content-['·']">
              {formatAgo(captured_at, now)}
            </span>
          )}
        </span>
      </span>
    </p>
  )
}

/** Explique une situation dégradée, et ce que valent les données affichées. */
export function connectionNotice({
  status,
  message,
  captured_at,
  paused_until,
}: Connection): string | null {
  const since = captured_at ? ` Dernier relevé ${formatAgo(captured_at)}.` : ''
  switch (status) {
    case 'error':
    case 'unavailable':
      return `${message ?? 'La synchronisation a échoué.'}${since}`
    case 'stale':
      return `La voiture n'a rien transmis récemment.${since} Actualisez pour la réveiller.`
    case 'paused':
      return `${message ?? 'La synchronisation est en pause.'}${paused_until ? ` Reprise vers ${formatTime(paused_until)}.` : ''}`
    case 'not_configured':
      return `Aucun compte MG n'est relié : ces données ne sont plus mises à jour.${since}`
    default:
      return null
  }
}
