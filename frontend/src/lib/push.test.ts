import { afterEach, describe, expect, it, vi } from 'vitest'
import { getPushSupport } from '@/lib/push'
import { readPushPayload } from '@/lib/push-payload'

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

describe('contenu d’une notification', () => {
  it('affiche toujours quelque chose', () => {
    for (const text of [undefined, '', 'texte', '{}', 'null', '[1]', '{"title":""}']) {
      const payload = readPushPayload(text)
      expect(payload.title).toBe('MG Companion')
      expect(payload.body).not.toBe('')
    }
    expect(readPushPayload('{"title":"A","body":"B","url":"/x","tag":"t"}')).toEqual({
      title: 'A',
      body: 'B',
      url: '/x',
      tag: 't',
    })
  })

  it('ne garde de la pastille qu’un nombre entier positif', () => {
    const base = '"title":"A","body":"B","url":"/","tag":"t"'
    expect(readPushPayload(`{${base},"badge":3}`).badge).toBe(3)
    expect(readPushPayload(`{${base},"badge":0}`).badge).toBe(0)
    for (const wrong of ['-1', '1.5', '"3"', 'null']) {
      expect(readPushPayload(`{${base},"badge":${wrong}}`)).not.toHaveProperty('badge')
    }
  })
})
