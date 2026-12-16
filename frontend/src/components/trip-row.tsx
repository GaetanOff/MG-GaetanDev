import type { Trip } from '@/lib/api'
import { formatKm, formatTenth, formatTime } from '@/lib/format'

/** Les horaires sont des bornes : la voiture n'est relevée que toutes les quelques minutes. */
export function TripSummary({ trip }: { trip: Trip }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <div>
        <p className="reading text-lg">
          {formatKm(trip.distance_km)} <span className="text-base text-muted">km</span>
        </p>
        <p className="text-sm text-muted">
          {trip.in_progress
            ? `En cours, depuis ${formatTime(trip.started_at)} environ`
            : `Entre ${formatTime(trip.started_at)} et ${formatTime(trip.ended_at)}`}
        </p>
      </div>
      <p className="text-right text-sm text-muted">
        {trip.consumption ? (
          <>
            <span className="reading text-base text-text">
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
