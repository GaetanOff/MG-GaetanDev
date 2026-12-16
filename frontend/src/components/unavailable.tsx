import { Button } from '@/components/ui/button'
import { Message } from '@/components/ui/states'
import { reloadApp } from '@/lib/update'

/**
 * Remplace une partie de l'application dont le fichier ne se charge pas : hors ligne, ou après
 * une mise à jour du serveur.
 */
export function Unavailable({ title }: { title: string }) {
  return (
    <div role="alert" className="px-5 lg:px-0">
      <Message title={title} action={<Button onClick={() => void reloadApp()}>Recharger</Button>}>
        Vous êtes hors ligne, ou l'application vient d'être mise à jour sur votre serveur.
      </Message>
    </div>
  )
}
