import clsx from 'clsx'
import { Minus, Plus } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { toast } from 'sonner'
import { GARAGE_WARNING } from '@/components/command-confirm'
import { Button, IconButton } from '@/components/ui/button'
import { Field, Switch, SwitchRow } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/sheet'
import { Panel, SectionTitle, Skeleton } from '@/components/ui/states'
import type { ClimateSchedule, ScheduleInput } from '@/lib/api'
import { useDeleteSchedule, useSaveSchedule, useSchedules, useToggleSchedule } from '@/lib/queries'
import {
  DAYS,
  DAY_LETTERS,
  WORKDAYS,
  describeDays,
  describeNextRun,
  describeThreshold,
} from '@/lib/schedule'

const MAX_SCHEDULES = 6
const MIN_BELOW = -10
const MAX_BELOW = 15

const message = (error: unknown) => (error instanceof Error ? error.message : 'La demande a échoué.')

/** Chauffage lancé par votre serveur à heure fixe, éventuellement selon la météo prévue. */
export function ClimateSchedules({ disabled }: { disabled: boolean }) {
  const { data } = useSchedules()
  const toggle = useToggleSchedule()
  const [editing, setEditing] = useState<ClimateSchedule | 'new' | null>(null)
  const [activate, setActivate] = useState<(() => void) | null>(null)

  const next = data
    ?.map((s) => s.next_run_at)
    .filter((at): at is string => at !== null)
    .sort()[0]

  const onToggle = (schedule: ClimateSchedule, enabled: boolean) => {
    const run = () =>
      toggle.mutate(
        { id: schedule.id, enabled },
        { onError: (error) => toast.error(message(error)) },
      )
    if (enabled) setActivate(() => run)
    else run()
  }

  return (
    <Panel>
      <SectionTitle>Chauffage programmé</SectionTitle>
      {next && <p className="mt-0.5 text-sm text-muted">Prochain {describeNextRun(next)}</p>}
      {!data ? (
        <Skeleton className="mt-4 h-16" />
      ) : (
        data.length > 0 && (
          <ul className="mt-2 divide-y divide-line">
            {data.map((schedule) => (
              <li key={schedule.id} className="flex items-center justify-between gap-4 py-3">
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => setEditing(schedule)}
                  aria-label={`Modifier le chauffage de ${schedule.start_time}`}
                  className={clsx('min-w-0 flex-1 text-left', !schedule.enabled && 'text-muted')}
                >
                  <span className="display block text-2xl font-medium tabular-nums">
                    {schedule.start_time}
                  </span>
                  <span className="block text-sm text-muted">
                    {[describeDays(schedule.weekdays), describeThreshold(schedule.below_c)]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                </button>
                <Switch
                  label={`Chauffage de ${schedule.start_time}`}
                  checked={schedule.enabled}
                  disabled={disabled}
                  onChange={(enabled) => onToggle(schedule, enabled)}
                />
              </li>
            ))}
          </ul>
        )
      )}
      {data && data.length < MAX_SCHEDULES && (
        <Button className="mt-4 w-full" disabled={disabled} onClick={() => setEditing('new')}>
          <Plus className="size-4.5" aria-hidden />
          Programmer un chauffage
        </Button>
      )}
      <Sheet
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        title={editing === 'new' ? 'Nouveau chauffage' : 'Modifier le chauffage'}
      >
        {editing !== null && (
          <ScheduleForm
            key={editing === 'new' ? 'new' : editing.id}
            schedule={editing === 'new' ? null : editing}
            onDone={() => setEditing(null)}
          />
        )}
      </Sheet>
      <Sheet
        open={activate !== null}
        onOpenChange={(open) => !open && setActivate(null)}
        title="Programmer le chauffage ?"
        description={GARAGE_WARNING}
      >
        <div className="mt-7 grid gap-2.5 lg:grid-cols-2">
          <Button className="order-2 lg:order-1" onClick={() => setActivate(null)}>
            Annuler
          </Button>
          <Button
            variant="primary"
            className="order-1 lg:order-2"
            onClick={() => {
              activate?.()
              setActivate(null)
            }}
          >
            Programmer
          </Button>
        </div>
      </Sheet>
    </Panel>
  )
}

interface FormProps {
  schedule: ClimateSchedule | null
  onDone: () => void
}

