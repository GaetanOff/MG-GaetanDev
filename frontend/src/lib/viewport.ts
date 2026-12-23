import { isStandalone } from '@/lib/push'

/** Au-delà, ce n'est plus un décalage d'iOS mais le clavier. */
const MAX_DRIFT_PX = 100
/** Sous ce seuil, la différence est un arrondi. */
const SHORT_PX = 20
/** Rien ne bouge pendant un geste ou l'ouverture du clavier : on se recale une fois au repos. */
const SETTLE_MS = 150
/** La feuille glisse en 200 ms, dans sheet.tsx : on ne mesure qu'une fois arrivée. */
const SLID_MS = 300

export interface ViewportState {
  /** Hauteur sur laquelle le navigateur place les éléments fixes. */
  innerHeight: number
  /** Ce que l'écran montre vraiment : visualViewport. */
  offsetTop: number
  height: number
  scale: number
  typing: boolean
}

export interface Placement {
  barTop: number
  barBottom: number
  sheetBottom: number
  /** null : toute la hauteur. */
  visibleHeight: number | null
}

/**
 * Où poser les éléments fixes. Après la fermeture du clavier, iOS peut laisser l'écran décalé de la
 * page : la barre flotte alors trop haut. Les barres ignorent le clavier, les feuilles se posent dessus.
 */
export function placeFixed({ innerHeight, offsetTop, height, scale, typing }: ViewportState): Placement {
  // Page agrandie avec deux doigts : l'écart est voulu.
  if (Math.abs(scale - 1) > 0.01) {
    return { barTop: 0, barBottom: 0, sheetBottom: 0, visibleHeight: null }
  }
  const top = Math.round(offsetTop)
  const bottom = Math.round(innerHeight - offsetTop - height)
  const drifted = !typing && Math.abs(top) < MAX_DRIFT_PX && Math.abs(bottom) < MAX_DRIFT_PX
  return {
    barTop: drifted ? top : 0,
    barBottom: drifted ? bottom : 0,
    sheetBottom: bottom,
    visibleHeight: Math.round(height) === Math.round(innerHeight) ? null : Math.round(height),
  }
}

/** Hauteur qu'iOS oublie de rendre à une application installée, qui occupe pourtant tout l'écran. */
export function missingHeight(
  screen: { width: number; height: number },
  inner: { width: number; height: number },
): number {
  // iOS donne toujours les dimensions de l'écran en portrait.
  const sides = [screen.width, screen.height]
  const full = inner.width > inner.height ? Math.min(...sides) : Math.max(...sides)
  const missing = full - inner.height
  return missing >= SHORT_PX && missing < MAX_DRIFT_PX ? missing : 0
}

const typingField = () => {
  const field = document.activeElement
  return field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement ? field : null
}

/** Garde le champ saisi visible dans une feuille que le clavier vient de raccourcir. */
function reveal(field: HTMLElement) {
  const body = field.closest<HTMLElement>('[data-sheet-body]')
  if (!body) return
  const area = body.getBoundingClientRect()
  const box = field.getBoundingClientRect()
  if (box.bottom > area.bottom) body.scrollTop += box.bottom - area.bottom + 16
  // Avec son libellé, juste au-dessus.
  else if (box.top < area.top) body.scrollTop -= area.top - box.top + 40
}

/** Recale la barre de navigation, l'en-tête et les feuilles sur ce que l'écran montre. */
export function watchViewport(): void {
  const view = window.visualViewport
  if (!view) return
  const { style } = document.documentElement
  const isPhoneApp = /iPhone/.test(navigator.userAgent) && isStandalone()
  // Hauteurs que refaire la mise en page n'a pas corrigées : inutile d'insister.
  const hopeless = new Set<number>()
  let timer: ReturnType<typeof setTimeout> | undefined
  let shownHeight: number | null = null

  const set = (name: string, value: number | null) => {
    if (value) style.setProperty(name, `${value}px`)
    else style.removeProperty(name)
  }

  /** Refaire la mise en page oblige iOS à recalculer la hauteur de la fenêtre. */
  const regrow = () => {
    const root = document.getElementById('root')
    const before = window.innerHeight
    if (!root || hopeless.has(before)) return
    const { scrollX, scrollY } = window
    root.style.display = 'none'
    void root.offsetHeight
    root.style.display = ''
    window.scrollTo(scrollX, scrollY)
    setTimeout(() => {
      if (window.innerHeight === before) hopeless.add(before)
      settle()
    }, SETTLE_MS)
  }

  const apply = () => {
    const field = typingField()
    if (isPhoneApp && !field) {
      const inner = { width: window.innerWidth, height: window.innerHeight }
      if (missingHeight(window.screen, inner) > 0) regrow()
    }
    const place = placeFixed({
      innerHeight: window.innerHeight,
      offsetTop: view.offsetTop,
      height: view.height,
      scale: view.scale,
      typing: field !== null,
    })
    set('--bar-top', place.barTop)
    set('--bar-bottom', place.barBottom)
    set('--sheet-bottom', place.sheetBottom)
    set('--visible-height', place.visibleHeight)
    if (field && place.visibleHeight !== shownHeight) setTimeout(() => reveal(field), SLID_MS)
    shownHeight = place.visibleHeight
  }

  const settle = () => {
    clearTimeout(timer)
    timer = setTimeout(apply, SETTLE_MS)
  }

  view.addEventListener('resize', settle)
  view.addEventListener('scroll', settle)
  document.addEventListener('focusin', settle)
  document.addEventListener('focusout', settle)
  document.addEventListener('visibilitychange', settle)
  window.addEventListener('pageshow', settle)
  window.addEventListener('orientationchange', settle)
}
