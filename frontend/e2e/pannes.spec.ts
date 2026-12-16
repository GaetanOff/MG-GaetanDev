import { type Page, expect, test } from '@playwright/test'

// Pannes entre le téléphone et le serveur. Sans service worker, que Playwright ne sait pas
// intercepter sous WebKit.
test.use({ serviceWorkers: 'block' })

const API = '**/api/**'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Ouvrir la démo' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
  await page.request.put('/api/demo/scenario', {
    data: { scenario: 'normal' },
    headers: { 'X-MGC-Request': '1' },
  })
  await page.reload()
  await expect(page.getByText('Verrouillée', { exact: true })).toBeVisible()
})

async function unlock(page: Page) {
  await page.getByRole('button', { name: 'Déverrouiller' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Déverrouiller' }).click()
}

test('une commande dont la réponse se perd est retrouvée, pas annoncée « non envoyée »', async ({
  page,
}) => {
  let cut = true
  let posts = 0
  await page.route(API, async (route) => {
    if (!cut) return route.continue()
    if (route.request().method() === 'POST') {
      posts += 1
      await route.fetch() // le serveur l'exécute, la réponse n'arrive jamais
    }
    return route.abort('internetdisconnected')
  })
  await unlock(page)
  await expect(page.getByText('Déverrouillage : issue inconnue')).toBeVisible()
  await expect(page.getByText(/non envoyée/)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Déverrouiller' })).toBeDisabled()
  expect(posts).toBe(3)

  cut = false
  await expect(page.getByText('Déverrouillée', { exact: true })).toBeVisible()
  await expect(page.getByText('Déverrouillage : issue inconnue')).toHaveCount(0)
  const history = await (await page.request.get('/api/history?kind=command&limit=2')).json()
  expect(history[0].command).toMatchObject({ type: 'unlock', status: 'confirmed' })
})

test('une commande jamais reçue est annoncée comme telle, et n’est pas renvoyée', async ({ page }) => {
  let cut = true
  await page.route(API, (route) => (cut ? route.abort('internetdisconnected') : route.continue()))
  await unlock(page)
  await expect(page.getByText('Déverrouillage : issue inconnue')).toBeVisible()
  cut = false
  await expect(page.getByText('Déverrouillage : commande non envoyée')).toBeVisible()
  await expect(page.getByText('Verrouillée', { exact: true })).toBeVisible()
})

for (const [name, answer] of [
  ['réseau coupé', null],
  ['page d’erreur du proxy', { status: 502, contentType: 'text/html', body: '<h1>Bad Gateway</h1>' }],
] as const) {
  test(`serveur injoignable (${name}) : l’écran le dit et ne reste pas « Connectée »`, async ({
    page,
  }) => {
    await page.clock.install()
    await page.reload()
    const status = page.getByRole('banner').getByRole('status')
    await expect(status).toContainText('Connectée')
    await page.route(API, (route) => (answer ? route.fulfill(answer) : route.abort()))
    for (let minute = 0; minute < 10; minute += 1) await page.clock.runFor(60_000)
    await expect(status).toContainText('Serveur injoignable')
    await expect(page.getByText(/reçues il y a \d+ min et ont pu changer/)).toBeVisible()
    await page.unroute(API)
    await page.clock.runFor(70_000)
    await expect(status).toContainText('Connectée')
  })
}

test('l’ancienneté avance même si le serveur répond toujours la même chose', async ({ page }) => {
  const frozen = await (await page.request.get('/api/vehicle')).text()
  await page.clock.install()
  await page.route('**/api/vehicle', (route) =>
    route.fulfill({ contentType: 'application/json', body: frozen }),
  )
  await page.reload()
  const status = page.getByRole('banner').getByRole('status')
  await expect(status).toContainText("à l'instant")
  for (let minute = 0; minute < 12; minute += 1) await page.clock.runFor(60_000)
  await expect(status).toContainText(/il y a 1\d min/)
})

test('une page HTML à la place des données donne un message, pas un chargement sans fin', async ({
  page,
}) => {
  const html = { contentType: 'text/html', body: '<html>maintenance</html>' }
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/auth/me', (route) => route.fulfill(html))
  await page.reload()
  await expect(page.getByText(/Réponse illisible/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Ouvrir la démo' })).toHaveCount(0)
  await page.unroute('**/api/auth/me')

  for (const body of [html.body, '{}', '']) {
    await page.route('**/api/vehicle', (route) => route.fulfill({ ...html, body }))
    await page.goto('/')
    await expect(page.getByText(/Réponse illisible/)).toBeVisible()
    await page.unroute('**/api/vehicle')
  }
  await page.route('**/api/stats**', (route) => route.fulfill({ contentType: 'application/json', body: '{}' }))
  await page.goto('/statistiques')
  await expect(page.getByText(/Réponse illisible/)).toBeVisible()
  expect(errors).toEqual([])
})

test('actualiser relit la voiture, sans message d’erreur', async ({ page }) => {
  const calls: string[] = []
  page.on('request', (r) => calls.push(`${r.method()} ${new URL(r.url()).pathname}`))
  const answered = page.waitForResponse('**/api/vehicle/refresh')
  await page.getByRole('button', { name: 'Actualiser' }).click()
  expect((await answered).ok()).toBe(true)
  await expect
    .poll(() => calls.slice(calls.indexOf('POST /api/vehicle/refresh') + 1))
    .toContain('GET /api/vehicle')
  await expect(page.locator('[data-sonner-toast]')).toHaveCount(0)
})

test('un message occupe la largeur du téléphone, même sous l’encoche', async ({ page, isMobile }) => {
  test.skip(!isMobile, 'mise en page du téléphone')
  await page.evaluate(() => document.documentElement.style.setProperty('--safe-top', '59px'))
  await page.route('**/api/vehicle/refresh', (route) =>
    route.fulfill({ contentType: 'text/html', body: '<html>maintenance</html>' }),
  )
  await page.getByRole('button', { name: 'Actualiser' }).click()
  const message = page.locator('[data-sonner-toast]')
  await expect(message).toContainText('Réponse illisible')
  const width = page.viewportSize()?.width ?? 0
  await expect.poll(async () => (await message.boundingBox())?.width).toBe(width - 40)
})

test('un fichier absent du serveur n’emporte pas toute l’application', async ({ page }) => {
  await page.route(/assets\/(location-map|stats)-.*\.js/, (route) =>
    route.fulfill({ status: 404, contentType: 'application/json', body: '{}' }),
  )
  await page.getByRole('link', { name: 'Carte' }).first().click()
  await expect(page.getByText('La carte ne se charge pas')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Dernière position connue' })).toBeVisible()
  await page.getByRole('link', { name: 'Statistiques' }).first().click()
  await expect(page.getByText('Les statistiques ne se chargent pas')).toBeVisible()
  await page.unrouteAll()
  await page.getByRole('button', { name: 'Recharger' }).click()
  await expect(page.getByRole('heading', { name: 'Distance par jour' })).toBeVisible()
})

test('un serveur lent laisse un message à l’écran, au démarrage et à l’envoi', async ({ page }) => {
  let release = () => {}
  const held = () => new Promise<void>((resolve) => (release = resolve))
  let gate = held()
  await page.route('**/api/auth/me', async (route) => {
    await gate
    await route.continue()
  })
  await page.reload()
  await expect(page.getByText('Connexion à votre serveur…')).toBeVisible()
  release()
  await expect(page.getByText('Verrouillée', { exact: true })).toBeVisible()

  gate = held()
  await page.route('**/api/commands', async (route) => {
    await gate
    await route.continue()
  })
  await unlock(page)
  await expect(page.getByText('Envoi au serveur…')).toBeVisible()
  release()
  await expect(page.getByText('Confirmée', { exact: true })).toBeVisible()
})

test('deux touchers dans la même fraction de seconde n’envoient qu’une commande', async ({ page }) => {
  const posts: string[] = []
  page.on('request', (r) => r.method() === 'POST' && posts.push(r.url()))
  await page.getByRole('button', { name: 'Déverrouiller' }).click()
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Déverrouiller' })
    .evaluate((button: HTMLButtonElement) => {
      button.click()
      button.click()
    })
  await expect(page.getByText('Confirmée', { exact: true })).toBeVisible()
  expect(posts.filter((url) => url.endsWith('/api/commands'))).toHaveLength(1)
  await expect(page.getByText(/non envoyée/)).toHaveCount(0)
})

test('le dialogue s’ouvre sur « Annuler » et rend le focus au bouton', async ({ page }) => {
  const opener = page.getByRole('button', { name: 'Déverrouiller' })
  await opener.click()
  await expect(page.getByRole('button', { name: 'Annuler' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(opener).toBeFocused()
})

test('sans voiture synchronisée, les pages vides l’expliquent', async ({ page }) => {
  const body = JSON.stringify({ error: { code: 'no_vehicle', message: 'Aucune voiture' } })
  const answer = { status: 503, contentType: 'application/json', body }
  await page.route('**/api/stats**', (route) => route.fulfill(answer))
  await page.route('**/api/history**', (route) => route.fulfill(answer))
  for (const path of ['/statistiques', '/historique']) {
    await page.goto(path)
    await expect(page.getByText('Pas encore de données')).toBeVisible()
  }
})
