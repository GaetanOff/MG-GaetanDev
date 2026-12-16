import { useState } from 'react'
import { type ChartPoint, Columns, Trend } from '@/components/charts'
import { TripSummary } from '@/components/trip-row'
import { Segmented } from '@/components/ui/controls'
import { LoadError, Message, PageTitle, SectionTitle, Skeleton } from '@/components/ui/states'
import type { Stats, StatsRange } from '@/lib/api'
import {
  formatDay,
  formatInt,
  formatLongMonth,
  formatMonth,
  formatShortDay,
  formatTenth,
} from '@/lib/format'
import { useAppConfig, useRecentTrips, useStats } from '@/lib/queries'

const RANGES = [
  { value: '30d', label: '30 jours' },
  { value: '90d', label: '3 mois' },
  { value: '1y', label: '1 an' },
] as const satisfies readonly { value: StatsRange; label: string }[]

type Unit = Stats['distance_unit']

function bucketLabels(start: string, unit: Unit) {
  if (unit === 'month') return { label: formatMonth(start), title: formatLongMonth(start) }
  const day = formatShortDay(start)
  return { label: day, title: unit === 'week' ? `Semaine du ${day}` : day }
}

const DISTANCE_TITLES: Record<Unit, string> = {
  day: 'Distance par jour',
  week: 'Distance par semaine',
  month: 'Distance par mois',
}

export function StatsPage() {
  const [range, setRange] = useState<StatsRange>('30d')
  const { data, error, refetch, isPlaceholderData } = useStats(range)

  return (
    <>
      <PageTitle
        aside={<Segmented label="Période" value={range} options={RANGES} onChange={setRange} />}
      >
        Statistiques
      </PageTitle>
      {error && !data ? (
        <LoadError error={error} onRetry={() => refetch()} />
      ) : !data ? (
        <div className="grid gap-8">
          <Skeleton className="h-20" />
          <Skeleton className="h-52" />
          <Skeleton className="h-52" />
        </div>
      ) : data.trip_count === 0 ? (
        <NoTrips stats={data} />
      ) : (
        <div className={isPlaceholderData ? 'opacity-60 transition-opacity' : undefined}>
          <Report stats={data} />
        </div>
      )}
    </>
  )
}

function NoTrips({ stats }: { stats: Stats }) {
  const { data: config } = useAppConfig()
  return (
    <Message title="Pas encore de trajet sur cette période">
      MG ne fournit pas d'historique. MG Companion note le kilométrage toutes les{' '}
      {config?.poll_minutes ?? 15} minutes et en déduit vos trajets
      {stats.collecting_since ? `, depuis le ${formatShortDay(stats.collecting_since)}` : ''}.
    </Message>
  )
}

function Report({ stats }: { stats: Stats }) {
  const { consumption } = stats
  const distance: ChartPoint[] = stats.distance.map((bucket) => ({
    ...bucketLabels(bucket.start, stats.distance_unit),
    value: bucket.distance_km,
    detail: bucket.trips === 1 ? '1 trajet' : `${bucket.trips} trajets`,
  }))
  const trend: ChartPoint[] = stats.consumption_trend.map((bucket) => ({
    ...bucketLabels(bucket.start, stats.consumption_unit),
    value: bucket.consumption?.value ?? null,
    detail: bucket.consumption ? `± ${formatTenth(bucket.consumption.margin)}` : undefined,
  }))
  const odometer: ChartPoint[] = stats.odometer.map((point) => ({
    label: formatShortDay(point.at),
    title: formatShortDay(point.at),
    value: Math.round(point.km),
  }))

  return (
    <>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-7 lg:grid-cols-4">
        <Figure label="Distance" value={formatInt(stats.distance_km)} unit="km" />
        <Figure
          label="Consommation estimée"
          value={consumption ? formatTenth(consumption.value) : '–'}
          unit="L/100 km"
          note={consumption ? `± ${formatTenth(consumption.margin)}` : 'Pas assez de données'}
        />
        <Figure label="Trajets" value={formatInt(stats.trip_count)} />
        <Figure
          label="Carburant utilisé"
          value={consumption ? formatInt(consumption.litres) : '–'}
          unit="L"
          note={consumption ? 'Estimé' : undefined}
        />
      </dl>
      <p className="mt-5 max-w-prose text-sm text-muted">
        MG ne communique pas la consommation. Elle est estimée à partir de la jauge, précise au
        pourcent près.
      </p>

      <div className="mt-11 grid gap-11 lg:grid-cols-2 lg:gap-x-14">
        <section>
          <SectionTitle>{DISTANCE_TITLES[stats.distance_unit]}</SectionTitle>
          <div className="mt-4">
            <Columns
              points={distance}
              unit="km"
              format={formatTenth}
              caption={DISTANCE_TITLES[stats.distance_unit]}
            />
          </div>
        </section>
        <section>
          <SectionTitle>
            Consommation par {stats.consumption_unit === 'month' ? 'mois' : 'semaine'}
          </SectionTitle>
          <div className="mt-4">
            <Trend
              points={trend}
              unit="L/100 km"
              format={formatTenth}
              caption="Consommation estimée"
              fromZero
              dots
            />
          </div>
        </section>
        <section>
          <SectionTitle>Kilométrage</SectionTitle>
          <div className="mt-4">
            <Trend
              points={odometer}
              unit="km"
              format={formatInt}
              caption="Kilométrage relevé"
            />
          </div>
        </section>
        <RecentTrips />
      </div>
    </>
  )
}

interface FigureProps {
  label: string
  value: string
  unit?: string
  note?: string
}

function Figure({ label, value, unit, note }: FigureProps) {
  return (
    <div>
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1">
        <span className="reading text-[2.25rem] leading-none font-light tracking-tight">
          {value}
        </span>
        {unit && <span className="reading ml-1.5 text-sm text-muted">{unit}</span>}
        {note && <span className="reading mt-1 block text-sm text-muted">{note}</span>}
      </dd>
    </div>
  )
}

function RecentTrips() {
  const { data } = useRecentTrips(6)
  if (!data || data.length === 0) return null
  return (
    <section>
      <SectionTitle>Derniers trajets</SectionTitle>
      <ul className="mt-2 divide-y divide-line">
        {data.map((trip) => (
          <li key={trip.id} className="py-3.5">
            <p className="mb-1 text-sm">{formatDay(trip.ended_at)}</p>
            <TripSummary trip={trip} />
          </li>
        ))}
      </ul>
    </section>
  )
}
