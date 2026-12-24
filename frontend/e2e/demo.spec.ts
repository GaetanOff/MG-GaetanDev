import AxeBuilder from '@axe-core/playwright'
import { type Page, expect, test } from '@playwright/test'

const PAGES = [
  ['/', 'MG3 Hybrid+'],
  ['/commandes', 'Télécommandes'],
  ['/statistiques', 'Statistiques'],
  ['/localisation', 'Localisation'],
  ['/historique', 'Historique'],
  ['/reglages', 'Réglages'],
] as const

async function setScenario(page: Page, scenario: string) {
  const response = await page.request.put('/api/demo/scenario', {
    data: { scenario },
    headers: { 'X-MGC-Request': '1' },
  })
  expect(response.ok()).toBeTruthy()
}

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Ouvrir la démo' }).click()
  await expect(page.getByRole('heading', { name: 'MG3 Hybrid+' })).toBeVisible()
  await setScenario(page, 'normal')
})

test('chaque page s’affiche sans erreur, sans débordement et reste accessible', async ({ page }) => {
  // Six pages analysées une à une : long sur une machine chargée.
  test.slow()
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const [path, title] of PAGES) {
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
    await expect(page.locator('.skeleton')).toHaveCount(0)
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow, `débordement sur ${path}`).toBeLessThanOrEqual(0)
    const { violations } = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
      .exclude('.maplibregl-map')
      .analyze()
    expect(
      violations.map((v) => `${path} ${v.id} : ${v.nodes.map((n) => n.target).join(', ')}`),
    ).toEqual([])
  }
  expect(errors).toEqual([])
})

test('rien ne déborde sur le plus petit iPhone', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 })
  for (const [path, title] of PAGES) {
    await page.goto(path)
    await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
    await expect(page.locator('.skeleton')).toHaveCount(0)
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow, `débordement sur ${path}`).toBeLessThanOrEqual(0)
  }
})

test('déverrouiller demande confirmation, puis suit la commande jusqu’au bout', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Verrouillée', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Déverrouiller' }).click()
  const dialog = page.getByRole('dialog', { name: 'Déverrouiller la voiture ?' })
  await dialog.getByRole('button', { name: 'Déverrouiller' }).click()

  await expect(page.getByText('En cours', { exact: true })).toBeVisible()
  // Tant que la voiture n'a pas confirmé, l'écran ne change pas d'avis.
  await expect(page.getByText('Verrouillée', { exact: true })).toBeVisible()
  await expect(page.getByText('Confirmée', { exact: true })).toBeVisible()
  await expect(page.getByText('Déverrouillée', { exact: true })).toBeVisible()
})

