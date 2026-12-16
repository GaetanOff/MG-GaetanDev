import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster, toast } from 'sonner'
import { registerSW } from 'virtual:pwa-register'
import { App } from '@/app'
import { queryClient } from '@/lib/queries'
import './styles.css'

const updateApp = registerSW({
  onNeedRefresh: () =>
    toast('Une nouvelle version est prête.', {
      duration: Infinity,
      action: { label: 'Mettre à jour', onClick: () => void updateApp(true) },
    }),
})

const root = document.getElementById('root')
if (!root) throw new Error('#root introuvable')

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
      <Toaster
        theme="dark"
        position="top-center"
        offset="calc(env(safe-area-inset-top, 0px) + 4rem)"
        mobileOffset="calc(env(safe-area-inset-top, 0px) + 4rem)"
        toastOptions={{
          style: {
            background: 'var(--color-raised)',
            border: 'none',
            color: 'var(--color-text)',
            fontFamily: 'var(--font-sans)',
            fontSize: '0.9375rem',
          },
        }}
      />
    </QueryClientProvider>
  </StrictMode>,
)
