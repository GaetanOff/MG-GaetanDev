import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, createContext, use, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { ApiError, type Command, isCommandActive } from '@/lib/api'
import { commandLabel } from '@/lib/commands'
import { usePasswordGate } from '@/lib/password-gate'
import {
  type CommandRequest,
  keys,
  useCommand,
  newKey,
  useDashboard,
  useLostCommand,
  useSendCommand,
} from '@/lib/queries'

interface CommandCenter {
  /** Dernière commande suivie, jusqu'à ce qu'on la ferme. */
  command: Command | null
  /** Commande partie, dont le serveur n'a pas encore accusé réception. */
  sending: string | null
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
const LOST_TOAST = 'commande-perdue'

interface LostCommand {
  key: string
  label: string
}

export function CommandCenterProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const { data: dashboard } = useDashboard()
  const { send: submit, isPending } = useSendCommand()
  const [trackedId, setTrackedId] = useState<string | null>(null)
  const [flash, setFlash] = useState(0)
  const [sending, setSending] = useState<string | null>(null)
  const { data: tracked } = useCommand(trackedId)

  // Une commande lancée depuis un autre appareil est suivie ici aussi.
  const remoteId = dashboard?.active_command?.id
  useEffect(() => {
    if (remoteId) setTrackedId(remoteId)
  }, [remoteId])

  const [lost, setLost] = useState<LostCommand | null>(null)
  const { data: found } = useLostCommand(lost?.key ?? null)
  useEffect(() => {
    if (!lost || found === undefined) return
    toast.dismiss(LOST_TOAST)
    setLost(null)
    if (found) setTrackedId(found.id)
    else toast.error(`${lost.label} : commande non envoyée`, { description: 'Votre serveur ne l’a pas reçue.' })
    client.invalidateQueries({ queryKey: keys.dashboard })
  }, [client, lost, found])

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

  const inFlight = useRef(false)
  const guard = usePasswordGate()
  const busy = isPending || lost !== null || isCommandActive(command)
  const value = useMemo<CommandCenter>(
    () => ({
      command,
      sending,
      busy,
      flash,
      dismiss: () => setTrackedId(null),
      send: async (request) => {
        // `busy` ne change qu'au prochain affichage : deux touchers rapides passeraient.
        if (inFlight.current) return
        inFlight.current = true
        const key = newKey()
        const label = commandLabel({ type: request.type, params: request.params ?? {} })
        setTrackedId(null)
        setSending(label)
        try {
          const created = await guard(() => submit({ ...request, key }))
          setTrackedId(created.id)
        } catch (error) {
          if (error instanceof ApiError && error.isOutcomeUnknown) {
            setLost({ key, label })
            toast.warning(`${label} : issue inconnue`, {
              id: LOST_TOAST,
              duration: Infinity,
              description:
                'La commande a peut-être été reçue. Vérification dès que votre serveur répond.',
            })
            return
          }
          if (error instanceof ApiError && error.code === 'password_required') return
          toast.error(`${label} : commande non envoyée`, {
            description: error instanceof Error ? error.message : undefined,
          })
        } finally {
          inFlight.current = false
          setSending(null)
        }
      },
    }),
    [command, sending, busy, flash, submit, guard],
  )

  return <Context value={value}>{children}</Context>
}
