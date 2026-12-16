import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import { defineConfig } from 'vitest/config'

const api = process.env.MGC_API ?? 'http://127.0.0.1:8010'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      strategies: 'injectManifest',
      srcDir: 'src',
      filename: 'sw.ts',
      registerType: 'prompt',
      injectRegister: false,
      injectManifest: {
        globPatterns: ['**/*.{js,css,html,woff2,webp,png}'],
        // La carte ne sert qu'en ligne : inutile de la télécharger à l'installation.
        globIgnores: ['**/location-*', '**/maplibre-*'],
      },
      manifest: {
        id: '/',
        name: 'MG Companion',
        short_name: 'MG Companion',
        description: 'Your MG, Your Control.',
        lang: 'fr',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        orientation: 'any',
        background_color: '#101214',
        theme_color: '#101214',
        categories: ['utilities'],
        icons: [
          { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
          {
            src: '/icons/maskable-512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'maskable',
          },
        ],
        shortcuts: [
          { name: 'Télécommandes', url: '/commandes' },
          { name: 'Localisation', url: '/localisation' },
        ],
      },
    }),
  ],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: { port: 5173, proxy: { '/api': { target: api } } },
  preview: { port: 4173, proxy: { '/api': { target: api } } },
  build: { target: 'es2022', chunkSizeWarningLimit: 1200 },
  // À l'ouest de Greenwich, pour attraper les dates lues en UTC.
  test: { environment: 'jsdom', env: { TZ: 'America/New_York' }, include: ['src/**/*.test.{ts,tsx}'] },
})
