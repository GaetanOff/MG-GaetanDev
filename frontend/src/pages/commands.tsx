import clsx from 'clsx'
import { Fan, Flame, Lock, LockOpen, type LucideIcon, Snowflake, Square } from 'lucide-react'
import type { ComponentType, ReactNode } from 'react'
import { Link } from 'react-router'
import { useConfirmedCommand } from '@/components/command-confirm'
import { Button } from '@/components/ui/button'
import { SwitchRow } from '@/components/ui/controls'
import { LoadError, Message, PageTitle, SectionTitle, Skeleton } from '@/components/ui/states'
import type { ClimateMode, CommandCapability, CommandType, Vehicle } from '@/lib/api'
import { STATUS_LABELS, commandLabel, statusTone } from '@/lib/commands'
import { formatDayMonth, formatMoment } from '@/lib/format'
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
    <div className="lg:columns-2 lg:gap-16 [&>section]:mb-11 [&>section]:break-inside-avoid">
      <Access vehicle={vehicle} disabled={disabled} run={run} />
      {has('climate_start') && (
        <Climate
          vehicle={vehicle}
          disabled={disabled}
          run={run}
          offered={capabilities.get('climate_start')?.modes ?? null}
        />
      )}
      {(has('seat_heat') || has('rear_window_heat')) && (
        <Comfort
          vehicle={vehicle}
          disabled={disabled}
          run={run}
          seats={has('seat_heat')}
          rearWindow={capabilities.get('rear_window_heat')}
        />
      )}
      {has('find_car') && (
        <section>
          <SectionTitle>Retrouver la voiture</SectionTitle>
          <Evidence capability={capabilities.get('find_car')} />
          <div className="mt-4 grid grid-cols-2 gap-2.5">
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
        </section>
      )}
      <RecentCommands />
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
    <section>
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
      <div className="mt-4 grid grid-cols-2 gap-2.5">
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
    </section>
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
        'flex min-h-26 flex-col items-start justify-between rounded-xl p-4.5 text-left font-medium transition-colors active:scale-[0.985] disabled:opacity-50 disabled:active:scale-100',
        emphasis ? 'bg-accent text-bg hover:bg-text' : 'bg-surface text-text hover:bg-raised',
      )}
    >
      <Icon className="size-6" aria-hidden />
      {label}
    </button>
  )
}

const MODES: { mode: ClimateMode; label: string; icon: ComponentType<{ className?: string }> }[] = [
  { mode: 'heat', label: 'Chaud', icon: Flame },
  { mode: 'cool', label: 'Froid', icon: Snowflake },
  { mode: 'fan', label: 'Ventilation', icon: Fan },
  { mode: 'defrost', label: 'Dégivrage', icon: Defrost },
]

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
      <path d="M2.500 9C8 4.500 16 4.500 21.500 9L19 16c-4.500-2.500-9.500-2.500-14 0ZM8 11v8M12 10.500V20M16 11v8" />
    </svg>
  )
}

interface ClimateProps extends SectionProps {
  offered: ClimateMode[] | null
}

function Climate({ vehicle, disabled, run, offered }: ClimateProps) {
  const modes = MODES.filter(({ mode }) => !offered || offered.includes(mode))
  const { climate, interior_temp_c } = vehicle.values
  const active = climate !== undefined && climate !== 'off'
  return (
    <section>
      <SectionTitle>{active ? 'La climatisation est active' : 'Climatisation'}</SectionTitle>
      <p className="mt-0.5 text-sm text-muted">
        {interior_temp_c === undefined
          ? 'Température intérieure inconnue'
          : `${interior_temp_c} °C dans l'habitacle`}
      </p>
      <div className="mt-4 grid auto-cols-fr grid-flow-col gap-px overflow-hidden rounded-xl">
        {modes.map(({ mode, label, icon: Icon }) => (
          <button
            key={mode}
            type="button"
            disabled={disabled}
            onClick={() => run({ type: 'climate_start', params: { mode } })}
            className="flex min-h-20 flex-col items-center justify-center gap-2 bg-surface text-sm transition-colors hover:bg-raised disabled:text-muted narrow:text-[0.75rem]"
          >
            <Icon className="size-5.5" aria-hidden />
            {label}
          </button>
        ))}
      </div>
      <Button
        className="mt-2.5 w-full"
        disabled={disabled}
        onClick={() => run({ type: 'climate_stop' })}
      >
        <Square className="size-3.5 fill-current" aria-hidden />
        Arrêter
      </Button>
      <p className="mt-3 text-sm text-muted">
        Chaud et Froid demandent la température la plus haute ou la plus basse. Tant que la
        climatisation tourne, les autres commandes peuvent être refusées. Après environ trois
        démarrages à distance, MG exige de redémarrer la voiture.
      </p>
    </section>
  )
}

interface ComfortProps extends SectionProps {
  seats: boolean
  rearWindow: CommandCapability | undefined
}

function Comfort({ vehicle, disabled, run, seats, rearWindow }: ComfortProps) {
  const { seat_heat_left, seat_heat_right, rear_window_heat } = vehicle.values
  const left = seat_heat_left ?? false
  const right = seat_heat_right ?? false
  return (
    <section>
      <SectionTitle>Confort</SectionTitle>
      <div className="mt-1 divide-y divide-line">
        {seats && (
          <>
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
          </>
        )}
        {rearWindow && (
          <SwitchRow
            label="Dégivrage de la lunette arrière"
            hint={evidenceText(rearWindow)}
            checked={rear_window_heat ?? false}
            disabled={disabled}
            onChange={(on) => run({ type: 'rear_window_heat', params: { on } })}
          />
        )}
      </div>
    </section>
  )
}

function evidenceText({ evidence, confirmed_at }: CommandCapability): string | undefined {
  if (confirmed_at) return `Commande confirmée sur votre voiture le ${formatDayMonth(confirmed_at)}`
  if (evidence === 'unverified') return 'Commande jamais vérifiée sur une MG3, elle peut être refusée'
  return undefined
}

function Evidence({ capability }: { capability: CommandCapability | undefined }): ReactNode {
  const text = capability && evidenceText(capability)
  return text ? <p className="mt-0.5 text-sm text-muted">{text}</p> : null
}

const TONES = { ok: 'text-ok', warn: 'text-warn', danger: 'text-danger', neutral: 'text-muted' }

function RecentCommands() {
  const { data } = useJournal('command')
  const commands = data?.pages[0]?.slice(0, 4) ?? []
  if (commands.length === 0) return null
  return (
    <section>
      <div className="flex items-baseline justify-between">
        <SectionTitle>Dernières commandes</SectionTitle>
        <Link to="/historique" className="-my-2.5 py-2.5 pl-4 text-sm text-muted underline-offset-4 hover:underline">
          Tout voir
        </Link>
      </div>
      <ul className="mt-2 divide-y divide-line">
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
    </section>
  )
}
