import { defineConfig, devices } from '@playwright/test'

const DEMO = 'http://localhost:4173'
const LIVE = 'http://localhost:4174'

// Un clic donné à WebKit pendant qu'une fenêtre finit de s'ouvrir s'est déjà perdu en CI, sans effet
// sur la page. Chrome garde les animations : elles restent donc testées.
const IPHONE = { ...devices['iPhone 15 Pro'], contextOptions: { reducedMotion: 'reduce' as const } }

// L'API simule une seule voiture : les scénarios se suivent, ils ne se mélangent pas.
export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  timeout: 40_000,
  expect: { timeout: 10_000 },
  reporter: 'list',
  use: { locale: 'fr-FR', timezoneId: 'Europe/Paris', trace: 'retain-on-failure' },
  projects: [
    {
      name: 'iphone-safari',
      testMatch: ['demo.spec.ts', 'pannes.spec.ts'],
      use: { ...IPHONE, baseURL: DEMO },
    },
    {
      name: 'desktop-chrome',
      testMatch: ['demo.spec.ts', 'offline.spec.ts', 'pannes.spec.ts'],
      use: { ...devices['Desktop Chrome'], baseURL: DEMO },
    },
    {
      name: 'live-simule',
      testMatch: 'live.spec.ts',
      use: { ...IPHONE, baseURL: LIVE },
    },
  ],
  webServer: [
    {
      command: 'uv run python -m tests.serve_e2e demo',
      cwd: '../backend',
      url: `${DEMO}/api/health`,
      timeout: 60_000,
    },
    {
      command: 'uv run python -m tests.serve_e2e live',
      cwd: '../backend',
      url: `${LIVE}/api/health`,
      timeout: 60_000,
    },
  ],
})
