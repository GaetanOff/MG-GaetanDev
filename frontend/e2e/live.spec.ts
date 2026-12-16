import { expect, test } from '@playwright/test'

// Mode réel, relié à la passerelle MG simulée de backend/tests/fake_gateway.py.
test('du premier accès à la première commande', async ({ page }) => {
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
  await expect(page.getByRole('alert')).toContainText('MG refuse ces identifiants')
  await page.getByLabel('Mot de passe MG').fill('MotDePasse2026')
  await page.getByRole('button', { name: 'Relier le compte' }).click()
  await expect(page.getByText('co•••@example.com')).toBeVisible()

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
