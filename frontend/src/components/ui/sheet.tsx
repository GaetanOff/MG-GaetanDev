import * as Dialog from '@radix-ui/react-dialog'
import type { ReactNode } from 'react'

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

/** Feuille en bas sur mobile, fenêtre centrée sur grand écran. */
export function Sheet({ open, onOpenChange, title, description, children }: SheetProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fade-in fixed inset-0 z-40 bg-black/50 backdrop-blur-xs" />
        <Dialog.Content
          onCloseAutoFocus={restoreFocus}
          className="sheet-in fixed inset-x-0 bottom-0 z-50 max-h-[85dvh] panel overflow-y-auto rounded-b-none px-6 pt-7 pb-[max(1.5rem,var(--safe-bottom))] lg:inset-auto lg:top-1/2 lg:left-1/2 lg:w-112 lg:-translate-x-1/2 lg:-translate-y-1/2 lg:rounded-3xl lg:p-8"
          {...(description ? {} : { 'aria-describedby': undefined })}
        >
          <Dialog.Title className="display text-xl font-medium">{title}</Dialog.Title>
          {description && (
            <Dialog.Description className="mt-2 text-muted">{description}</Dialog.Description>
          )}
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
