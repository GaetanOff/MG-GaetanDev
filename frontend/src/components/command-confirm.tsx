import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Sheet } from '@/components/ui/sheet'
import { useCommandCenter } from '@/lib/command-center'
import { type CommandRequest, usePreferences } from '@/lib/queries'

interface Prompt {
  title: string
  description: string
  action: string
}

const GARAGE_WARNING =
  "Le moteur peut démarrer : n'utilisez jamais cette commande dans un garage fermé."

function promptFor({ type, params }: CommandRequest, fanFirst: boolean): Prompt | null {
  if (type === 'unlock') {
    return {
      title: 'Déverrouiller la voiture ?',
      description: "N'importe qui pourra l'ouvrir. Assurez-vous d'être à proximité.",
      action: 'Déverrouiller',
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
  const [pending, setPending] = useState<CommandRequest | null>(null)
  const [open, setOpen] = useState(false)
  const fanFirst = preferences?.fan_before_climate ?? false
  const prompt = pending && promptFor(pending, fanFirst)

  const run = (request: CommandRequest) => {
    if (!promptFor(request, fanFirst)) {
      void send(request)
      return
    }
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
