import * as Dialog from '@radix-ui/react-dialog'
import { type ReactNode, useCallback, useEffect, useRef } from 'react'
import { swipeToClose } from '@/lib/swipe'

interface SheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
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
  lastPressed?.focus()
  // Le bouton est inactif pendant une commande : le contenu prend le relais.
  if (document.activeElement !== lastPressed) document.getElementById('contenu')?.focus()
}

/** Feuille en bas sur mobile, qu'on ferme en la glissant ; fenêtre centrée sur grand écran. */
export function Sheet({ open, onOpenChange, title, description, children }: SheetProps) {
  const overlay = useRef<HTMLDivElement>(null)
  const grip = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const close = useRef(onOpenChange)
  useEffect(() => {
    close.current = onOpenChange
  })
  const attach = useCallback((node: HTMLDivElement | null) => {
    const sheet = node?.closest<HTMLElement>('[role=dialog]')
    if (!sheet || !grip.current || !body.current) return
    return swipeToClose({
      sheet,
      grip: grip.current,
      body: body.current,
      backdrop: overlay.current,
      onClose: () => close.current(false),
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
          className="sheet-in panel fixed inset-x-0 bottom-0 z-50 flex max-h-[85dvh] flex-col overflow-hidden rounded-b-none lg:inset-auto lg:top-1/2 lg:left-1/2 lg:w-112 lg:-translate-x-1/2 lg:-translate-y-1/2 lg:rounded-3xl"
          {...(description ? {} : { 'aria-describedby': undefined })}
        >
          <div ref={attach} className="flex min-h-0 flex-col">
            <div
              ref={grip}
              className="shrink-0 cursor-grab touch-none px-6 pt-3 active:cursor-grabbing lg:cursor-auto lg:px-8 lg:pt-8"
            >
              <div aria-hidden className="mx-auto mb-5 h-1.25 w-10 rounded-full bg-white/20 lg:hidden" />
              <Dialog.Title className="display text-xl font-medium">{title}</Dialog.Title>
              {description && (
                <Dialog.Description className="mt-2 text-muted">{description}</Dialog.Description>
              )}
            </div>
            <div
              ref={body}
              className="min-h-0 overflow-y-auto overscroll-contain px-6 pb-[max(1.5rem,var(--safe-bottom))] lg:px-8 lg:pb-8"
            >
              {children}
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
