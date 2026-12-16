import clsx from 'clsx'
import { ChartNoAxesColumn, History, KeyRound, MapPin, RotateCw, Settings } from 'lucide-react'
import { Suspense } from 'react'
import { NavLink, Outlet, ScrollRestoration } from 'react-router'
import { toast } from 'sonner'
import { CommandTracker } from '@/components/command-tracker'
import { ConnectionStatus } from '@/components/connection-status'
import { NotificationsButton } from '@/components/notifications'
import { IconButton } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/states'
import type { User } from '@/lib/api'
import { formatAgo } from '@/lib/format'
import { useServerLink } from '@/lib/freshness'
import { useDashboard, useRefreshVehicle } from '@/lib/queries'

function CarIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden
    >
      <path d="M2 15.5c.5-2 1.8-3 4-3.5l2.4-3.3c.6-.8 1.500-1.200 2.500-1.200h3.700c1.100 0 2.100.5 2.800 1.300l2.100 2.700c1.100.5 1.500 1.300 1.500 2.500v1.500M2 18.500h20" />
    </svg>
  )
}

const NAV = [
  { to: '/', label: 'Voiture', icon: CarIcon },
  { to: '/commandes', label: 'Commandes', icon: KeyRound },
  { to: '/statistiques', label: 'Statistiques', icon: ChartNoAxesColumn },
  { to: '/localisation', label: 'Carte', icon: MapPin },
  { to: '/historique', label: 'Historique', icon: History },
]

export function Shell({ user }: { user: User }) {
  const { lost, receivedAt } = useServerLink()
  return (
    <div className="min-h-dvh lg:pl-56">
      <a
        href="#contenu"
        className="fixed top-2 left-2 z-50 -translate-y-20 rounded-lg bg-accent px-4 py-2 text-bg focus:translate-y-0"
      >
        Aller au contenu
      </a>
      <Sidebar />
      <Header />
      {user.mode === 'demo' && (
        <p className="page-x bg-raised py-1.5 text-center text-xs text-muted lg:text-left">
          <strong className="font-medium text-text">Mode démo.</strong> Voiture et données fictives.
        </p>
      )}
      {lost && (
        <p role="status" className="page-x bg-raised py-1.5 text-center text-xs text-warn">
          Votre serveur est injoignable.
          {receivedAt > 0 &&
            ` Ces données ont été reçues ${formatAgo(new Date(receivedAt).toISOString())} et ont pu changer.`}
        </p>
      )}
      <main
        id="contenu"
        tabIndex={-1}
        className="page-x mx-auto max-w-5xl outline-none pb-[calc(var(--nav-height)+var(--safe-bottom)+2.5rem)] lg:px-12 lg:pb-16"
      >
        <Suspense fallback={<Skeleton className="mt-10 h-64" />}>
          <Outlet />
        </Suspense>
      </main>
      <CommandTracker />
      <BottomNav />
      <ScrollRestoration />
    </div>
  )
}

function Header() {
  const { data } = useDashboard()
  const { lost } = useServerLink()
  const refresh = useRefreshVehicle()
  const syncing = refresh.isPending || data?.connection.status === 'syncing'
  const canRefresh = data && data.connection.status !== 'not_configured'

  return (
    <header className="sticky top-0 z-20 bg-bg/92 pt-[var(--safe-top)] backdrop-blur-sm">
      <div className="page-x mx-auto flex h-14 max-w-5xl items-center justify-between gap-3 lg:h-16 lg:px-12">
        {data ? <ConnectionStatus connection={data.connection} lost={lost} /> : <span />}
        <div className="-mr-2.5 flex">
          {canRefresh && (
            <IconButton
              label="Actualiser"
              disabled={syncing}
              onClick={() =>
                refresh.mutate(undefined, { onError: (error) => toast(error.message) })
              }
            >
              <RotateCw className={clsx('size-5', syncing && 'animate-spin')} aria-hidden />
            </IconButton>
          )}
          <NotificationsButton />
          <NavLink
            to="/reglages"
            aria-label="Réglages"
            title="Réglages"
            className={({ isActive }) =>
              clsx(
                'grid size-11 place-items-center rounded-full transition-colors hover:bg-surface hover:text-text lg:hidden',
                isActive ? 'text-text' : 'text-muted',
              )
            }
          >
            <Settings className="size-5.5" aria-hidden />
          </NavLink>
        </div>
      </div>
    </header>
  )
}

function BottomNav() {
  return (
    <nav
      aria-label="Navigation principale"
      className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-bg pb-[var(--safe-bottom)] lg:hidden"
    >
      <ul className="mx-auto flex h-[var(--nav-height)] max-w-lg px-1">
        {NAV.map(({ to, label, icon: Icon }) => (
          <li key={to} className="flex-1">
            <NavLink
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                clsx(
                  'flex h-full flex-col items-center justify-center gap-1 text-[0.6875rem] leading-none font-medium transition-colors narrow:text-[0.625rem]',
                  isActive ? 'text-text' : 'text-muted',
                )
              }
            >
              <Icon className="size-5.5" aria-hidden />
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

function Sidebar() {
  return (
    <nav
      aria-label="Navigation principale"
      className="fixed inset-y-0 left-0 hidden w-56 flex-col border-r border-line px-3 py-6 lg:flex"
    >
      <p className="px-3 pb-8 font-medium tracking-tight">MG Companion</p>
      <ul className="flex flex-1 flex-col gap-0.5">
        {[...NAV, { to: '/reglages', label: 'Réglages', icon: Settings }].map(
          ({ to, label, icon: Icon }) => (
            <li key={to} className="last:mt-auto">
              <NavLink
                to={to}
                end={to === '/'}
                className={({ isActive }) =>
                  clsx(
                    'flex h-11 items-center gap-3 rounded-lg px-3 text-sm transition-colors',
                    isActive ? 'bg-surface text-text' : 'text-muted hover:text-text',
                  )
                }
              >
                <Icon className="size-5" aria-hidden />
                {label}
              </NavLink>
            </li>
          ),
        )}
      </ul>
    </nav>
  )
}
