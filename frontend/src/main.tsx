import { QueryClientProvider } from '@tanstack/react-query'
import { MotionConfig } from 'motion/react'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { Toaster } from 'sonner'
import { App } from '@/app'
import { queryClient } from '@/lib/queries'
import { watchForUpdates } from '@/lib/update'
import { watchViewport } from '@/lib/viewport'
import './styles.css'

watchForUpdates()
watchViewport()

const root = document.getElementById('root')
if (!root) throw new Error('#root introuvable')

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">
        <App />
      </MotionConfig>
      <Toaster
        theme="dark"
        position="top-center"
        offset="calc(env(safe-area-inset-top, 0px) + 4rem)"
        // Côté par côté : une valeur seule s'appliquerait aussi à gauche et à droite.
        mobileOffset={{
          top: 'calc(var(--safe-top) + 4rem)',
          left: 'max(1.25rem, var(--safe-left))',
          right: 'max(1.25rem, var(--safe-right))',
        }}
        toastOptions={{
          style: {
            background: 'var(--color-raised)',
            border: 'none',
            borderRadius: '1rem',
            boxShadow: 'inset 0 1px 0 rgb(255 255 255 / 0.07), 0 16px 40px rgb(0 0 0 / 0.5)',
            color: 'var(--color-text)',
            fontFamily: 'var(--font-sans)',
            fontSize: 'var(--text-sm)',
          },
        }}
      />
    </QueryClientProvider>
  </StrictMode>,
)
