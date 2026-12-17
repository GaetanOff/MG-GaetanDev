import { useEffect } from 'react'

/**
 * Aligne la pastille de l'icône sur les notifications non lues. iOS ne l'affiche que pour
 * l'application installée et autorisée à notifier : ailleurs, l'appel échoue sans conséquence.
 */
export function useAppBadge(unread: number | undefined) {
  useEffect(() => {
    if (unread === undefined || !('setAppBadge' in navigator)) return
    const update = unread > 0 ? navigator.setAppBadge(unread) : navigator.clearAppBadge()
    update.catch(() => undefined)
  }, [unread])
}
