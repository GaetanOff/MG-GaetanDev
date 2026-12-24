import { createHmac } from 'node:crypto'
import { type Page, expect, test } from '@playwright/test'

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
  const signIn = page.getByRole('button', { name: 'Se connecter' })
  await signIn.click()
  const sentAt = Date.now()
  // Le refus se fait attendre 3 à 5 s, bouton occupé.
  await expect(signIn).toHaveAttribute('aria-busy', 'true')
  await expect(page.getByRole('alert')).toHaveText('Adresse ou mot de passe incorrect.')
  expect(Date.now() - sentAt).toBeGreaterThan(2_500)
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

test('une clé de raccourci se montre une fois, répond à Siri, puis se retire', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Adresse e-mail').fill('proprietaire@example.com')
  await page.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  await page.getByRole('button', { name: 'Se connecter' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
  await page.getByRole('link', { name: 'Réglages' }).first().click()
  await page.getByRole('button', { name: 'Créer une clé' }).click()
  const form = page.getByRole('dialog', { name: 'Nouvelle clé de raccourci' })
  await expect(form.getByRole('switch', { name: 'Déverrouiller' })).not.toBeChecked()
  await form.getByLabel('Mot de passe de MG Companion').fill('un-mot-de-passe-solide')
  await form.getByRole('button', { name: 'Créer la clé' }).click()

  const details = page.getByRole('dialog', { name: 'Votre clé' })
  const header = (await details.getByText(/^Bearer mgc_/).textContent()) ?? ''
  await expect(details.getByText(/\/api\/shortcuts\/commands\/lock$/)).toBeVisible()
  await expect(details.getByText(/commands\/unlock$/)).toHaveCount(0)
  // Elle ne sera plus affichée : un toucher à côté ne doit pas la faire disparaître.
  await page.mouse.click(10, 10)
  await page.keyboard.press('Escape')
  await expect(details).toBeVisible()
  // Ce qu'enverrait l'app Raccourcis : la clé seule.
  const spoken = await page.request.get('/api/shortcuts/status', { headers: { Authorization: header } })
  expect(await spoken.text()).toContain('Carburant : 76 %')
  await details.getByRole('button', { name: 'Terminé' }).click()

  await page.getByRole('button', { name: 'Retirer la clé iPhone' }).click()
  await expect(page.getByText('Clé retirée.')).toBeVisible()
  const revoked = await page.request.get('/api/shortcuts/status', { headers: { Authorization: header } })
  expect(revoked.status()).toBe(401)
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


/** Code TOTP (RFC 6238), celui qu'afficherait l'application d'authentification. */
function totp(secret: string, at = Date.now()): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
  const bits = [...secret].map((c) => alphabet.indexOf(c).toString(2).padStart(5, '0')).join('')
  const key = Buffer.from(bits.match(/.{8}/g)?.map((b) => Number.parseInt(b, 2)) ?? [])
  const counter = Buffer.alloc(8)
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 30_000)))
  const digest = createHmac('sha1', key).update(counter).digest()
  const offset = (digest.at(-1) ?? 0) & 0x0f
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, '0')
}

async function signIn(page: Page) {
  await page.goto('/')
  await page.getByLabel('Adresse e-mail').fill('proprietaire@example.com')
  await page.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
  await page.getByRole('button', { name: 'Se connecter' }).click()
}

test.describe('validation en deux étapes', () => {
  // Elle se reconnecte : le service worker est alors actif, et sous WebKit Playwright ne voit pas ce
  // qui passe par lui. Le vrai script de Cloudflare se chargerait à la place de la simulation.
  test.use({ serviceWorkers: 'block' })

  test('elle s’active, puis protège la connexion', async ({ page }) => {
    test.slow()
    await signIn(page)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await page.getByRole('link', { name: 'Réglages' }).first().click()
    await page.getByRole('button', { name: 'Activer', exact: true }).click()
    const sheet = page.getByRole('dialog', { name: 'Activer la validation en deux étapes' })
    await sheet.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
    await sheet.getByRole('button', { name: 'Continuer' }).click()
    await expect(sheet.getByRole('img', { name: /QR code/ })).toBeVisible()
    await sheet.getByText('Saisir la clé à la main').click()
    const secret = (await sheet.locator('code').innerText()).replaceAll(' ', '')
    await sheet.getByLabel(/Code à 6 chiffres/).fill('000000')
    await sheet.getByRole('button', { name: 'Activer' }).click()
    await expect(sheet.getByRole('alert')).toContainText('Code incorrect')
    await sheet.getByLabel(/Code à 6 chiffres/).fill(totp(secret))
    await sheet.getByRole('button', { name: 'Activer' }).click()
    const list = sheet.getByRole('list', { name: 'Codes de secours' })
    await expect(list.getByRole('listitem')).toHaveCount(10)
    const codes = await list.getByRole('listitem').allInnerTexts()
    expect(codes).toHaveLength(10)
    await page.mouse.click(10, 10)
    await page.keyboard.press('Escape')
    await expect(list).toBeVisible()
    await sheet.getByRole('button', { name: "C'est noté" }).click()
    await expect(page.getByText('Il reste 10 codes de secours.', { exact: false })).toBeVisible()

    await page.getByRole('button', { name: 'Se déconnecter' }).click()
    await signIn(page)
    const code = page.getByLabel('Code à 6 chiffres')
    await expect(code).toBeFocused()
    // Le code juste suivant : celui de l'activation ne resservira pas.
    await code.fill(totp(secret, Date.now() + 30_000))
    await page.getByRole('button', { name: 'Valider' }).click()
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()

    await page.getByRole('link', { name: 'Réglages' }).first().click()
    await page.getByRole('button', { name: 'Désactiver', exact: true }).click()
    const off = page.getByRole('dialog', { name: /Désactiver la validation/ })
    await off.getByLabel('Mot de passe').fill('un-mot-de-passe-solide')
    await off.getByLabel(/code de secours/).fill(codes[0] ?? '')
    await off.getByRole('button', { name: 'Désactiver' }).click()
    await expect(page.getByRole('button', { name: 'Activer', exact: true })).toBeVisible()
  })
})
