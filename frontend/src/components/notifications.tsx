import clsx from 'clsx'
import { Bell, X } from 'lucide-react'
import { useState } from 'react'
import { Button, IconButton } from '@/components/ui/button'
import { Sheet } from '@/components/ui/sheet'
import { useAppBadge } from '@/lib/badge'
import { formatMoment } from '@/lib/format'
import { useDismissNotification, useMarkNotificationsRead, useNotifications } from '@/lib/queries'

export function NotificationsButton() {
  const [open, setOpen] = useState(false)
  const { data } = useNotifications()
  const markRead = useMarkNotificationsRead()
  const dismiss = useDismissNotification()
  const unread = data?.unread ?? 0
  useAppBadge(data?.unread)

  const onOpenChange = (next: boolean) => {
    setOpen(next)
    // Marquées lues à la fermeture, pour qu'on distingue encore les nouvelles à l'écran.
    if (!next && unread > 0) markRead.mutate()
  }

  return (
    <>
      <IconButton
        label={unread > 0 ? `Notifications, ${unread} non lue${unread > 1 ? 's' : ''}` : 'Notifications'}
        onClick={() => setOpen(true)}
      >
        <Bell className="size-5.5" aria-hidden />
        {unread > 0 && (
          <span
            aria-hidden
            className="absolute top-2.5 right-2.5 size-2.5 rounded-full border-2 border-bg bg-warn"
          />
        )}
      </IconButton>
      <Sheet open={open} onOpenChange={onOpenChange} title="Notifications">
        {data && data.items.length > 0 ? (
          <>
            <ul className="mt-4 divide-y divide-line">
              {data.items.map((item) => (
                <li key={item.id} className="relative flex items-start gap-2 py-4">
                  {!item.read_at && (
                    <span
                      aria-label="Non lue"
                      className="absolute top-6 -left-3.5 size-1.5 rounded-full bg-warn"
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <p
                      className={clsx(
                        !item.read_at && 'font-medium',
                        item.type === 'alarm' && 'text-danger',
                      )}
                    >
                      {item.title}
                    </p>
                    <p className="mt-0.5 text-sm text-muted">{item.body}</p>
                    <p className="mt-1 text-xs text-muted">{formatMoment(item.occurred_at)}</p>
                  </div>
                  <IconButton
                    label={`Supprimer « ${item.title} »`}
                    className="-mt-2 -mr-2 shrink-0"
                    onClick={() => dismiss.mutate(item.id)}
                  >
                    <X className="size-4.5" aria-hidden />
                  </IconButton>
                </li>
              ))}
            </ul>
            {data.items.length > 1 && (
              <Button variant="quiet" className="mt-2 w-full" onClick={() => dismiss.mutate(undefined)}>
                Tout effacer
              </Button>
            )}
          </>
        ) : (
          <p className="mt-3 text-muted">
            Rien à signaler. Un oubli de verrouillage ou une commande échouée apparaîtra ici.
          </p>
        )}
      </Sheet>
    </>
  )
}
