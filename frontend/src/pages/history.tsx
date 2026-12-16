import clsx from 'clsx'
import {
  Bell,
  Fuel,
  KeyRound,
  LockOpen,
  type LucideIcon,
  Power,
  Route,
  Siren,
  TriangleAlert,
} from 'lucide-react'
import { useState } from 'react'
import { TripSummary } from '@/components/trip-row'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { LoadError, Message, PageTitle, Skeleton } from '@/components/ui/states'
import type { JournalEntry, JournalKind } from '@/lib/api'
import { STATUS_LABELS, commandLabel, statusTone } from '@/lib/commands'
import { formatDay, formatTime } from '@/lib/format'
import { useJournal } from '@/lib/queries'

type Filter = 'all' | JournalKind

const FILTERS = [
  { value: 'all', label: 'Tout' },
  { value: 'trip', label: 'Trajets' },
  { value: 'command', label: 'Commandes' },
  { value: 'event', label: 'Alertes' },
] as const satisfies readonly { value: Filter; label: string }[]

const EVENT_ICONS: Record<string, LucideIcon> = {
  refuel: Fuel,
  unlocked: LockOpen,
  sync_error: TriangleAlert,
  alarm: Siren,
  vehicle_start: Power,
}

const TONES = { ok: 'text-ok', warn: 'text-warn', danger: 'text-danger', neutral: 'text-muted' }

function groupByDay(entries: JournalEntry[]): [string, JournalEntry[]][] {
  const groups = new Map<string, JournalEntry[]>()
  for (const entry of entries) {
    const day = formatDay(entry.at)
    groups.set(day, [...(groups.get(day) ?? []), entry])
  }
  return [...groups]
}

export function HistoryPage() {
  const [filter, setFilter] = useState<Filter>('all')
  const { data, error, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } = useJournal(
    filter === 'all' ? null : filter,
  )
  const entries = data?.pages.flat() ?? []

  return (
    <>
      <PageTitle
        aside={<Segmented label="Afficher" value={filter} options={FILTERS} onChange={setFilter} />}
      >
        Historique
      </PageTitle>
      {error && !data ? (
        <LoadError error={error} onRetry={() => refetch()} />
      ) : !data ? (
        <div className="grid gap-4">
          {[0, 1, 2, 3, 4].map((row) => (
            <Skeleton key={row} className="h-14" />
          ))}
        </div>
      ) : entries.length === 0 ? (
        <Message title="Rien pour l'instant">
          Vos trajets, commandes et alertes s'ajouteront ici au fil des synchronisations.
        </Message>
      ) : (
        <div className="max-w-2xl">
          {groupByDay(entries).map(([day, items]) => (
            <section key={day} className="mb-8">
              <h2 className="border-b border-line pb-2 text-sm font-medium text-muted">{day}</h2>
              <ul className="divide-y divide-line">
                {items.map((entry) => (
                  <li key={entry.id} className="grid grid-cols-[1.5rem_1fr] gap-x-3.5 py-3.5">
                    <Entry entry={entry} />
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {hasNextPage && (
            <Button
              className="w-full sm:w-auto"
              pending={isFetchingNextPage}
              onClick={() => fetchNextPage()}
            >
              Afficher plus
            </Button>
          )}
        </div>
      )}
    </>
  )
}

function Entry({ entry }: { entry: JournalEntry }) {
  if (entry.trip) {
    return (
      <>
        <EntryIcon icon={Route} />
        <TripSummary trip={entry.trip} />
      </>
    )
  }
  if (entry.command) {
    const { command } = entry
    return (
      <>
        <EntryIcon icon={KeyRound} />
        <div className="flex items-baseline justify-between gap-4">
          <div>
            <p>{commandLabel(command)}</p>
            <p className="text-sm text-muted">
              {formatTime(entry.at)}
              {command.detail && ` · ${command.detail}`}
            </p>
          </div>
          <p className={clsx('shrink-0 text-sm', TONES[statusTone(command.status)])}>
            {STATUS_LABELS[command.status]}
          </p>
        </div>
      </>
    )
  }
  if (!entry.event) return null
  return (
    <>
      <EntryIcon icon={EVENT_ICONS[entry.event.type] ?? Bell} />
      <div>
        <p className={clsx(entry.event.type === 'alarm' && 'text-danger')}>{entry.event.title}</p>
        <p className="text-sm text-muted">
          {formatTime(entry.at)} · {entry.event.body}
        </p>
      </div>
    </>
  )
}

function EntryIcon({ icon: Icon }: { icon: LucideIcon }) {
  return <Icon className="mt-0.5 size-5 text-muted" aria-hidden />
}
