import type { Trip } from '@/lib/api'
import { formatKm, formatTenth, formatTime } from '@/lib/format'

function describeTimes(trip: Trip) {
  if (trip.start_unknown) {
    return trip.in_progress
      ? 'En cours, départ inconnu'
      : `Arrivée à ${formatTime(trip.ended_at)}, départ inconnu`
  }
  return trip.in_progress
    ? `En cours, depuis ${formatTime(trip.started_at)} environ`
    : `Entre ${formatTime(trip.started_at)} et ${formatTime(trip.ended_at)}`
}

/** Les horaires sont des bornes : la voiture n'est relevée que toutes les quelques minutes. */
export function TripSummary({ trip }: { trip: Trip }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <div>
        <p className="display text-lg">
          {formatKm(trip.distance_km)} <span className="text-sm text-muted">km</span>
        </p>
        <p className="text-sm text-muted">{describeTimes(trip)}</p>
      </div>
      <p className="text-right text-sm text-muted">
        {trip.consumption ? (
          <>
            <span className="text-base text-text">
              {formatTenth(trip.consumption.value)}
            </span>{' '}
            L/100 km
            <span className="block text-xs">± {formatTenth(trip.consumption.margin)}</span>
          </>
        ) : trip.refuelled ? (
          'Plein pendant le trajet'
        ) : (
          'Trop court à mesurer'
        )}
      </p>
    </div>
  )
}
