import { afterEach, describe, expect, it, vi } from 'vitest'
import { getPushSupport } from '@/lib/push'

const subscription = {
  toJSON: () => ({ endpoint: 'https://web.push.apple.com/x', keys: { p256dh: 'a', auth: 'b' } }),
}

function install(current: unknown, status: number) {
  const registration = { pushManager: { getSubscription: async () => current } }
  vi.stubGlobal('PushManager', class {})
  vi.stubGlobal('Notification', { permission: 'granted' })
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: { getRegistration: async () => registration },
  })
  const fetch = vi.fn(async () => new Response(status === 204 ? null : '{}', { status }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('abonnement aux notifications', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('n’est annoncé actif que si le serveur le confirme', async () => {
    const fetch = install(subscription, 204)
    expect(await getPushSupport()).toBe('subscribed')
    expect(fetch).toHaveBeenCalledOnce()
    install(subscription, 503)
    expect(await getPushSupport()).toBe('unconfirmed')
    install(null, 204)
    expect(await getPushSupport()).toBe('ready')
  })
})
