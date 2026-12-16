import clsx from 'clsx'
import { Lock, LockOpen, type LucideIcon, Square } from 'lucide-react'
import type { CSSProperties } from 'react'
import { Link } from 'react-router'
import { ClimateIcon } from '@/components/climate-icon'
import { useConfirmedCommand } from '@/components/command-confirm'
import { Button } from '@/components/ui/button'
import { SwitchRow } from '@/components/ui/controls'
import { LoadError, Message, PageTitle, Panel, SectionTitle, Skeleton } from '@/components/ui/states'
import type { ClimateMode, CommandType, Vehicle } from '@/lib/api'
import { EFFECTS, useClimateEffect } from '@/lib/climate'
import { STATUS_LABELS, commandLabel, statusTone } from '@/lib/commands'
import { formatMoment } from '@/lib/format'
import { useDashboard, useJournal } from '@/lib/queries'

type Run = ReturnType<typeof useConfirmedCommand>['run']

export function CommandsPage() {
  const { data, error, refetch } = useDashboard()
  if (error && !data) return <LoadError error={error} onRetry={() => refetch()} />
  return (
    <>
      <PageTitle>Télécommandes</PageTitle>
      {!data ? (
        <Skeleton className="h-96" />
      ) : data.vehicle ? (
        <Commands
          vehicle={data.vehicle}
          unavailable={data.connection.status === 'not_configured'}
        />
      ) : (
        <Message title="Aucune voiture à commander">
          Les commandes apparaîtront après la première synchronisation.
        </Message>
      )}
    </>
  )
}

function Commands({ vehicle, unavailable }: { vehicle: Vehicle; unavailable: boolean }) {
  const { run, busy, sheet } = useConfirmedCommand()
  const capabilities = new Map(vehicle.commands.map((c) => [c.type, c]))
  const disabled = busy || unavailable
  const has = (type: CommandType) => capabilities.has(type)

  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <div className="grid min-w-0 gap-4">
        <Access vehicle={vehicle} disabled={disabled} run={run} />
        {has('climate_start') && (
          <Climate
            vehicle={vehicle}
            disabled={disabled}
            run={run}
            offered={capabilities.get('climate_start')?.modes ?? null}
          />
        )}
      </div>
      <div className="grid min-w-0 gap-4">
        {has('seat_heat') && <HeatedSeats vehicle={vehicle} disabled={disabled} run={run} />}
        {has('find_car') && (
          <Panel>
            <SectionTitle>Retrouver la voiture</SectionTitle>
            <div className="mt-5 grid grid-cols-2 gap-2.5">
              <Button
                disabled={disabled}
                onClick={() => run({ type: 'find_car', params: { horn: false } })}
              >
                Feux
              </Button>
              <Button
                disabled={disabled}
                onClick={() => run({ type: 'find_car', params: { horn: true } })}
              >
                Feux et klaxon
              </Button>
            </div>
          </Panel>
        )}
        <RecentCommands />
      </div>
      {sheet}
    </div>
  )
}

interface SectionProps {
  vehicle: Vehicle
  disabled: boolean
  run: Run
}

function Access({ vehicle, disabled, run }: SectionProps) {
  const { locked } = vehicle.values
  return (
    <Panel>
      <div className="flex items-start justify-between gap-4">
        <div>
          <SectionTitle>
            {locked === undefined
              ? 'État du verrouillage inconnu'
              : locked
                ? 'La voiture est verrouillée'
                : 'La voiture est déverrouillée'}
          </SectionTitle>
          {vehicle.locked_observed_at && (
            <p className="mt-0.5 text-sm text-muted">
              Relevé {formatMoment(vehicle.locked_observed_at)}
            </p>
          )}
        </div>
        {locked !== undefined && (
          <span
            aria-hidden
            className={clsx(
              'grid size-11 shrink-0 place-items-center rounded-full',
              locked ? 'bg-ok/12 text-ok' : 'bg-warn/12 text-warn',
            )}
          >
            {locked ? <Lock className="size-5" /> : <LockOpen className="size-5" />}
          </span>
        )}
      </div>
      <div className="mt-5 grid grid-cols-2 gap-2.5">
        <AccessButton
          icon={Lock}
          label="Verrouiller"
          emphasis={locked === false}
          disabled={disabled}
          onClick={() => run({ type: 'lock' })}
        />
        <AccessButton
          icon={LockOpen}
          label="Déverrouiller"
          emphasis={locked === true}
          disabled={disabled}
          onClick={() => run({ type: 'unlock' })}
        />
      </div>
    </Panel>
  )
}

interface AccessButtonProps {
  icon: LucideIcon
  label: string
  emphasis: boolean
  disabled: boolean
  onClick: () => void
}

