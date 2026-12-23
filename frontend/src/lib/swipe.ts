const CLOSE_PX = 90
/** Geste vif : il ferme même sur une courte distance. En pixels par milliseconde. */
const FLICK = 0.4
const FLICK_WINDOW_MS = 100
/** Au-delà, le doigt s'est arrêté avant de lâcher. */
const HELD_MS = 60
const SLOP_PX = 6
// Sur grand écran, la fenêtre est centrée : rien à glisser.
const BOTTOM_SHEET = '(width < 60rem)'

interface SwipeParts {
  /** Ce qui se déplace. */
  sheet: HTMLElement
  /** Zone de prise : le geste y part toujours, à la souris comme au doigt. */
  grip: HTMLElement
  /** Contenu défilant : le geste n'y part que s'il est déjà tout en haut. */
  body: HTMLElement
  backdrop: HTMLElement | null
  canClose: () => boolean
  onClose: () => void
}

/** Glisser vers le bas pour fermer, sans gêner le défilement du contenu. Renvoie le nettoyage. */
export function swipeToClose({
  sheet,
  grip,
  body,
  backdrop,
  canClose,
  onClose,
}: SwipeParts): () => void {
  let start: { x: number; y: number; onControl: boolean } | null = null
  // Les derniers points du geste : deux seuls donneraient une vitesse trop hésitante.
  let trail: { y: number; at: number }[] = []
  let dragging = false
  let closing = false

  const begin = (x: number, y: number, target: EventTarget | null) => {
    if (closing || !canClose() || !matchMedia(BOTTOM_SHEET).matches || !(target instanceof Element)) return
    if (target.closest('input')) return
    if (!grip.contains(target) && body.scrollTop > 0) return
    start = { x, y, onControl: target.closest('button, a') !== null }
    trail = [{ y, at: performance.now() }]
    dragging = false
  }

  /** Vrai si le geste déplace la fenêtre : le défilement doit alors être bloqué. */
  const move = (x: number, y: number): boolean => {
    if (!start) return false
    const down = y - start.y
    if (!dragging) {
      const aside = Math.abs(x - start.x)
      if (Math.max(Math.abs(down), aside) < SLOP_PX) {
        // Safari tranche au premier mouvement. Sur un bouton, un toucher doit rester un clic.
        return down > aside && !start.onControl
      }
      // Vers le haut ou de côté : c'est un défilement, on n'y touche plus.
      if (down <= aside) {
        start = null
        return false
      }
      dragging = true
    }
    const now = performance.now()
    trail = [...trail.filter(({ at }) => now - at < FLICK_WINDOW_MS), { y, at: now }]
    const offset = Math.max(0, down)
    sheet.style.transform = `translateY(${offset}px)`
    if (backdrop) backdrop.style.opacity = String(Math.max(0, 1 - offset / sheet.offsetHeight))
    return true
  }

  const release = () => {
    const from = start
    start = null
    if (!from || !dragging) return
    dragging = false
    const [first] = trail
    const last = trail.at(-1)
    if (!first || !last) return
    const offset = Math.max(0, last.y - from.y)
    const flicked =
      performance.now() - last.at < HELD_MS &&
      last.at > first.at &&
      (last.y - first.y) / (last.at - first.at) > FLICK
    const close = offset > CLOSE_PX || flicked
    const duration = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 220
    const options = { duration, easing: 'cubic-bezier(0.22, 1, 0.36, 1)', fill: 'forwards' } as const
    const slide = sheet.animate(
      { transform: [`translateY(${offset}px)`, close ? 'translateY(100%)' : 'none'] },
      options,
    )
    const fade = backdrop?.animate(
      { opacity: [backdrop.style.opacity || '1', close ? '0' : '1'] },
      options,
    )
    closing = close
    slide.onfinish = () => {
      if (close) return onClose()
      sheet.style.transform = ''
      if (backdrop) backdrop.style.opacity = ''
      slide.cancel()
      fade?.cancel()
    }
  }

  const abort = new AbortController()
  const { signal } = abort
  sheet.addEventListener(
    'touchstart',
    (event) => {
      const [touch] = event.touches
      if (touch && event.touches.length === 1) begin(touch.clientX, touch.clientY, event.target)
    },
    { signal, passive: true },
  )
  sheet.addEventListener(
    'touchmove',
    (event) => {
      const [touch] = event.touches
      if (touch && move(touch.clientX, touch.clientY) && event.cancelable) event.preventDefault()
    },
    { signal, passive: false },
  )
  sheet.addEventListener('touchend', release, { signal })
  sheet.addEventListener('touchcancel', release, { signal })

  grip.addEventListener(
    'pointerdown',
    (event) => {
      if (event.pointerType !== 'mouse' || event.button !== 0) return
      // Sans cela, glisser sélectionnerait le titre.
      event.preventDefault()
      begin(event.clientX, event.clientY, event.target)
    },
    { signal },
  )
  // Sur la page entière : la souris sort vite de la zone de prise.
  window.addEventListener(
    'pointermove',
    (event) => {
      if (event.pointerType === 'mouse') move(event.clientX, event.clientY)
    },
    { signal },
  )
  window.addEventListener(
    'pointerup',
    (event) => {
      if (event.pointerType === 'mouse') release()
    },
    { signal },
  )
  return () => abort.abort()
}
