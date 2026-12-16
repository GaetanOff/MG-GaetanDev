import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, createContext, use, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { type Command, isCommandActive } from '@/lib/api'
import { commandLabel } from '@/lib/commands'
import {
  type CommandRequest,
  keys,
  useCommand,
  useDashboard,
  useSendCommand,
} from '@/lib/queries'

interface CommandCenter {
  /** Dernière commande suivie, jusqu'à ce qu'on la ferme. */
  command: Command | null
  busy: boolean
  /** Change à chaque verrouillage ou déverrouillage confirmé : déclenche les clignotants. */
  flash: number
  send: (request: CommandRequest) => Promise<void>
  dismiss: () => void
}

const Context = createContext<CommandCenter | null>(null)

export function useCommandCenter(): CommandCenter {
  const center = use(Context)
  if (!center) throw new Error('CommandCenterProvider manquant')
  return center
}

const SUCCESS_VISIBLE_MS = 5_000

export function CommandCenterProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const { data: dashboard } = useDashboard()
  const { send: submit, isPending } = useSendCommand()
  const [trackedId, setTrackedId] = useState<string | null>(null)
  const [flash, setFlash] = useState(0)
  const { data: tracked } = useCommand(trackedId)

  // Une commande lancée depuis un autre appareil est suivie ici aussi.
  const remoteId = dashboard?.active_command?.id
  useEffect(() => {
    if (remoteId) setTrackedId(remoteId)
  }, [remoteId])

  const command = tracked ?? null
  const finishedId = command && !isCommandActive(command) ? command.id : null
  const confirmed = command?.status === 'confirmed'
  const isLock = command?.type === 'lock' || command?.type === 'unlock'

  useEffect(() => {
    if (!finishedId) return
    client.invalidateQueries({ queryKey: keys.dashboard })
    client.invalidateQueries({ queryKey: keys.history })
    client.invalidateQueries({ queryKey: keys.notifications })
    if (confirmed && isLock) setFlash((count) => count + 1)
    // Un succès s'efface seul. Un échec reste jusqu'à ce qu'on l'ait lu.
    if (!confirmed) return
    const timer = setTimeout(() => setTrackedId(null), SUCCESS_VISIBLE_MS)
    return () => clearTimeout(timer)
  }, [client, finishedId, confirmed, isLock])

  const busy = isPending || isCommandActive(command)
  const value = useMemo<CommandCenter>(
    () => ({
      command,
      busy,
      flash,
      dismiss: () => setTrackedId(null),
      send: async (request) => {
        try {
          const created = await submit(request)
          setTrackedId(created.id)
        } catch (error) {
          toast.error(
            `${commandLabel({ type: request.type, params: request.params ?? {} })} : commande non envoyée`,
            { description: error instanceof Error ? error.message : undefined },
          )
        }
      },
    }),
    [command, busy, flash, submit],
  )

  return <Context value={value}>{children}</Context>
}