test('annuler n’envoie rien', async ({ page }) => {
  const sent: string[] = []
  page.on('request', (r) => r.url().endsWith('/api/commands') && sent.push(r.method()))
  await page.goto('/')
  await page.getByRole('button', { name: 'Déverrouiller' }).click()
  await page.getByRole('button', { name: 'Annuler' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(sent).toEqual([])
})

test('le chauffage prévient du risque en garage fermé', async ({ page }) => {
  await page.goto('/commandes')
  await page.getByRole('button', { name: 'Chaud' }).click()
  await expect(page.getByRole('dialog')).toContainText('garage fermé')
  await page.getByRole('button', { name: 'Démarrer le chauffage' }).click()
  await expect(page.getByText('Confirmée', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Le chauffage est actif' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Chaud' })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('link', { name: 'Voiture' }).first().click()
  await expect(page.getByText('Chauffage actif')).toBeVisible()
  await expect(page.locator('[data-climate=heat]')).toBeVisible()
  await page.getByRole('link', { name: 'Commandes' }).first().click()
  await page.getByRole('button', { name: 'Arrêter' }).click()
  const stop = page.getByRole('dialog', { name: 'Arrêter la climatisation ?' })
  await stop.getByRole('button', { name: 'Arrêter' }).click()
  await expect(page.getByText('La climatisation est arrêtée.')).toBeVisible()
})

test('un siège chauffe quand la voiture l’a confirmé, et l’accueil le signale', async ({ page }) => {
  await page.goto('/commandes')
  const driver = page.getByRole('switch', { name: 'Siège conducteur chauffant' })
  const passenger = page.getByRole('switch', { name: 'Siège passager chauffant' })
  await expect(driver).not.toBeChecked()
  await driver.click()
  const dialog = page.getByRole('dialog', { name: 'Chauffer le siège conducteur ?' })
  await expect(dialog).toContainText('Le siège passager reste éteint.')
  await dialog.getByRole('button', { name: 'Chauffer le siège' }).click()
  // Envoyé n'est pas allumé.
  await expect(driver).toContainText('Allumage…')
  await expect(driver).not.toBeChecked()
  await expect(passenger).toContainText('Éteint')
  await expect(driver).toBeChecked()
  await expect(passenger).not.toBeChecked()
  await page.getByRole('link', { name: 'Voiture' }).first().click()
  await expect(page.getByText('Siège conducteur chauffant')).toBeVisible()
  await page.getByRole('link', { name: 'Commandes' }).first().click()
  // Éteindre ne demande rien.
  await driver.click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(driver).not.toBeChecked()
})

test('un échec reste affiché et n’est jamais présenté comme un succès', async ({ page }) => {
  await setScenario(page, 'command_fails')
  await page.goto('/commandes')
  await page.getByRole('button', { name: 'Verrouiller', exact: true }).click()
  await expect(page.getByText('La voiture a refusé la commande.').first()).toBeVisible()
  await page.waitForTimeout(6_000)
  const close = page.getByRole('button', { name: 'Fermer' })
  await expect(close).toBeVisible()
  await close.click()
  await expect(close).toHaveCount(0)
})

test('chaque situation dégradée est nommée', async ({ page }) => {
  const expected = {
    unreachable: 'Voiture injoignable',
    server_error: 'Erreur de communication',
    stale: 'Données anciennes',
    paused: 'En pause',
    open: 'Connectée',
  }
  for (const [scenario, label] of Object.entries(expected)) {
    await setScenario(page, scenario)
    await page.goto('/')
    await expect(page.getByRole('banner').getByRole('status')).toContainText(label)
  }
  await expect(page.getByText('Porte conducteur, coffre et vitre conducteur ouverts').first()).toBeAttached()
})

test('une alerte de la voiture arrive dans les notifications et l’historique', async ({ page }) => {
  await page.goto('/reglages')
  await page.getByRole('radio', { name: 'Alerte de la voiture' }).click()
  await page.getByRole('button', { name: /Notifications/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Notifications' })
  await expect(dialog.getByText('Alerte de la voiture').first()).toBeVisible()
  await expect(dialog.getByText(/Signalé par MG : «/).first()).toBeVisible()
  await page.keyboard.press('Escape')
  await page.goto('/historique')
  await page.getByRole('radio', { name: 'Alertes' }).click()
  await expect(page.getByText('Alerte de la voiture').first()).toBeVisible()
})

test('une notification supprimée quitte la liste mais reste dans l’historique', async ({ page }) => {
  // Reçues avant d'ouvrir la page : une alerte arrivée pendant le comptage le fausserait.
  // Trois, pour que « Tout effacer » reste proposé après une suppression.
  for (let i = 0; i < 3; i++) await setScenario(page, 'alarm')
  await page.goto('/reglages')
  await page.getByRole('button', { name: /Notifications/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Notifications' })
  const remove = dialog.getByRole('button', { name: /Supprimer « Alerte de la voiture/ })
  await expect(remove.first()).toBeVisible()
  const before = await remove.count()
  expect(before).toBeGreaterThanOrEqual(3)
  await remove.first().click()
  await expect(remove).toHaveCount(before - 1)
  await dialog.getByRole('button', { name: 'Tout effacer' }).click()
  await expect(dialog.getByText('Rien à signaler.', { exact: false })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.goto('/historique')
  await page.getByRole('radio', { name: 'Alertes' }).click()
  await expect(page.getByText('Alerte de la voiture').first()).toBeVisible()
})

test('glisser vers le bas ferme la feuille, un petit geste la laisse en place', async ({ page }) => {
  await page.setViewportSize({ width: 393, height: 700 })
  await page.goto('/')
  await page.getByRole('button', { name: /Notifications/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Notifications' })
  const top = async () => Math.round((await dialog.boundingBox())?.y ?? -1)
  // Attend la fin de l'ouverture : la feuille monte depuis le bas.
  await expect.poll(async () => (await top()) === (await page.waitForTimeout(100), await top())).toBe(true)
  const rest = await top()
  const drag = async (distance: number) => {
    await page.mouse.move(196, rest + 40)
    await page.mouse.down()
    await page.mouse.move(196, rest + 40 + distance, { steps: 8 })
    await page.waitForTimeout(150)
    await page.mouse.up()
  }
  await drag(40)
  await expect.poll(top).toBe(rest)
  await drag(160)
  await expect(dialog).toHaveCount(0)
})

test('fermer les notifications ne fait pas bouger la page', async ({ page }) => {
  await page.setViewportSize({ width: 393, height: 700 })
  await page.goto('/historique')
  await expect(page.getByRole('heading', { level: 1, name: 'Historique' })).toBeVisible()
  await expect(page.locator('.skeleton')).toHaveCount(0)
  await page.evaluate(() => window.scrollTo(0, 400))
  expect(await page.evaluate(() => window.scrollY)).toBe(400)
  // Un clic de Playwright ferait lui-même défiler la page jusqu'au bouton.
  const bell = page.getByRole('button', { name: /Notifications/ })
  await bell.dispatchEvent('click')
  await expect(page.getByRole('dialog', { name: 'Notifications' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  // C'est en rendant le focus au bouton que la page remontait.
  await expect(bell).toBeFocused()
  expect(await page.evaluate(() => window.scrollY)).toBe(400)
})

test('la barre de navigation suit l’écran qu’iOS laisse décalé après le clavier', async ({ page }) => {
  await page.setViewportSize({ width: 393, height: 700 })
  await page.goto('/')
  const bar = page.getByRole('navigation').filter({ visible: true })
  const bottom = async () => {
    const box = await bar.boundingBox()
    return Math.round((box?.y ?? 0) + (box?.height ?? 0))
  }
  expect(await bottom()).toBe(700)
  const shift = (offset: number) =>
    page.evaluate((value) => {
      Object.defineProperty(window.visualViewport, 'offsetTop', { value, configurable: true })
      window.visualViewport?.dispatchEvent(new Event('scroll'))
    }, offset)
  await shift(24)
  await expect.poll(bottom).toBe(724)
  await shift(0)
  await expect.poll(bottom).toBe(700)
})

test('les alertes s’activent chez MG depuis les réglages', async ({ page }) => {
  await page.goto('/reglages')
  const button = page.getByRole('button', { name: 'Activer chez MG' })
  await expect(page.getByText(/votre compte MG/)).toBeVisible()
  if (await button.isVisible()) await button.click()
  await expect(page.getByText('Activées : démarrage, anomalies, déplacement.')).toBeVisible()
  await expect(button).toHaveCount(0)
})

test('l’historique se filtre et se prolonge', async ({ page }) => {
  await page.goto('/historique')
  await page.getByRole('radio', { name: 'Trajets' }).click()
  const entries = page.getByRole('listitem').filter({ hasText: 'km' })
  await expect(entries).toHaveCount(30)
  await page.getByRole('button', { name: 'Afficher plus' }).click()
  await expect(entries).toHaveCount(60)
})

test('les préférences sont conservées', async ({ page }) => {
  await page.goto('/reglages')
  const toggle = page.getByRole('switch', { name: 'Afficher la batterie hybride' })
  await expect(toggle).not.toBeChecked()
  const saved = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.ok())
  await toggle.click()
  await saved
  await page.goto('/')
  await expect(page.getByText('Valeur supposée, non vérifiée sur MG3')).toBeVisible()
  await page.request.patch('/api/settings/preferences', {
    data: { show_hybrid_battery: false },
    headers: { 'X-MGC-Request': '1' },
  })
})

test('se déconnecter ferme l’accès', async ({ page }) => {
  await page.goto('/reglages')
  await page.getByRole('button', { name: 'Se déconnecter' }).click()
  await expect(page.getByRole('button', { name: 'Ouvrir la démo' })).toBeVisible()
  expect((await page.request.get('/api/vehicle')).status()).toBe(401)
})

test('programmer le chauffage se confirme, puis s’affiche et se désactive', async ({ page }) => {
  await page.goto('/commandes')
  await page.getByRole('button', { name: 'Programmer un chauffage' }).click()
  const editor = page.getByRole('dialog', { name: 'Nouveau chauffage' })
  await editor.getByLabel('Heure de démarrage').fill('06:45')
  await editor.getByRole('button', { name: 'samedi' }).click()
  await editor.getByRole('button', { name: 'Programmer' }).click()
  // Le moteur peut démarrer : rien n'est enregistré avant la confirmation.
  await expect(editor.getByText(/garage fermé/)).toBeVisible()
  await editor.getByRole('button', { name: 'Programmer' }).click()
  await expect(editor).toBeHidden()

  await expect(page.getByText('Du lundi au samedi · sous 3 °C')).toBeVisible()
  await expect(page.getByText(/^Prochain (aujourd'hui|demain|\w+) à 06:45$/)).toBeVisible()
  const toggle = page.getByRole('switch', { name: 'Chauffage de 06:45' })
  await toggle.click()
  await expect(toggle).not.toBeChecked()
  await toggle.click()
  await page.getByRole('dialog', { name: 'Programmer le chauffage ?' }).getByRole('button', { name: 'Programmer' }).click()
  await expect(toggle).toBeChecked()

  await page.getByRole('button', { name: 'Modifier le chauffage de 06:45' }).click()
  await page.getByRole('dialog', { name: 'Modifier le chauffage' }).getByRole('button', { name: 'Supprimer' }).click()
  await expect(toggle).toBeHidden()
})
