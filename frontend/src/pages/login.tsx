import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useEffect, useState } from 'react'
import { KeyRound, Smartphone } from 'lucide-react'
import { Signature } from '@/components/signature'
import { Button } from '@/components/ui/button'
import { Field } from '@/components/ui/controls'
import { useTurnstile } from '@/components/turnstile'
import { LoadError } from '@/components/ui/states'
import { VehicleStage } from '@/components/vehicle/vehicle-stage'
import {
  ApiError,
  type AppMode,
  type TotpChallenge,
  type User,
  get,
  needsCode,
  post,
} from '@/lib/api'
import { keys } from '@/lib/queries'

interface AuthStatus {
  mode: AppMode
  has_user: boolean
  turnstile_site_key: string | null
}

export function LoginPage() {
  const client = useQueryClient()
  // Déconnexion ou session expirée : rien de la voiture ne reste en mémoire.
  useEffect(() => {
    client.removeQueries({ type: 'inactive' })
  }, [client])

  const { data, error, refetch } = useQuery({
    queryKey: ['auth-status'],
    queryFn: () => get<AuthStatus>('/auth/status'),
  })

  return (
    <main className="page-x flex min-h-dvh flex-col pt-[calc(var(--safe-top)+2rem)] pb-[calc(var(--safe-bottom)+1rem)] lg:px-12">
      <div className="grid flex-1 items-center lg:grid-cols-[minmax(0,1fr)_27rem] lg:gap-12">
        <VehicleStage className="-mx-5 lg:mx-0" />
        <div className="mx-auto w-full max-w-sm lg:panel lg:max-w-none lg:p-10">
          <h1 className="display text-[2.25rem] leading-tight font-medium">MG Companion</h1>
          <p className="mt-1 text-muted">Your MG, Your Control.</p>
          <div className="mt-8 min-h-64 lg:min-h-36">
            {error ? (
              <LoadError error={error} onRetry={() => refetch()} />
            ) : !data ? null : data.mode === 'demo' ? (
              <DemoEntry siteKey={data.turnstile_site_key} />
            ) : data.has_user ? (
              <LoginForm siteKey={data.turnstile_site_key} />
            ) : (
              <FirstRun />
            )}
          </div>
        </div>
      </div>
      <Signature className="mt-6" />
    </main>
  )
}

function useSignIn(siteKey: string | null) {
  const client = useQueryClient()
  const turnstile = useTurnstile(siteKey)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [challenge, setChallenge] = useState<string | null>(null)

  const finish = (user: User) => {
    if (siteKey) {
      // Repart d'une page neuve : le script de Cloudflare ne reste pas en mémoire ensuite.
      window.location.replace('/')
      return
    }
    client.setQueryData(keys.user, user)
  }

  const fail = (cause: unknown) => {
    setError(cause instanceof Error ? cause.message : 'La connexion a échoué.')
    setPending(false)
  }

  const signIn = async (path: string, body: object = {}) => {
    setPending(true)
    setError(null)
    try {
      const reply = await post<User | TotpChallenge>(path, { ...body, ...turnstile.payload })
      if (needsCode(reply)) {
        setChallenge(reply.challenge)
        setPending(false)
        return
      }
      finish(reply)
    } catch (cause) {
      fail(cause)
      turnstile.reset()
    }
  }

  /** Seconde étape. L'anti-robot a déjà servi : il n'est pas redemandé. */
  const confirmCode = async (code: string) => {
    setPending(true)
    setError(null)
    try {
      finish(await post<User>('/auth/login/totp', { challenge, code }))
    } catch (cause) {
      fail(cause)
      if (cause instanceof ApiError && cause.code === 'login_expired') {
        setChallenge(null)
        turnstile.reset()
      }
    }
  }

  const restart = () => {
    setChallenge(null)
    setError(null)
    turnstile.reset()
  }

  return { signIn, confirmCode, restart, challenge, error, pending, turnstile }
}

function LoginForm({ siteKey }: { siteKey: string | null }) {
  const { signIn, confirmCode, restart, challenge, error, pending, turnstile } = useSignIn(siteKey)
  if (challenge) {
    return <CodeForm error={error} pending={pending} onSubmit={confirmCode} onCancel={restart} />
  }
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void signIn('/auth/login', { email: form.get('email'), password: form.get('password') })
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field
        label="Adresse e-mail"
        name="email"
        type="email"
        autoComplete="username"
        autoCapitalize="none"
        required
      />
      <Field
        label="Mot de passe"
        name="password"
        type="password"
        autoComplete="current-password"
        required
      />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {turnstile.widget}
      <Button
        type="submit"
        variant="primary"
        pending={pending}
        disabled={!turnstile.ready}
        className="mt-2"
      >
        Se connecter
      </Button>
    </form>
  )
}

interface CodeFormProps {
  error: string | null
  pending: boolean
  onSubmit: (code: string) => void
  onCancel: () => void
}

function CodeForm({ error, pending, onSubmit, onCancel }: CodeFormProps) {
  const [recovery, setRecovery] = useState(false)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    onSubmit(String(new FormData(event.currentTarget).get('code') ?? ''))
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <p className="flex items-center gap-2.5 text-muted">
        {recovery ? (
          <KeyRound className="size-5 shrink-0" aria-hidden />
        ) : (
          <Smartphone className="size-5 shrink-0" aria-hidden />
        )}
        {recovery
          ? "Saisissez l'un de vos codes de secours. Il ne servira qu'une fois."
          : "Saisissez le code de MG Companion affiché par votre application d'authentification."}
      </p>
      <Field
        // Change de champ en passant au code de secours : le clavier change aussi.
        key={String(recovery)}
        label={recovery ? 'Code de secours' : 'Code à 6 chiffres'}
        name="code"
        autoComplete="one-time-code"
        inputMode={recovery ? 'text' : 'numeric'}
        autoCapitalize="none"
        spellCheck={false}
        maxLength={recovery ? 20 : 6}
        autoFocus
        required
      />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" variant="primary" pending={pending} className="mt-2">
        Valider
      </Button>
      <div className="flex flex-wrap justify-between gap-2">
        <Button variant="quiet" className="px-3" onClick={() => setRecovery((value) => !value)}>
          {recovery ? "Utiliser l'application" : 'Utiliser un code de secours'}
        </Button>
        <Button variant="quiet" className="px-3" onClick={onCancel}>
          Retour
        </Button>
      </div>
    </form>
  )
}

function DemoEntry({ siteKey }: { siteKey: string | null }) {
  const { signIn, error, pending, turnstile } = useSignIn(siteKey)
  return (
    <>
      <p className="text-muted">
        Mode démo : une MG3 simulée, avec un historique fictif. Aucune commande n'est envoyée à une
        vraie voiture.
      </p>
      {error && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {error}
        </p>
      )}
      {turnstile.widget && <div className="mt-6">{turnstile.widget}</div>}
      <Button
        variant="primary"
        className="mt-6 w-full"
        pending={pending}
        disabled={!turnstile.ready}
        onClick={() => signIn('/auth/demo')}
      >
        Ouvrir la démo
      </Button>
    </>
  )
}

function FirstRun() {
  return (
    <>
      <p>Aucun compte n'existe encore sur ce serveur.</p>
      <p className="mt-2 text-muted">Créez le vôtre depuis le serveur, puis rechargez cette page :</p>
      <code className="mt-4 block overflow-x-auto rounded-2xl bg-surface px-4 py-3 font-mono text-sm">
        docker compose exec app mgc create-user vous@exemple.fr
      </code>
    </>
  )
}
