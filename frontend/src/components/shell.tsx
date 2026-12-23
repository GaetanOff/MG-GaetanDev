import clsx from 'clsx'
import { ChartNoAxesColumn, History, KeyRound, MapPin, RotateCw, Settings } from 'lucide-react'
import { Suspense } from 'react'
import { NavLink, Outlet, ScrollRestoration, useLocation } from 'react-router'
import { toast } from 'sonner'
import { CommandTracker } from '@/components/command-tracker'
import { ConnectionStatus } from '@/components/connection-status'
import { NotificationsButton } from '@/components/notifications'
import { IconButton } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/states'
import type { User } from '@/lib/api'
import { useCommandCenter } from '@/lib/command-center'
import { formatAgo } from '@/lib/format'
import { useServerLink } from '@/lib/freshness'
import { useDashboard, useRefreshVehicle } from '@/lib/queries'

/** La voiture de face, phares étirés : le même dessin que l'icône de l'application. */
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
      <path d="M5.2 10.2 6.9 6.1a2.2 2.2 0 0 1 2-1.3h6.2a2.2 2.2 0 0 1 2 1.3l1.7 4.1" />
      <path d="M5.2 10.2C3.7 10.6 3 11.7 3 13.2V16a1.5 1.5 0 0 0 1.5 1.5h15A1.5 1.5 0 0 0 21 16v-2.8c0-1.5-.7-2.6-2.2-3-4.4-.8-9.2-.8-13.6 0Z" />
      <path d="m6.3 13.2 2.7.9M17.7 13.2l-2.7.9M5.7 17.5v1.8M18.3 17.5v1.8" />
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
  const { command, sending } = useCommandCenter()
  return (
    <div className="min-h-dvh lg:pl-60">
      <a
        href="#contenu"
        className="fixed top-2 left-2 z-50 -translate-y-20 rounded-xl bg-accent px-4 py-2 text-bg focus:translate-y-0"
      >
        Aller au contenu
      </a>
      <Sidebar />
      <Header />
      {user.mode === 'demo' && (
        <p className="page-x mx-auto max-w-[80rem] pb-1 text-xs text-muted lg:px-12">
          <strong className="font-medium text-text">Mode démo.</strong> Voiture et données fictives.
        </p>
      )}
      {lost && (
        <p role="status" className="page-x bg-warn/10 py-2 text-center text-xs text-warn">
          Votre serveur est injoignable.
          {receivedAt > 0 &&
            ` Ces données ont été reçues ${formatAgo(new Date(receivedAt).toISOString())} et ont pu changer.`}
        </p>
      )}
      <main
        id="contenu"
        tabIndex={-1}
        className={clsx(
          'page-x mx-auto max-w-[80rem] outline-none lg:px-12 lg:pb-16',
          // Le suivi de commande couvre le bas de la page : elle s'allonge d'autant.
          command || sending
            ? 'pb-[calc(var(--nav-height)+var(--nav-bottom)+10rem)]'
            : 'pb-[calc(var(--nav-height)+var(--nav-bottom)+2rem)]',
        )}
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
    <header className="sticky top-(--bar-top) z-20 bg-bg/80 pt-[var(--safe-top)] backdrop-blur-xl">
      <div className="page-x mx-auto flex h-14 max-w-[80rem] items-center justify-between gap-3 lg:h-16 lg:px-12">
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
                'grid size-11 place-items-center rounded-full transition-colors hover:bg-raised hover:text-text lg:hidden',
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
  const { pathname } = useLocation()
  const current = NAV.findIndex(({ to }) => to === pathname)
  return (
    <nav
      aria-label="Navigation principale"
      className="pointer-events-none fixed inset-x-0 bottom-(--bar-bottom) z-20 bg-linear-to-t from-bg to-transparent px-3 pb-[var(--nav-bottom)] lg:hidden"
    >
      <div className="floating pointer-events-auto relative mx-auto h-[var(--nav-height)] max-w-lg rounded-[1.375rem] p-1.5">
        {current >= 0 && (
          <div aria-hidden className="absolute inset-1.5">
            <div
              className="h-full w-1/5 rounded-2xl bg-white/9 transition-[translate] duration-400 ease-out-soft"
              style={{ translate: `${current * 100}%` }}
            />
          </div>
        )}
        <ul className="relative flex h-full">
          {NAV.map(({ to, label, icon: Icon }) => (
            <li key={to} className="flex-1">
              <NavLink
                to={to}
                end={to === '/'}
                className={({ isActive }) =>
                  clsx(
                    'flex h-full flex-col items-center justify-center tight gap-1.5 text-[0.6875rem] leading-none font-medium transition-colors narrow:text-[0.625rem]',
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
      </div>
    </nav>
  )
}

function Sidebar() {
  return (
    <nav
      aria-label="Navigation principale"
      className="fixed inset-y-0 left-0 hidden w-60 flex-col border-r border-line/70 bg-linear-to-b from-[#14171a] to-bg px-4 py-7 lg:flex"
    >
      <p className="display px-3.5 pb-9 font-semibold">MG Companion</p>
      <ul className="flex flex-1 flex-col gap-1">
        {[...NAV, { to: '/reglages', label: 'Réglages', icon: Settings }].map(
          ({ to, label, icon: Icon }) => (
            <li key={to} className="last:mt-auto">
              <NavLink
                to={to}
                end={to === '/'}
                className={({ isActive }) =>
                  clsx(
                    'flex h-12 items-center gap-3.5 px-3.5 text-sm',
                    isActive
                      ? 'tile rounded-2xl font-medium text-text'
                      : 'text-muted transition-colors hover:text-text',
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
