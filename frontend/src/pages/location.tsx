import { Navigation } from 'lucide-react'
import { type CSSProperties, Suspense, lazy } from 'react'
import { useConfirmedCommand } from '@/components/command-confirm'
import { Button, ButtonLink } from '@/components/ui/button'
import { Unavailable } from '@/components/unavailable'
import { LoadError, Message, PageTitle, Skeleton } from '@/components/ui/states'
import { formatAgo, formatMoment } from '@/lib/format'
import { useNow } from '@/lib/freshness'
import { useAppConfig, useDashboard } from '@/lib/queries'

const LocationMap = lazy(() =>
  import('@/components/location-map').catch(() => ({
    default: () => <Unavailable title="La carte ne se charge pas" />,
  })),
)

export function LocationPage() {
  const { data, error, refetch } = useDashboard()
  const { data: config } = useAppConfig()
  const { run, busy, sheet } = useConfirmedCommand()
  const now = useNow()

  if (error && !data) return <LoadError error={error} onRetry={() => refetch()} />
  const values = data?.vehicle?.values
  const canFlash = data?.vehicle?.commands.some((command) => command.type === 'find_car')

  if (data && (values?.latitude === undefined || values.longitude === undefined)) {
    return (
      <>
        <PageTitle>Localisation</PageTitle>
        <Message title="Aucune position connue">
          La voiture n'a pas encore transmis de position. Elle en envoie une lorsqu'elle capte le
          GPS, en général à la fin d'un trajet.
        </Message>
      </>
    )
  }

  const { latitude, longitude, position_at } = values ?? {}
  const unconfirmed = data?.vehicle?.position_unconfirmed ?? false
  const ready = latitude !== undefined && longitude !== undefined && config

  return (
    <>
      <PageTitle>Localisation</PageTitle>
      <div className="relative">
        {/* Sur téléphone, la carte laisse voir les boutons au-dessus de la barre de navigation. */}
        <div
          style={{ '--note': unconfirmed ? '3rem' : '0rem' } as CSSProperties}
          className="h-[max(min(14rem,52dvh),min(34rem,calc(100dvh-var(--safe-top)-var(--nav-height)-var(--nav-bottom)-24.5rem-var(--note))))] overflow-hidden rounded-3xl shadow-[0_0_0_1px_var(--color-line)] lg:h-[max(26rem,calc(100dvh-15rem))]"
        >
          {ready ? (
            <Suspense fallback={<Skeleton className="size-full" />}>
              <LocationMap
                latitude={latitude}
                longitude={longitude}
                styleUrl={config.map_style_url}
              />
            </Suspense>
          ) : (
            <Skeleton className="size-full" />
          )}
        </div>
        {ready && (
          <div className="panel mt-4 p-5 lg:absolute lg:bottom-5 lg:left-5 lg:mt-0 lg:w-92 lg:p-6">
            <div>
              <h2 className="display text-lg font-medium">Dernière position connue</h2>
              <p className="mt-1 text-sm text-muted">
                {position_at
                  ? `Relevée ${formatMoment(position_at)} (${formatAgo(position_at, now)})`
                  : 'Date du relevé inconnue'}
              </p>
              {unconfirmed && (
                <p className="mt-2 text-sm text-warn">
                  {values?.engine_running
                    ? 'Non confirmée : la voiture a roulé depuis.'
                    : "Non confirmée : le GPS n'a pas été capté à l'arrivée. Elle date d'avant le dernier trajet."}
                </p>
              )}
            </div>
            <div className="mt-5 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-1">
              <ButtonLink
                variant="primary"
                href={`https://maps.apple.com/?daddr=${latitude},${longitude}&dirflg=w`}
                target="_blank"
                rel="noreferrer"
              >
                <Navigation className="size-4.5" aria-hidden />
                Y aller à pied
              </ButtonLink>
              {canFlash && (
                <Button
                  disabled={busy}
                  onClick={() => run({ type: 'find_car', params: { horn: false } })}
                >
                  Faire clignoter les feux
                </Button>
              )}
            </div>
          </div>
        )}
      </div>
      {sheet}
    </>
  )
}
