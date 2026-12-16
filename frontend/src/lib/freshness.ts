import { onlineManager } from '@tanstack/react-query'
import { useEffect, useState, useSyncExternalStore } from 'react'
import { useDashboard } from '@/lib/queries'

/** Heure courante, rafraîchie pour que « il y a 5 min » ne se fige pas. */
export function useNow(intervalMs = 20_000): number {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const tick = () => setNow(Date.now())
    const timer = setInterval(tick, intervalMs)
    document.addEventListener('visibilitychange', tick)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [intervalMs])
  return now
}

// Deux lectures manquées, plus une marge.
const SILENCE_MS = 150_000

/**
 * Le serveur répond-il encore ? `navigator.onLine` ne suffit pas : il reste vrai quand le serveur
 * ou le proxy est en panne, et au retour d'arrière-plan d'une application iOS.
 */
export function useServerLink(): { lost: boolean; receivedAt: number } {
  const now = useNow()
  const online = useSyncExternalStore(
    (notify) => onlineManager.subscribe(notify),
    () => onlineManager.isOnline(),
  )
  const { isError, dataUpdatedAt } = useDashboard()
  const silent = dataUpdatedAt > 0 && now - dataUpdatedAt > SILENCE_MS
  return { lost: !online || isError || silent, receivedAt: dataUpdatedAt }
}
