import clsx from 'clsx'
import { ChevronDown, Lock, LockOpen, MapPin, Thermometer } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link } from 'react-router'
import { useConfirmedCommand } from '@/components/command-confirm'
import { connectionNotice } from '@/components/connection-status'
import { ButtonLink } from '@/components/ui/button'
import { LoadError, Message, Skeleton } from '@/components/ui/states'
import { BodyMap, describeOpenings } from '@/components/vehicle/body-map'
import { RangeLine } from '@/components/vehicle/range-line'
import { VehicleStage } from '@/components/vehicle/vehicle-stage'
import type { ClimateState, Dashboard, Vehicle } from '@/lib/api'
import { useCommandCenter } from '@/lib/command-center'
import { formatAgo, formatInt, formatMoment, formatTenth } from '@/lib/format'
import { useNow, useServerLink } from '@/lib/freshness'
import { useAppConfig, useDashboard, usePreferences } from '@/lib/queries'

const CLIMATE: Record<ClimateState, string> = {
  off: 'Arrêtée',
  fan: 'Ventilation',
  on: 'Active',
  defrost: 'Dégivrage avant',
}

export function DashboardPage() {
  const { data, error, refetch } = useDashboard()
  if (error && !data) return <LoadError error={error} onRetry={() => refetch()} />
  if (!data) return <DashboardSkeleton />
  return <DashboardView dashboard={data} />
}

function DashboardView({ dashboard: { connection, vehicle } }: { dashboard: Dashboard }) {
  const { flash } = useCommandCenter()
  const { lost } = useServerLink()
  if (!vehicle) return <NoVehicle dashboard={connection} />

  const notice = connectionNotice(connection)
  const { locked, climate } = vehicle.values
  const unlinked = connection.status === 'not_configured'
  const dimmed =
    lost ||
    unlinked ||
    connection.status === 'unavailable' ||
    connection.status === 'error'

  return (
    <>
      <div className="flex items-baseline justify-between gap-4 pt-2 lg:pt-6">
        <h1 className="text-[1.75rem] leading-tight font-medium tracking-tight lg:text-[2.25rem]">
          {vehicle.name}
        </h1>
        {locked !== undefined && (
          <p className={clsx('flex items-center gap-1.5', locked ? 'text-ok' : 'text-warn')}>
            {locked ? (
              <Lock className="size-4.5" aria-hidden />
            ) : (
              <LockOpen className="size-4.5" aria-hidden />
            )}
            {locked ? 'Verrouillée' : 'Déverrouillée'}
          </p>
        )}
      </div>
      {notice && (
        <p role="status" className="mt-2 max-w-prose text-sm text-warn">
          {notice}
        </p>
      )}
      <VehicleStage
        flash={flash}
        dimmed={dimmed}
        climateActive={climate !== undefined && climate !== 'off'}
        className="-mx-5 lg:mx-auto lg:max-w-[52rem]"
      />
      <div className="mt-3 lg:mt-0">
        <Range vehicle={vehicle} />
      </div>
      <QuickActions vehicle={vehicle} unavailable={unlinked} />
      <Details vehicle={vehicle} />
    </>
  )
}

function Range({ vehicle }: { vehicle: Vehicle }) {
  const { data: config } = useAppConfig()
  return (
    <RangeLine
      rangeKm={vehicle.values.fuel_range_km}
      fuelPct={vehicle.values.fuel_pct}
      tankL={config?.tank_capacity_l ?? 36}
    />
  )
}

function QuickActions({ vehicle, unavailable }: { vehicle: Vehicle; unavailable: boolean }) {
  const { run, busy, sheet } = useConfirmedCommand()
  const locked = vehicle.values.locked ?? false
  const className =
    'flex min-h-19 flex-col items-center justify-center gap-2 bg-surface text-sm transition-colors hover:bg-raised active:bg-raised disabled:text-muted'
  return (
    <>
      <div className="mt-8 grid grid-cols-3 gap-px overflow-hidden rounded-xl bg-bg">
        <button
          type="button"
          className={className}
          disabled={busy || unavailable}
          onClick={() => run({ type: locked ? 'unlock' : 'lock' })}
        >
          {locked ? <LockOpen className="size-5.5" aria-hidden /> : <Lock className="size-5.5" aria-hidden />}
          {locked ? 'Déverrouiller' : 'Verrouiller'}
        </button>
        <Link to="/commandes" className={className}>
          <Thermometer className="size-5.5" aria-hidden />
          Climatisation
        </Link>
        <Link to="/localisation" className={className}>
          <MapPin className="size-5.5" aria-hidden />
          Localiser
        </Link>
      </div>
      {sheet}
    </>
  )
}