function AccessButton({ icon: Icon, label, emphasis, disabled, onClick }: AccessButtonProps) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={clsx(
        'flex min-h-28 flex-col items-start justify-between p-4.5 text-left font-medium disabled:opacity-50 narrow:tight narrow:p-3.5',
        emphasis ? 'metal' : 'tile',
      )}
    >
      <Icon className="size-6" aria-hidden />
      {label}
    </button>
  )
}

const MODES: { mode: ClimateMode; label: string }[] = [
  { mode: 'heat', label: 'Chaud' },
  { mode: 'cool', label: 'Froid' },
  { mode: 'fan', label: 'Ventilation' },
  { mode: 'defrost', label: 'Dégivrage' },
]

interface ClimateProps extends SectionProps {
  offered: ClimateMode[] | null
}

function Climate({ vehicle, disabled, run, offered }: ClimateProps) {
  const modes = MODES.filter(({ mode }) => !offered || offered.includes(mode))
  const { climate, interior_temp_c } = vehicle.values
  const effect = useClimateEffect(climate)
  return (
    <Panel>
      <div className="flex items-start justify-between gap-4">
        <div>
          <SectionTitle>{effect ? EFFECTS[effect].title : 'Climatisation'}</SectionTitle>
          <p className="mt-0.5 text-sm text-muted">
            {interior_temp_c === undefined
              ? 'Température intérieure inconnue'
              : `${interior_temp_c} °C dans l'habitacle`}
          </p>
        </div>
        {effect && (
          <span
            aria-hidden
            style={{ color: EFFECTS[effect].tint }}
            className="fade-in grid size-11 shrink-0 place-items-center rounded-full bg-current/12"
          >
            <ClimateIcon effect={effect} running className="size-5" />
          </span>
        )}
      </div>
      <div className="mt-5 grid auto-cols-fr grid-flow-col gap-2.5 narrow:gap-1.5">
        {modes.map(({ mode, label }) => (
          <button
            key={mode}
            type="button"
            aria-pressed={mode === effect}
            style={{ '--teinte': EFFECTS[mode].tint } as CSSProperties}
            disabled={disabled}
            onClick={() => run({ type: 'climate_start', params: { mode } })}
            className={clsx(
              'tile flex min-h-22 min-w-0 flex-col items-center justify-center gap-2.5 text-[0.8125rem] font-medium narrow:tight narrow:text-xs',
              mode === effect ? 'tile-running' : 'disabled:text-muted',
            )}
          >
            <span className={disabled && mode !== effect ? 'text-muted' : 'text-(--teinte)'}>
              <ClimateIcon effect={mode} running={mode === effect} className="size-6" />
            </span>
            {label}
          </button>
        ))}
      </div>
      <Button
        variant={effect ? 'primary' : 'secondary'}
        className="mt-2.5 w-full"
        disabled={disabled}
        onClick={() => run({ type: 'climate_stop' })}
      >
        <Square className="size-3.5 fill-current" aria-hidden />
        Arrêter
      </Button>
    </Panel>
  )
}

function HeatedSeats({ vehicle, disabled, run }: SectionProps) {
  const { seat_heat_left, seat_heat_right } = vehicle.values
  const left = seat_heat_left ?? false
  const right = seat_heat_right ?? false
  return (
    <Panel>
      <SectionTitle>Confort</SectionTitle>
      <div className="mt-1 -mb-4 divide-y divide-line">
        <SwitchRow
          label="Siège conducteur chauffant"
          checked={left}
          disabled={disabled}
          onChange={(on) => run({ type: 'seat_heat', params: { left: on, right } })}
        />
        <SwitchRow
          label="Siège passager chauffant"
          checked={right}
          disabled={disabled}
          onChange={(on) => run({ type: 'seat_heat', params: { left, right: on } })}
        />
      </div>
    </Panel>
  )
}

const TONES = { ok: 'text-ok', warn: 'text-warn', danger: 'text-danger', neutral: 'text-muted' }

function RecentCommands() {
  const { data } = useJournal('command')
  const commands = data?.pages[0]?.slice(0, 4) ?? []
  if (commands.length === 0) return null
  return (
    <Panel>
      <div className="flex items-baseline justify-between">
        <SectionTitle>Dernières commandes</SectionTitle>
        <Link to="/historique" className="-my-2.5 shrink-0 py-2.5 pl-4 text-sm text-muted underline-offset-4 hover:underline">
          Tout voir
        </Link>
      </div>
      <ul className="mt-2 -mb-3 divide-y divide-line">
        {commands.map(
          ({ command }) =>
            command && (
              <li key={command.id} className="flex items-baseline justify-between gap-4 py-3">
                <span>
                  {commandLabel(command)}
                  <span className="block text-sm text-muted">
                    {formatMoment(command.created_at)}
                  </span>
                </span>
                <span className={clsx('text-sm', TONES[statusTone(command.status)])}>
                  {STATUS_LABELS[command.status]}
                </span>
              </li>
            ),
        )}
      </ul>
    </Panel>
  )
}
