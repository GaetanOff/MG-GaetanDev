import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Sheet } from '@/components/ui/sheet'
import type { CommandParams, VehicleValues } from '@/lib/api'
import { useCommandCenter } from '@/lib/command-center'
import { type CommandRequest, useDashboard, usePreferences } from '@/lib/queries'

export interface Prompt {
  title: string
  description: string
  action: string
}

export const GARAGE_WARNING =
  "Le moteur peut démarrer : n'utilisez jamais cette commande dans un garage fermé."

type Seats = Pick<VehicleValues, 'seat_heat_left' | 'seat_heat_right'>

/** Une commande règle les deux sièges : seul un siège qui s'allume demande confirmation. */
export function seatPrompt({ left, right }: CommandParams, now: Seats): Prompt | null {
  const driver = !!left && !now.seat_heat_left
  const passenger = !!right && !now.seat_heat_right
  if (!driver && !passenger) return null
  if (driver && passenger) {
    return {
      title: 'Chauffer les deux sièges ?',
      description: 'Les sièges conducteur et passager vont chauffer.',
      action: 'Chauffer les sièges',
    }
  }
  const [seat, other, otherOn] = driver
    ? ['conducteur', 'passager', right]
    : ['passager', 'conducteur', left]
  return {
    title: `Chauffer le siège ${seat} ?`,
    description: `Le siège ${other} ${otherOn ? 'continue de chauffer' : 'reste éteint'}.`,
    action: 'Chauffer le siège',
  }
}

function promptFor(
  { type, params }: CommandRequest,
  fanFirst: boolean,
  seats: Seats,
): Prompt | null {
  if (type === 'seat_heat') return seatPrompt(params ?? {}, seats)
  if (type === 'unlock') {
    return {
      title: 'Déverrouiller la voiture ?',
      description: "N'importe qui pourra l'ouvrir. Assurez-vous d'être à proximité.",
      action: 'Déverrouiller',
    }
  }
  if (type === 'climate_stop') {
    return {
      title: 'Arrêter la climatisation ?',
      description: "Le chauffage, le froid ou la ventilation s'arrêtera dans la voiture.",
      action: 'Arrêter',
    }
  }
  if (type === 'climate_start') {
    const [title, action] = {
      heat: ['Démarrer le chauffage ?', 'Démarrer le chauffage'],
      cool: ['Démarrer la climatisation ?', 'Démarrer la climatisation'],
      fan: ['Démarrer la ventilation ?', 'Démarrer la ventilation'],
      defrost: ['Dégivrer le pare-brise ?', 'Dégivrer'],
    }[params?.mode ?? 'fan'] as [string, string]
    const twoSteps = fanFirst && (params?.mode === 'heat' || params?.mode === 'cool')
    return {
      title,
      action,
      description: `${GARAGE_WARNING}${twoSteps ? ' La ventilation part en premier, puis la température change : comptez une trentaine de secondes.' : ''}`,
    }
  }
  if (type === 'find_car') {
    return params?.horn
      ? {
          title: 'Klaxonner et allumer les feux ?',
          description: 'Le klaxon retentira là où la voiture est garée.',
          action: 'Klaxonner',
        }
      : {
          title: 'Faire clignoter les feux ?',
          description: 'Les feux s’allumeront là où la voiture est garée.',
          action: 'Faire clignoter',
        }
  }
  return null
}

/** Envoie une commande, après confirmation si elle est sensible. */
export function useConfirmedCommand() {
  const { send, busy } = useCommandCenter()
  const { data: preferences } = usePreferences()
  const { data: dashboard } = useDashboard()
  const [prompt, setPrompt] = useState<Prompt | null>(null)
  const [pending, setPending] = useState<CommandRequest | null>(null)
  const [open, setOpen] = useState(false)
  const fanFirst = preferences?.fan_before_climate ?? false

  const run = (request: CommandRequest) => {
    // Figé à l'ouverture : un relevé qui arrive entre-temps ne change pas la question posée.
    const question = promptFor(request, fanFirst, dashboard?.vehicle?.values ?? {})
    if (!question) {
      void send(request)
      return
    }
    setPrompt(question)
    setPending(request)
    setOpen(true)
  }

  const sheet = prompt && pending && (
    <Sheet open={open} onOpenChange={setOpen} title={prompt.title} description={prompt.description}>
      <div className="mt-7 grid gap-2.5 lg:grid-cols-2">
        {/* Premier dans l'ordre du focus : une touche Entrée de trop ne déverrouille rien. */}
        <Button className="order-2 lg:order-1" onClick={() => setOpen(false)}>
          Annuler
        </Button>
        <Button
          variant="primary"
          className="order-1 lg:order-2"
          disabled={busy}
          onClick={() => {
            setOpen(false)
            void send(pending)
          }}
        >
          {prompt.action}
        </Button>
      </div>
    </Sheet>
  )

  return { run, busy, sheet }
}