function Details({ vehicle }: { vehicle: Vehicle }) {
  const { values } = vehicle
  const { data: preferences } = usePreferences()
  const [expanded, setExpanded] = useState(false)
  const openings = describeOpenings(values)

  return (
    <div className="mt-9 lg:grid lg:grid-cols-2 lg:gap-x-16">
      <section aria-labelledby="ouvertures">
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls="schema"
          onClick={() => setExpanded((value) => !value)}
          className="flex w-full items-center justify-between gap-4 border-b border-line py-4 text-left lg:hidden"
        >
          <OpeningsSummary id="ouvertures" vehicle={vehicle} openings={openings} />
          <ChevronDown
            aria-hidden
            className={clsx('size-5 shrink-0 text-muted transition-transform', expanded && 'rotate-180')}
          />
        </button>
        <div className="hidden border-b border-line pb-4 lg:block">
          <OpeningsSummary vehicle={vehicle} openings={openings} />
        </div>
        <div
          id="schema"
          className={clsx('border-b border-line py-6 lg:block lg:border-0', !expanded && 'hidden')}
        >
          <BodyMap values={values} />
          <p className="mt-5 text-xs text-muted">
            La MG3 ne transmet que la vitre conducteur. Le capot et les autres vitres restent
            inconnus.
          </p>
        </div>
      </section>
      <dl>
        <Row label="Kilométrage">
          {values.odometer_km !== undefined && `${formatInt(values.odometer_km)} km`}
        </Row>
        <Row label="Habitacle">
          {values.interior_temp_c !== undefined && `${values.interior_temp_c} °C`}
        </Row>
        <Row label="Moteur">
          {values.engine_running !== undefined && (values.engine_running ? 'Allumé' : 'Éteint')}
        </Row>
        <Row label="Climatisation">
          {values.climate ? CLIMATE[values.climate] : undefined}
        </Row>
        <Row label="Batterie 12 V">
          {values.aux_battery_v !== undefined && `${formatTenth(values.aux_battery_v)} V`}
        </Row>
        {preferences?.show_hybrid_battery && (
          <Row label="Batterie hybride" hint="Valeur supposée, non vérifiée sur MG3">
            {values.hybrid_battery_raw !== undefined && `${values.hybrid_battery_raw} %`}
          </Row>
        )}
      </dl>
    </div>
  )
}

interface OpeningsSummaryProps {
  id?: string
  vehicle: Vehicle
  openings: { text: string; open: boolean }
}

function OpeningsSummary({ id, vehicle, openings }: OpeningsSummaryProps) {
  const now = useNow()
  return (
    <span className="min-w-0">
      <span id={id} className={clsx('block', openings.open && 'text-warn')}>
        {openings.text}
      </span>
      {vehicle.doors_observed_at && (
        <span className="mt-0.5 block text-sm text-muted">
          Relevé {formatAgo(vehicle.doors_observed_at, now)}
        </span>
      )}
    </span>
  )
}

function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-6 border-b border-line py-4">
      <dt>
        <span className="text-muted">{label}</span>
        {hint && <span className="mt-0.5 block text-xs text-warn">{hint}</span>}
      </dt>
      <dd className="reading text-lg">{children || <span className="text-muted">Inconnu</span>}</dd>
    </div>
  )
}

function NoVehicle({ dashboard: connection }: { dashboard: Dashboard['connection'] }) {
  const configured = connection.status !== 'not_configured'
  return (
    <>
      <VehicleStage dimmed className="-mx-5 mt-8 lg:mx-auto lg:max-w-[52rem]" />
      {configured ? (
        <Message title={connection.message ? 'Première synchronisation impossible' : 'Première synchronisation'}>
          {connection.message ?? 'La voiture peut mettre une minute à répondre.'}
        </Message>
      ) : (
        <Message
          title="Reliez votre compte MG"
          action={
            <ButtonLink variant="primary" href="/reglages">
              Configurer le compte
            </ButtonLink>
          }
        >
          MG Companion utilise vos identifiants iSMART pour lire l'état de la voiture. Ils restent
          chiffrés sur votre serveur.
        </Message>
      )}
      {connection.last_sync_at && (
        <p className="text-sm text-muted">
          Dernière synchronisation {formatMoment(connection.last_sync_at)}
        </p>
      )}
    </>
  )
}

function DashboardSkeleton() {
  return (
    <div role="status" aria-label="Chargement de la voiture">
      <Skeleton className="mt-3 h-8 w-44" />
      <VehicleStage dimmed className="-mx-5 lg:mx-auto lg:max-w-[52rem]" />
      <Skeleton className="mt-4 h-14 w-36" />
      <Skeleton className="mt-6 h-1 w-full" />
      <Skeleton className="mt-12 h-19 w-full rounded-xl" />
    </div>
  )
}
