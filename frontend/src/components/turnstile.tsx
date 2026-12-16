import { type ReactNode, useEffect, useRef, useState } from 'react'

const SCRIPT_URL = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

interface TurnstileApi {
  render: (
    container: HTMLElement,
    options: {
      sitekey: string
      theme: 'dark'
      language: string
      size: 'flexible'
      action: string
      callback: (token: string) => void
      'expired-callback': () => void
      'error-callback': (code?: string) => boolean
    },
  ) => string | undefined
  remove: (id: string) => void
}

declare global {
  interface Window {
    turnstile?: TurnstileApi
  }
}

let loading: Promise<TurnstileApi> | null = null

/** Charge le script de Cloudflare une seule fois, et seulement si la page en a besoin. */
function loadTurnstile(): Promise<TurnstileApi> {
  if (window.turnstile) return Promise.resolve(window.turnstile)
  loading ??= new Promise<TurnstileApi>((resolve, reject) => {
    const script = document.createElement('script')
    const fail = () => {
      loading = null
      script.remove()
      reject(new Error('Turnstile indisponible'))
    }
    script.src = SCRIPT_URL
    script.async = true
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : fail())
    script.onerror = fail
    document.head.append(script)
  })
  return loading
}

interface WidgetProps {
  siteKey: string
  onToken: (token: string | null) => void
  onRetry: () => void
}

const FAILURES = {
  script:
    'La vérification anti-robot ne se charge pas. Un bloqueur de publicité peut en être la cause.',
  challenge: "Cloudflare n'a pas validé cette visite.",
}

function Widget({ siteKey, onToken, onRetry }: WidgetProps) {
  const container = useRef<HTMLDivElement>(null)
  const [failure, setFailure] = useState<keyof typeof FAILURES | null>(null)

  useEffect(() => {
    let widget: string | undefined
    let cancelled = false
    loadTurnstile().then(
      (turnstile) => {
        if (cancelled || !container.current) return
        widget = turnstile.render(container.current, {
          sitekey: siteKey,
          theme: 'dark',
          language: 'fr',
          size: 'flexible',
          action: 'connexion',
          callback: (token) => {
            setFailure(null)
            onToken(token)
          },
          'expired-callback': () => onToken(null),
          'error-callback': () => {
            onToken(null)
            setFailure('challenge')
            return true
          },
        })
      },
      () => !cancelled && setFailure('script'),
    )
    return () => {
      cancelled = true
      if (widget) window.turnstile?.remove(widget)
    }
  }, [siteKey, onToken])

  return (
    <div>
      {/* Hauteur du widget réservée : le bouton ne saute pas à son apparition. */}
      <div ref={container} className="min-h-[65px]" />
      {failure && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {FAILURES[failure]}{' '}
          <button type="button" onClick={onRetry} className="py-1 text-text underline">
            Réessayer
          </button>
        </p>
      )}
    </div>
  )
}

interface TurnstileState {
  /** À placer dans le formulaire. Vide si Turnstile est désactivé. */
  widget: ReactNode
  /** Vrai quand le visiteur est validé, ou s'il n'y a rien à valider. */
  ready: boolean
  /** Champ à joindre à la demande de connexion. */
  payload: { turnstile_token?: string }
  /** Un jeton ne sert qu'une fois : à rappeler après chaque échec. */
  reset: () => void
}

export function useTurnstile(siteKey: string | null): TurnstileState {
  const [token, setToken] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const reset = () => {
    setToken(null)
    setAttempt((count) => count + 1)
  }
  return {
    widget: siteKey && (
      <Widget key={attempt} siteKey={siteKey} onToken={setToken} onRetry={reset} />
    ),
    ready: !siteKey || token !== null,
    payload: token ? { turnstile_token: token } : {},
    reset,
  }
}
