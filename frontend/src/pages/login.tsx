import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Field } from '@/components/ui/controls'
import { useTurnstile } from '@/components/turnstile'
import { LoadError } from '@/components/ui/states'
import { VehicleStage } from '@/components/vehicle/vehicle-stage'
import { type AppMode, type User, get, post } from '@/lib/api'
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
    <main className="page-x grid min-h-dvh items-center pt-[calc(var(--safe-top)+2rem)] pb-[calc(var(--safe-bottom)+2rem)] lg:grid-cols-[minmax(0,1fr)_27rem] lg:gap-12 lg:px-12">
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
    </main>
  )
}

function useSignIn(siteKey: string | null) {
  const client = useQueryClient()
  const turnstile = useTurnstile(siteKey)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const signIn = async (path: string, body: object = {}) => {
    setPending(true)
    setError(null)
    try {
      const user = await post<User>(path, { ...body, ...turnstile.payload })
      if (siteKey) {
        // Repart d'une page neuve : le script de Cloudflare ne reste pas en mémoire ensuite.
        window.location.replace('/')
        return
      }
      client.setQueryData(keys.user, user)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'La connexion a échoué.')
      setPending(false)
      turnstile.reset()
    }
  }
  return { signIn, error, pending, turnstile }
}

function LoginForm({ siteKey }: { siteKey: string | null }) {
  const { signIn, error, pending, turnstile } = useSignIn(siteKey)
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
