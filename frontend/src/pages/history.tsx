import clsx from 'clsx'
import {
  AlarmClock,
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
import { STATUS_LABELS, commandLabel, sourceNote, statusTone } from '@/lib/commands'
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
  schedule: AlarmClock,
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
            <Skeleton key={row} className="h-20 rounded-3xl" />
          ))}
        </div>
      ) : entries.length === 0 ? (
        <Message title="Rien pour l'instant">
          Vos trajets, commandes et alertes s'ajouteront ici au fil des synchronisations.
        </Message>
      ) : (
        <div>
          {groupByDay(entries).map(([day, items]) => (
            <section key={day} className="mb-7 lg:mb-4 lg:grid lg:grid-cols-[13rem_minmax(0,1fr)]">
              <h2 className="pb-3 pl-1 font-medium lg:sticky lg:top-20 lg:self-start lg:pt-6 lg:pb-6">
                {day}
              </h2>
              <ul className="panel divide-y divide-line px-5 py-1.5 lg:px-7">
                {items.map((entry) => (
                  <li key={entry.id} className="grid grid-cols-[2.5rem_minmax(0,1fr)] items-center gap-x-4 py-3.5">
                    <Entry entry={entry} />
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {hasNextPage && (
            <Button
              className="w-full lg:ml-52 lg:w-auto"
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
              {[formatTime(entry.at), sourceNote(command.source), command.detail]
                .filter(Boolean)
                .join(' · ')}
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
  return (
    <span aria-hidden className="grid size-10 place-items-center rounded-full bg-raised text-accent">
      <Icon className="size-4.5" />
    </span>
  )
}
