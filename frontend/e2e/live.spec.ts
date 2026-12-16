import { expect, test } from '@playwright/test'

// Remplace le script de Cloudflare. Il délivre des jetons que le serveur de test n'accepte
// qu'une fois, comme les vrais.
const TURNSTILE_STUB = `
  window.turnstile = {
    render(container, options) {
      container.textContent = 'Vérification simulée'
      setTimeout(() => options.callback('jeton-' + crypto.randomUUID()), 300)
      return 'widget'
    },
    remove() {},
  }
`

test.beforeEach(async ({ page }) => {
  await page.route('https://challenges.cloudflare.com/**', (route) =>
    route.fulfill({ contentType: 'text/javascript', body: TURNSTILE_STUB }),
  )
})

test('sans Turnstile, la connexion reste fermée et le dit', async ({ page }) => {
  await page.unroute('https://challenges.cloudflare.com/**')
  await page.route('https://challenges.cloudflare.com/**', (route) => route.abort())
  await page.goto('/')
  await expect(page.getByText('La vérification anti-robot ne se charge pas.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Se connecter' })).toBeDisabled()
})

// Mode réel, relié à la passerelle MG simulée de backend/tests/fake_gateway.py.
test('du premier accès à la première commande', async ({ page }) => {
  test.slow()
  await page.goto('/')
  await page.getByLabel('Adresse e-mail').fill('proprietaire@example.com')
  await page.getByLabel('Mot de passe').fill('mauvais-mot-de-passe')
  await page.getByRole('button', { name: 'Se connecter' }).click()
  await expect(page.getByRole('alert')).toHaveText('Adresse ou mot de passe incorrect.')
  await page.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  await page.getByRole('button', { name: 'Se connecter' }).click()

  await expect(page.getByRole('heading', { name: 'Reliez votre compte MG' })).toBeVisible()
  await expect(page.getByText('Mode démo')).toHaveCount(0)
  await page.getByRole('link', { name: 'Configurer le compte' }).click()

  await page.getByLabel('Adresse e-mail ou téléphone').fill('conducteur@example.com')
  await page.getByLabel('Mot de passe MG').fill('mauvais')
  await page.getByRole('button', { name: 'Relier le compte' }).click()
  // Plusieurs allers-retours chiffrés : long sur une machine chargée.
  await expect(page.getByRole('alert')).toContainText('MG refuse ces identifiants', {
    timeout: 30_000,
  })
  await page.getByLabel('Mot de passe MG').fill('MotDePasse2026')
  await page.getByRole('button', { name: 'Relier le compte' }).click()
  // Connexion à MG puis lecture du véhicule : plusieurs allers-retours.
  await expect(page.getByText('co•••@example.com')).toBeVisible({ timeout: 30_000 })

  await page.getByRole('link', { name: 'Voiture', exact: true }).click()
  await expect(page.getByText('643', { exact: true })).toBeVisible()
  await expect(page.getByRole('meter', { name: 'Niveau de carburant' })).toHaveAttribute(
    'aria-valuenow',
    '76',
  )

  await page.getByRole('button', { name: 'Déverrouiller' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Déverrouiller' }).click()
  await expect(page.getByText('La voiture est déverrouillée.')).toBeVisible()
  await expect(page.getByText('Déverrouillée', { exact: true })).toBeVisible()
})

test('le mot de passe peut protéger le déverrouillage', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Adresse e-mail').fill('proprietaire@example.com')
  await page.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  await page.getByRole('button', { name: 'Se connecter' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
  await page.getByRole('button', { name: 'Verrouiller', exact: true }).click()
  await expect(page.getByText('La voiture est verrouillée.')).toBeVisible()
  await page.getByRole('link', { name: 'Réglages' }).first().click()
  const toggle = page.getByRole('switch', { name: 'Mot de passe pour déverrouiller' })
  const saved = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.ok())
  await toggle.click()
  await saved
  await page.getByRole('link', { name: 'Voiture', exact: true }).click()
  await page.getByRole('button', { name: 'Déverrouiller' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Déverrouiller' }).click()
  const gate = page.getByRole('dialog', { name: "Confirmez que c'est vous" })
  await gate.getByLabel('Mot de passe').fill('mauvais')
  await gate.getByRole('button', { name: 'Confirmer' }).click()
  await expect(gate.getByRole('alert')).toHaveText('Le mot de passe est incorrect.')
  await gate.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  await gate.getByRole('button', { name: 'Confirmer' }).click()
  await expect(page.getByText('La voiture est déverrouillée.')).toBeVisible()
  await page.getByRole('link', { name: 'Réglages' }).first().click()
  const lifted = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.ok())
  await toggle.click()
  await lifted
})

test('une fois le compte MG retiré, l’ancien état est signalé et rien n’est commandable', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByLabel('Adresse e-mail').fill('proprietaire@example.com')
  await page.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  await page.getByRole('button', { name: 'Se connecter' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
  await page.getByRole('link', { name: 'Réglages' }).first().click()
  await expect(page.getByText('Cet appareil', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Retirer le compte' }).click()
  await expect(page.getByRole('button', { name: 'Relier le compte' })).toBeVisible()
  await page.getByRole('link', { name: 'Voiture', exact: true }).click()
  await expect(page.getByText(/ces données ne sont plus mises à jour/)).toBeVisible()
  await expect(page.getByRole('button', { name: /errouiller/ })).toBeDisabled()
})

test('le script de Cloudflare ne survit pas à la connexion', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Adresse e-mail').fill('proprietaire@example.com')
  await page.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  expect(await page.evaluate(() => 'turnstile' in window)).toBe(true)
  await page.getByRole('button', { name: 'Se connecter' }).click()
  await expect(page.getByRole('link', { name: 'Réglages' }).first()).toBeVisible()
  expect(await page.evaluate(() => 'turnstile' in window)).toBe(false)
})
