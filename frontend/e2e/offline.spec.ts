import { expect, test } from '@playwright/test'

test('l’application installée s’ouvre hors ligne, sans données périmées', async ({
  page,
  context,
}) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Ouvrir la démo' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
  await page.evaluate(() => navigator.serviceWorker.ready)
  await page.reload()
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null)

  const cached = await page.evaluate(async () => {
    const names = await caches.keys()
    const requests = await Promise.all(names.map(async (n) => (await caches.open(n)).keys()))
    return requests.flat().map((request) => new URL(request.url).pathname)
  })
  expect(cached.length).toBeGreaterThan(15)
  expect(cached.filter((path) => path.startsWith('/api'))).toEqual([])

  await context.setOffline(true)
  await page.reload()
  await expect(page.getByText('Votre serveur est injoignable')).toBeVisible()
  await context.setOffline(false)
  await page.getByRole('button', { name: 'Réessayer' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
})

test('le manifeste permet l’installation', async ({ request }) => {
  const manifest = await (await request.get('/manifest.webmanifest')).json()
  expect(manifest).toMatchObject({ display: 'standalone', start_url: '/', lang: 'fr' })
  for (const icon of manifest.icons) {
    expect((await request.get(icon.src)).headers()['content-type']).toBe('image/png')
  }
})
