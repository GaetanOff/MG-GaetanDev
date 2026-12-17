/// <reference lib="webworker" />
import { cleanupOutdatedCaches, createHandlerBoundToURL, precacheAndRoute } from 'workbox-precaching'
import { NavigationRoute, registerRoute } from 'workbox-routing'
import { readPushPayload } from './lib/push-payload'

declare const self: ServiceWorkerGlobalScope

// Seuls les fichiers de l'application sont mis en cache. Les données du véhicule ne le sont
// jamais : une position ou un état de verrouillage périmé serait trompeur.
precacheAndRoute(self.__WB_MANIFEST)
cleanupOutdatedCaches()
registerRoute(new NavigationRoute(createHandlerBoundToURL('/index.html'), { denylist: [/^\/api\//] }))

self.addEventListener('message', (event) => {
  if (event.data?.type === 'SKIP_WAITING') self.skipWaiting()
})

self.addEventListener('push', (event) => {
  const payload = readPushPayload(event.data?.text())
  event.waitUntil(
    Promise.all([
      self.registration.showNotification(payload.title, {
        body: payload.body,
        tag: payload.tag,
        icon: '/icons/icon-192.png',
        badge: '/icons/badge-96.png',
        data: { url: payload.url },
      }),
      // Pastille de l'icône : iOS l'accepte pour une application installée et autorisée.
      payload.badge !== undefined && 'setAppBadge' in self.navigator
        ? self.navigator.setAppBadge(payload.badge).catch(() => undefined)
        : undefined,
    ]),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = new URL(event.notification.data?.url ?? '/', self.location.origin)
  if (url.origin !== self.location.origin) return
  event.waitUntil(
    (async () => {
      const [client] = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      if (!client) return self.clients.openWindow(url)
      await client.focus()
      return client.navigate(url)
    })(),
  )
})
