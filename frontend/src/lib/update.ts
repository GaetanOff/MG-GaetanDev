import { toast } from 'sonner'
import { registerSW } from 'virtual:pwa-register'

const CHECK_INTERVAL_MS = 60 * 60_000

let waiting = false
let activate: ((reload?: boolean) => Promise<void>) | null = null

/** Passe à la nouvelle version si elle est prête, sinon recharge simplement la page. */
export async function reloadApp(): Promise<void> {
  const registration = await navigator.serviceWorker?.getRegistration().catch(() => undefined)
  await registration?.update().catch(() => undefined)
  if ((waiting || registration?.waiting) && activate) await activate(true)
  else window.location.reload()
}

/**
 * Une application installée reste ouverte des jours : sans cela, elle ne chercherait jamais de
 * nouvelle version.
 */
export function watchForUpdates(): void {
  activate = registerSW({
    onNeedRefresh: () => {
      waiting = true
      toast('Une nouvelle version est prête.', {
        id: 'mise-a-jour',
        duration: Infinity,
        action: { label: 'Mettre à jour', onClick: () => void reloadApp() },
      })
    },
    onRegisteredSW: (_url, registration) => {
      if (!registration) return
      const check = () => {
        if (document.visibilityState === 'visible') registration.update().catch(() => undefined)
      }
      setInterval(check, CHECK_INTERVAL_MS)
      document.addEventListener('visibilitychange', check)
    },
  })
}
