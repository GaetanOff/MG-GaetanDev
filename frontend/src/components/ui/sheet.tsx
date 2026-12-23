import * as Dialog from '@radix-ui/react-dialog'
import clsx from 'clsx'
import { type ReactNode, useCallback, useEffect, useRef } from 'react'
import { swipeToClose } from '@/lib/swipe'

interface SheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  /** Contenu montré une seule fois : seul un bouton de la feuille la ferme, pas un geste à côté. */
  locked?: boolean
  children: ReactNode
}

// Safari ne donne pas le focus au bouton touché : il faut le retenir pour l'y rendre.
let lastPressed: HTMLElement | null = null
document.addEventListener(
  'click',
  (event) => {
    const target = event.target instanceof Element ? event.target.closest('button, a') : null
    if (target instanceof HTMLElement && !target.closest('[role=dialog]')) lastPressed = target
  },
  true,
)

function restoreFocus(event: Event) {
  event.preventDefault()
  // Sans défiler : un bouton de l'en-tête ferait remonter la page à chaque fermeture.
  lastPressed?.focus({ preventScroll: true })
  // Le bouton est inactif pendant une commande : le contenu prend le relais.
  if (document.activeElement !== lastPressed) {
    document.getElementById('contenu')?.focus({ preventScroll: true })
  }
}

/** Feuille en bas sur mobile, qu'on ferme en la glissant ; fenêtre centrée sur grand écran. */
export function Sheet({
  open,
  onOpenChange,
  title,
  description,
  locked = false,
  children,
}: SheetProps) {
  const overlay = useRef<HTMLDivElement>(null)
  const grip = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const latest = useRef({ onOpenChange, locked })
  useEffect(() => {
    latest.current = { onOpenChange, locked }
  })
  const keepOpen = (event: Event) => {
    if (locked) event.preventDefault()
  }
  const attach = useCallback((node: HTMLDivElement | null) => {
    const sheet = node?.closest<HTMLElement>('[role=dialog]')
    if (!sheet || !grip.current || !body.current) return
    return swipeToClose({
      sheet,
      grip: grip.current,
      body: body.current,
      backdrop: overlay.current,
      canClose: () => !latest.current.locked,
      onClose: () => latest.current.onOpenChange(false),
    })
  }, [])

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay
          ref={overlay}
          className="fade-in fixed inset-0 z-40 bg-black/50 backdrop-blur-xs"
        />
        <Dialog.Content
          onCloseAutoFocus={restoreFocus}
          onEscapeKeyDown={keepOpen}
          onInteractOutside={keepOpen}
          className="sheet-in panel fixed inset-x-0 bottom-(--sheet-bottom) z-50 flex max-h-[min(85dvh,calc(var(--visible-height)-var(--safe-top)-0.5rem))] transition-[bottom,max-height] duration-200 flex-col overflow-hidden rounded-b-none lg:inset-auto lg:top-1/2 lg:left-1/2 lg:w-112 lg:-translate-x-1/2 lg:-translate-y-1/2 lg:rounded-3xl"
          {...(description ? {} : { 'aria-describedby': undefined })}
        >
          <div ref={attach} className="flex min-h-0 flex-col">
            <div
              ref={grip}
              className="shrink-0 cursor-grab touch-none sheet-x pt-3 active:cursor-grabbing lg:cursor-auto lg:px-8 lg:pt-8"
            >
              <div
                aria-hidden
                className={clsx('mx-auto mb-5 h-1.25 w-10 rounded-full bg-white/20 lg:hidden', locked && 'invisible')}
              />
              <Dialog.Title className="display text-xl font-medium">{title}</Dialog.Title>
              {description && (
                <Dialog.Description className="mt-2 text-muted">{description}</Dialog.Description>
              )}
            </div>
            <div
              ref={body}
              data-sheet-body
              className="min-h-0 overflow-y-auto overscroll-contain sheet-x pb-[max(1.5rem,var(--safe-bottom))] lg:px-8 lg:pb-8"
            >
              {children}
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