function ScheduleForm({ schedule, onDone }: FormProps) {
  const save = useSaveSchedule()
  const remove = useDeleteSchedule()
  // Une nouvelle programmation s'active : le moteur peut démarrer, cela se confirme.
  const [confirming, setConfirming] = useState<ScheduleInput | null>(null)
  const [time, setTime] = useState(schedule?.start_time ?? '07:30')
  const [days, setDays] = useState<number[]>(schedule?.weekdays ?? WORKDAYS)
  const [cold, setCold] = useState(schedule ? schedule.below_c !== null : true)
  const [below, setBelow] = useState(schedule?.below_c ?? 3)

  const flip = (day: number) =>
    setDays((current) =>
      current.includes(day) ? current.filter((d) => d !== day) : [...current, day].sort(),
    )

  const send = (input: ScheduleInput, confirmed: boolean) =>
    save.mutate(
      { ...input, id: schedule?.id, confirmed },
      {
        onSuccess: () => {
          if (!schedule) toast.success('Chauffage programmé.')
          onDone()
        },
        onError: (error) => toast.error(message(error)),
      },
    )

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const input: ScheduleInput = {
      start_time: time,
      weekdays: days,
      below_c: cold ? below : null,
      enabled: schedule?.enabled ?? true,
    }
    if (schedule) send(input, false)
    else setConfirming(input)
  }

  if (confirming) {
    return (
      <div className="mt-5">
        <p className="font-medium">Programmer le chauffage ?</p>
        <p className="mt-1.5 text-muted">{GARAGE_WARNING}</p>
        <div className="mt-7 grid gap-2.5 lg:grid-cols-2">
          <Button className="order-2 lg:order-1" onClick={() => setConfirming(null)}>
            Retour
          </Button>
          <Button
            variant="primary"
            className="order-1 lg:order-2"
            pending={save.isPending}
            onClick={() => send(confirming, true)}
          >
            Programmer
          </Button>
        </div>
      </div>
    )
  }

  return (
    <form onSubmit={submit} className="mt-5 grid gap-5">
      <Field
        label="Heure de démarrage"
        type="time"
        value={time}
        onChange={(event) => setTime(event.target.value)}
        required
      />
      <fieldset>
        <legend className="mb-2 block text-sm text-muted">Jours</legend>
        <div className="grid grid-cols-7 gap-1.5">
          {DAY_LETTERS.map((letter, day) => (
            <button
              key={DAYS[day]}
              type="button"
              aria-pressed={days.includes(day)}
              aria-label={DAYS[day]}
              onClick={() => flip(day)}
              className={clsx(
                'h-11 rounded-xl text-sm font-medium',
                days.includes(day) ? 'metal' : 'tile text-muted',
              )}
            >
              {letter}
            </button>
          ))}
        </div>
      </fieldset>
      <div className="border-y border-line">
        <SwitchRow label="Seulement s'il fait froid" checked={cold} onChange={setCold} />
        {cold && (
          <div className="flex items-center justify-between gap-4 border-t border-line py-2.5">
            <span>Prévision sous</span>
            <div className="flex items-center gap-1">
              <IconButton
                label="Un degré de moins"
                disabled={below <= MIN_BELOW}
                onClick={() => setBelow((value) => value - 1)}
              >
                <Minus className="size-4.5" aria-hidden />
              </IconButton>
              <output aria-live="polite" className="w-14 text-center font-medium tabular-nums">
                {describeThreshold(below)?.replace('sous ', '')}
              </output>
              <IconButton
                label="Un degré de plus"
                disabled={below >= MAX_BELOW}
                onClick={() => setBelow((value) => value + 1)}
              >
                <Plus className="size-4.5" aria-hidden />
              </IconButton>
            </div>
          </div>
        )}
      </div>
      <div className={clsx('grid gap-2.5', schedule && 'lg:grid-cols-2')}>
        <Button type="submit" variant="primary" pending={save.isPending} disabled={days.length === 0}>
          {schedule ? 'Enregistrer' : 'Programmer'}
        </Button>
        {schedule && (
          <Button
            variant="danger"
            pending={remove.isPending}
            onClick={() =>
              remove.mutate(schedule.id, {
                onSuccess: onDone,
                onError: (error) => toast.error(message(error)),
              })
            }
          >
            Supprimer
          </Button>
        )}
      </div>
    </form>
  )
}
