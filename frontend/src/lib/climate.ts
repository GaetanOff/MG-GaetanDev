import { type ClimateMode, type ClimateState, type Command, isCommandActive } from '@/lib/api'
import { useCommandCenter } from '@/lib/command-center'
import { useJournal } from '@/lib/queries'

/** Ce qui tourne. 'on' : climatisation active, sans savoir si elle chauffe ou refroidit. */
export type ClimateEffect = ClimateMode | 'on'

export const EFFECTS: Record<
  ClimateEffect,
  { title: string; badge: string; value: string; tint: string }
> = {
  heat: {
    title: 'Le chauffage est actif',
    badge: 'Chauffage actif',
    value: 'Chaud',
    tint: 'var(--color-heat)',
  },
  cool: {
    title: 'La climatisation est active',
    badge: 'Climatisation active',
    value: 'Froid',
    tint: 'var(--color-cool)',
  },
  fan: {
    title: 'La ventilation est active',
    badge: 'Ventilation active',
    value: 'Ventilation',
    tint: 'var(--color-accent)',
  },
  defrost: {
    title: 'Le dégivrage est actif',
    badge: 'Dégivrage actif',
    value: 'Dégivrage avant',
    tint: 'var(--color-cool)',
  },
  on: {
    title: 'La climatisation est active',
    badge: 'Climatisation active',
    value: 'Active',
    tint: 'var(--color-accent)',
  },
}

/**
 * MG dit seulement « active », pour le chaud comme pour le froid. La dernière commande confirmée
 * tranche. Si une autre, plus récente, est restée sans réponse, ou si la voiture a été mise en
 * route d'ailleurs, on ne devine pas.
 */
export function climateEffect(
  state: ClimateState | undefined,
  commands: readonly Command[],
): ClimateEffect | null {
  if (state === undefined || state === 'off') return null
  if (state !== 'on') return state
  const last = commands
    .filter(({ type }) => type === 'climate_start' || type === 'climate_stop')
    .filter((command) => command.status !== 'failed' && !isCommandActive(command))
    .reduce<Command | null>(
      (latest, command) =>
        !latest || Date.parse(command.created_at) > Date.parse(latest.created_at) ? command : latest,
      null,
    )
  const mode = last?.status === 'confirmed' ? last.params.mode : undefined
  return mode === 'heat' || mode === 'cool' ? mode : 'on'
}

export function useClimateEffect(state: ClimateState | undefined): ClimateEffect | null {
  const { command } = useCommandCenter()
  const { data } = useJournal('command')
  const past = data?.pages.flat().flatMap((entry) => entry.command ?? []) ?? []
  return climateEffect(state, command ? [command, ...past] : past)
}
