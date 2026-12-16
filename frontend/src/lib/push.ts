import { del, post } from '@/lib/api'

export type PushSupport =
  | 'ready'
  | 'subscribed'
  /** L'appareil est abonné, mais le serveur n'a pas pu le confirmer. */
  | 'unconfirmed'
  | 'denied'
  /** iOS n'autorise les notifications qu'une fois l'app sur l'écran d'accueil. */
  | 'install-first'
  | 'unsupported'

const isIos = () =>
  /iPhone|iPad|iPod/.test(navigator.userAgent) ||
  // iPadOS se présente comme un Mac.
  (navigator.userAgent.includes('Macintosh') && navigator.maxTouchPoints > 1)

export const isStandalone = () =>
  window.matchMedia('(display-mode: standalone)').matches ||
  (navigator as { standalone?: boolean }).standalone === true

export const canInstallOnIos = () => isIos() && !isStandalone()

export async function getPushSupport(): Promise<PushSupport> {
  if (canInstallOnIos()) return 'install-first'
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return 'unsupported'
  if (Notification.permission === 'denied') return 'denied'
  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  if (!subscription) return 'ready'
  return (await register(subscription)) ? 'subscribed' : 'unconfirmed'
}

/**
 * Redonne l'abonnement au serveur, qui a pu l'oublier : base restaurée, ou service de notification
 * momentanément en erreur. Safari ne prévient pas quand un abonnement change.
 */
async function register(subscription: PushSubscription): Promise<boolean> {
  const { endpoint, keys } = subscription.toJSON()
  return post('/notifications/push', { endpoint, keys }).then(
    () => true,
    () => false,
  )
}

/** À chaque ouverture, sans rien demander à l'utilisateur. */
export async function refreshPushSubscription(): Promise<void> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return
  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  if (subscription) await register(subscription)
}

function decodeKey(key: string): Uint8Array<ArrayBuffer> {
  const base64 = key.replace(/-/g, '+').replace(/_/g, '/')
  return Uint8Array.from(atob(base64), (char) => char.charCodeAt(0))
}

/** À appeler directement depuis un clic : iOS refuse sinon. */
export async function subscribeToPush(publicKey: string): Promise<PushSupport> {
  if ((await Notification.requestPermission()) !== 'granted') return 'denied'
  const registration = await navigator.serviceWorker.ready
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: decodeKey(publicKey),
  })
  const { endpoint, keys } = subscription.toJSON()
  try {
    await post('/notifications/push', { endpoint, keys })
  } catch (error) {
    await subscription.unsubscribe()
    throw error
  }
  return 'subscribed'
}

export async function unsubscribeFromPush(): Promise<PushSupport> {
  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  if (subscription) {
    await del('/notifications/push', { endpoint: subscription.endpoint })
    await subscription.unsubscribe()
  }
  return 'ready'
}
