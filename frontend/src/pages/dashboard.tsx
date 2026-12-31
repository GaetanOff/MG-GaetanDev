import clsx from 'clsx'
import {
  BatteryMedium,
  ChevronDown,
  Fan,
  Gauge,
  Lock,
  LockOpen,
  type LucideIcon,
  MapPin,
  Power,
  Thermometer,
  Zap,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link } from 'react-router'
import { ClimateBadge, ClimateIcon } from '@/components/climate-icon'
import { useConfirmedCommand } from '@/components/command-confirm'
import { connectionNotice } from '@/components/connection-status'
import { ButtonLink } from '@/components/ui/button'
import { LoadError, Message, Panel, Skeleton } from '@/components/ui/states'
import { BodyMap, describeOpenings } from '@/components/vehicle/body-map'
import { HeatedSeatsBadge } from '@/components/vehicle/heated-seats'
import { RangeLine } from '@/components/vehicle/range-line'
import { VehicleStage } from '@/components/vehicle/vehicle-stage'
import type { Dashboard, Vehicle } from '@/lib/api'
import { EFFECTS, useClimateEffect } from '@/lib/climate'
import { useCommandCenter } from '@/lib/command-center'
import { formatAgo, formatInt, formatMoment, formatTenth } from '@/lib/format'
import { useNow, useServerLink } from '@/lib/freshness'
import { useAppConfig, useDashboard, usePreferences } from '@/lib/queries'

// Sur téléphone, la lumière du studio va d'un bord à l'autre.
const STAGE = '-mx-5 mt-1 lg:mx-auto lg:mt-0 lg:max-w-[56rem]'

export function DashboardPage() {
  const { data, error, refetch } = useDashboard()
  if (error && !data) return <LoadError error={error} onRetry={() => refetch()} />
  if (!data) return <DashboardSkeleton />
  return <DashboardView dashboard={data} />
}

