import { Navigation } from 'lucide-react'
import { Suspense, lazy } from 'react'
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
  const ready = latitude !== undefined && longitude !== undefined && config

  return (
    <>
      <PageTitle>Localisation</PageTitle>
      <div className="-mx-5 h-[min(58dvh,34rem)] overflow-hidden lg:mx-0 lg:rounded-xl">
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
        <div className="mt-6 lg:flex lg:items-start lg:justify-between lg:gap-10">
          <div>
            <h2 className="text-lg font-medium">Dernière position connue</h2>
            <p className="mt-0.5 text-muted">
              {position_at
                ? `Relevée ${formatMoment(position_at)} (${formatAgo(position_at, now)})`
                : 'Date du relevé inconnue'}
            </p>
            <p className="mt-2 text-sm text-muted">
              Ce n'est pas un suivi en direct : la voiture a pu bouger depuis.
            </p>
          </div>
          <div className="mt-5 grid shrink-0 gap-2.5 sm:grid-cols-2 lg:mt-0">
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
      {sheet}
    </>
  )
}
