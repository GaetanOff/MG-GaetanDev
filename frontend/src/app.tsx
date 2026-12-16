import { lazy, useEffect, useMemo } from 'react'
import { RouterProvider, createBrowserRouter } from 'react-router'
import { Shell } from '@/components/shell'
import { LoadError, Message } from '@/components/ui/states'
import { Button, ButtonLink } from '@/components/ui/button'
import { Unavailable } from '@/components/unavailable'
import { VehicleStage } from '@/components/vehicle/vehicle-stage'
import type { User } from '@/lib/api'
import { CommandCenterProvider } from '@/lib/command-center'
import { PasswordGate } from '@/lib/password-gate'
import { refreshPushSubscription } from '@/lib/push'
import { useUser } from '@/lib/queries'
import { reloadApp } from '@/lib/update'
import { CommandsPage } from '@/pages/commands'
import { DashboardPage } from '@/pages/dashboard'
import { HistoryPage } from '@/pages/history'
import { LocationPage } from '@/pages/location'
import { LoginPage } from '@/pages/login'
import { SettingsPage } from '@/pages/settings'

// Les graphiques pèsent lourd : chargés seulement sur leur page.
const StatsPage = lazy(() =>
  import('@/pages/stats').then(
    (m) => ({ default: m.StatsPage }),
    () => ({ default: () => <Unavailable title="Les statistiques ne se chargent pas" /> }),
  ),
)

export function App() {
  const { data: user, error, refetch, isPending } = useUser()
  if (isPending) return <Starting />
  if (error) {
    return (
      <main className="page-x pt-[calc(var(--safe-top)+3rem)]">
        <LoadError error={error} onRetry={() => refetch()} />
      </main>
    )
  }
  return user ? <SignedIn key={user.email} user={user} /> : <LoginPage />
}

function SignedIn({ user }: { user: User }) {
  const router = useMemo(
    () =>
      createBrowserRouter([
        {
          element: <Shell user={user} />,
          errorElement: <Crash />,
          children: [
            { index: true, element: <DashboardPage /> },
            { path: 'commandes', element: <CommandsPage /> },
            { path: 'statistiques', element: <StatsPage /> },
            { path: 'localisation', element: <LocationPage /> },
            { path: 'historique', element: <HistoryPage /> },
            { path: 'reglages', element: <SettingsPage user={user} /> },
            {
              path: '*',
              element: (
                <Message
                  title="Cette page n'existe pas"
                  action={<ButtonLink href="/">Retour à la voiture</ButtonLink>}
                />
              ),
            },
          ],
        },
      ]),
    [user],
  )
  useEffect(() => {
    refreshPushSubscription().catch(() => undefined)
  }, [])
  return (
    <PasswordGate>
      <CommandCenterProvider>
        <RouterProvider router={router} />
      </CommandCenterProvider>
    </PasswordGate>
  )
}

function Starting() {
  return (
    <main role="status" className="grid min-h-dvh place-content-center px-5 text-center text-muted">
      <VehicleStage dimmed className="w-[min(92vw,40rem)]" />
      <p>Connexion à votre serveur…</p>
    </main>
  )
}

function Crash() {
  return (
    <main className="page-x pt-[calc(var(--safe-top)+3rem)]">
      <Message
        title="L'affichage a rencontré une erreur"
        action={<Button onClick={() => void reloadApp()}>Recharger l'application</Button>}
      >
        Rechargez pour continuer. Si une commande était en cours, vérifiez son issue dans l'historique.
      </Message>
    </main>
  )
}