function DashboardView({ dashboard: { connection, vehicle } }: { dashboard: Dashboard }) {
  const { flash } = useCommandCenter()
  const { lost } = useServerLink()
  const effect = useClimateEffect(vehicle?.values.climate)
  if (!vehicle) return <NoVehicle dashboard={connection} />

  const notice = connectionNotice(connection)
  const { locked } = vehicle.values
  const unlinked = connection.status === 'not_configured'
  const dimmed =
    lost ||
    unlinked ||
    connection.status === 'unavailable' ||
    connection.status === 'error'

  return (
    <>
      <div className="xl:grid xl:grid-cols-[minmax(0,1fr)_22.5rem] xl:gap-10">
        <div className="min-w-0">
          <div className="flex items-center justify-between gap-4 pt-3 lg:pt-6">
            <h1 className="display text-[1.75rem] leading-tight font-medium narrow:text-[1.375rem] lg:text-[2.75rem]">
              {vehicle.name}
            </h1>
            {locked !== undefined && (
              <p
                className={clsx(
                  'flex shrink-0 items-center gap-2 rounded-full py-1.5 pr-3.5 pl-3 text-sm font-medium',
                  locked ? 'bg-ok/12 text-ok' : 'bg-warn/12 text-warn',
                )}
              >
                {locked ? (
                  <Lock className="size-4" aria-hidden />
                ) : (
                  <LockOpen className="size-4" aria-hidden />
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
          {!dimmed && (
            <div className="mt-2.5 flex flex-wrap gap-2 empty:hidden">
              {effect && <ClimateBadge effect={effect} />}
              <HeatedSeatsBadge values={vehicle.values} />
            </div>
          )}
          <VehicleStage
            flash={flash}
            dimmed={dimmed}
            climate={effect}
            className={STAGE}
          />
        </div>
        <div className="relative mt-3 xl:panel xl:mt-6 xl:flex xl:flex-col xl:justify-between xl:p-7">
          <Range vehicle={vehicle} />
          <QuickActions vehicle={vehicle} unavailable={unlinked} />
        </div>
      </div>
      <Details vehicle={vehicle} />
    </>
  )
}

function Range({ vehicle }: { vehicle: Vehicle }) {
  const { data: config } = useAppConfig()
  return (
    <RangeLine
      rangeKm={vehicle.values.fuel_range_km}
      outdated={vehicle.range_outdated}
      fuelPct={vehicle.values.fuel_pct}
      tankL={config?.tank_capacity_l ?? 36}
    />
  )
}

function QuickActions({ vehicle, unavailable }: { vehicle: Vehicle; unavailable: boolean }) {
  const { run, busy, sheet } = useConfirmedCommand()
  const effect = useClimateEffect(vehicle.values.climate)
  const locked = vehicle.values.locked ?? false
  const className =
    'flex min-h-21 flex-col items-center justify-center gap-2.5 text-[0.8125rem] font-medium narrow:tight xl:min-h-13.5 xl:flex-row xl:justify-start xl:gap-3.5 xl:px-5 xl:text-base'
  return (
    <>
      <div className="mt-8 grid grid-cols-3 gap-2.5 xl:grid-cols-1">
        <button
          type="button"
          className={clsx(
            className,
            'metal disabled:bg-none disabled:bg-raised disabled:text-muted disabled:shadow-none',
          )}
          disabled={busy || unavailable}
          onClick={() => run({ type: locked ? 'unlock' : 'lock' })}
        >
          {locked ? <LockOpen className="size-5.5" aria-hidden /> : <Lock className="size-5.5" aria-hidden />}
          {locked ? 'Déverrouiller' : 'Verrouiller'}
        </button>
        <Link to="/commandes" className={clsx(className, 'tile')}>
          {effect ? (
            <span style={{ color: EFFECTS[effect].tint }}>
              <ClimateIcon effect={effect} running className="size-5.5" />
            </span>
          ) : (
            <Thermometer className="size-5.5" aria-hidden />
          )}
          Climatisation
        </Link>
        <Link to="/localisation" className={clsx(className, 'tile')}>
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
  const effect = useClimateEffect(values.climate)

  return (
    <div className="relative mt-8 grid gap-4 lg:grid-cols-2 xl:mt-4">
      <Panel>
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls="schema"
          onClick={() => setExpanded((value) => !value)}
          className="flex w-full items-center justify-between gap-4 text-left lg:hidden"
        >
          <OpeningsSummary vehicle={vehicle} openings={openings} />
          <ChevronDown
            aria-hidden
            className={clsx('size-5 shrink-0 text-muted transition-transform', expanded && 'rotate-180')}
          />
        </button>
        <div className="hidden lg:block">
          <OpeningsSummary vehicle={vehicle} openings={openings} />
        </div>
        <div
          id="schema"
          className={clsx('pt-5 lg:block', !expanded && 'hidden')}
        >
          <BodyMap values={values} />
        </div>
      </Panel>
      {/* Nombre impair de mesures : la première prend toute la largeur, sans case vide. */}
      <dl className="panel grid grid-cols-2 gap-px overflow-hidden [&>:first-child:nth-last-child(odd)]:col-span-2">
        <Row icon={Gauge} label="Kilométrage">
          {values.odometer_km !== undefined && `${formatInt(values.odometer_km)} km`}
        </Row>
        <Row icon={Thermometer} label="Habitacle">
          {values.interior_temp_c !== undefined && `${values.interior_temp_c} °C`}
        </Row>
        <Row icon={Power} label="Moteur">
          {values.engine_running !== undefined && (values.engine_running ? 'Allumé' : 'Éteint')}
        </Row>
        <Row icon={Fan} label="Climatisation">
          {effect ? (
            <span style={{ color: EFFECTS[effect].tint }}>{EFFECTS[effect].value}</span>
          ) : (
            values.climate && 'Arrêtée'
          )}
        </Row>
        <Row icon={BatteryMedium} label="Batterie 12 V">
          {values.aux_battery_v !== undefined && `${formatTenth(values.aux_battery_v)} V`}
        </Row>
        {preferences?.show_hybrid_battery && (
          <Row icon={Zap} label="Batterie hybride" hint="Valeur supposée, non vérifiée sur MG3">
            {values.hybrid_battery_raw !== undefined && `${values.hybrid_battery_raw} %`}
          </Row>
        )}
      </dl>
    </div>
  )
}

interface OpeningsSummaryProps {
  vehicle: Vehicle
  openings: { text: string; open: boolean }
}

function OpeningsSummary({ vehicle, openings }: OpeningsSummaryProps) {
  const now = useNow()
  return (
    <span className="min-w-0">
      <span className={clsx('block font-medium', openings.open && 'text-warn')}>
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

interface RowProps {
  icon: LucideIcon
  label: string
  hint?: string
  children: ReactNode
}

function Row({ icon: Icon, label, hint, children }: RowProps) {
  return (
    <div className="flex flex-col justify-between gap-3 px-5 py-4.5 shadow-[0_0_0_1px_var(--color-line)] narrow:px-4 lg:px-7 lg:py-5">
      <dt className="text-sm text-muted">
        <span className="flex items-center gap-2">
          <Icon className="size-4 shrink-0" aria-hidden />
          {label}
        </span>
        {hint && <span className="mt-1 block text-xs text-warn">{hint}</span>}
      </dt>
      <dd className="display text-[1.375rem] leading-tight lg:text-2xl">
        {children || <span className="text-muted">Inconnu</span>}
      </dd>
    </div>
  )
}

function NoVehicle({ dashboard: connection }: { dashboard: Dashboard['connection'] }) {
  const configured = connection.status !== 'not_configured'
  return (
    <>
      <VehicleStage dimmed className={STAGE} />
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
      <VehicleStage dimmed className={STAGE} />
      <Skeleton className="mt-4 h-14 w-36" />
      <Skeleton className="mt-6 h-7 w-full" />
      <Skeleton className="mt-12 h-21 w-full rounded-2xl" />
    </div>
  )
}
