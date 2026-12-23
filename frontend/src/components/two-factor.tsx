import { useQueryClient } from '@tanstack/react-query'
import { Check, Copy, ShieldCheck } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Field } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/sheet'
import { type TotpSetup, post } from '@/lib/api'
import { keys, useTotpStatus } from '@/lib/queries'

const APPS = 'Microsoft Authenticator, Google Authenticator ou Bitwarden'

const message = (error: unknown) =>
  error instanceof Error ? error.message : 'La demande a échoué.'

/** Validation en deux étapes : un code d'application en plus du mot de passe. */
export function TwoFactor() {
  const { data } = useTotpStatus()
  const [open, setOpen] = useState(false)
  // Figé à l'ouverture : l'état relu au retour dans l'application effacerait les codes de secours.
  const [disabling, setDisabling] = useState(false)
  const [codes, setCodes] = useState<string[] | null>(null)
  if (!data) return null
  const close = () => {
    setOpen(false)
    setCodes(null)
  }
  return (
    <div className="mt-7">
      <h3 className="flex items-center gap-2 font-medium">
        Validation en deux étapes
        {data.enabled && <ShieldCheck className="size-4.5 text-ok" aria-label="activée" />}
      </h3>
      <p className="mt-0.5 text-sm text-muted">
        {data.enabled
          ? `Un code vous est demandé à chaque connexion. ${remaining(data.recovery_codes_left)}`
          : `Demande, en plus du mot de passe, le code d'une application comme ${APPS}.`}
      </p>
      <Button
        className="mt-3"
        variant={data.enabled ? 'secondary' : 'primary'}
        onClick={() => {
          setDisabling(data.enabled)
          setOpen(true)
        }}
      >
        {data.enabled ? 'Désactiver' : 'Activer'}
      </Button>
      <Sheet
        open={open}
        onOpenChange={(next) => !next && close()}
        title={
          disabling
            ? 'Désactiver la validation en deux étapes ?'
            : 'Activer la validation en deux étapes'
        }
        locked={codes !== null}
      >
        {codes ? (
          <RecoveryCodes codes={codes} onDone={close} />
        ) : disabling ? (
          <DisableForm onDone={close} />
        ) : (
          <EnableFlow onEnabled={setCodes} />
        )}
      </Sheet>
    </div>
  )
}

function remaining(count: number) {
  if (count === 0) return 'Plus de code de secours : désactivez puis réactivez pour en obtenir.'
  return count === 1 ? 'Il reste 1 code de secours.' : `Il reste ${count} codes de secours.`
}

function EnableFlow({ onEnabled }: { onEnabled: (codes: string[]) => void }) {
  const client = useQueryClient()
  const [setup, setSetup] = useState<TotpSetup | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const run = (action: (form: FormData) => Promise<void>) => async (
    event: FormEvent<HTMLFormElement>,
  ) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setPending(true)
    setError(null)
    try {
      await action(form)
    } catch (cause) {
      setError(message(cause))
    } finally {
      setPending(false)
    }
  }

  if (setup) {
    return (
      <form
        className="mt-5 grid gap-4"
        onSubmit={run(async (form) => {
          const reply = await post<{ recovery_codes: string[] }>('/auth/totp/enable', {
            code: form.get('code'),
          })
          onEnabled(reply.recovery_codes)
          void client.invalidateQueries({ queryKey: keys.totp })
          void client.invalidateQueries({ queryKey: keys.sessions })
        })}
      >
        <p className="text-sm text-muted">
          Dans votre application ({APPS}), ajoutez un compte en scannant ce code.
        </p>
        <img
          src={setup.qr_code}
          alt="QR code à scanner avec l'application d'authentification"
          className="mx-auto size-52 rounded-2xl bg-white p-2"
        />
        <SecretKey secret={setup.secret} />
        <Field
          label="Code à 6 chiffres affiché par l'application"
          name="code"
          autoComplete="one-time-code"
          inputMode="numeric"
          maxLength={6}
          required
        />
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" pending={pending}>
          Activer
        </Button>
      </form>
    )
  }

  return (
    <form
      className="mt-5 grid gap-4"
      onSubmit={run(async (form) => {
        setSetup(await post<TotpSetup>('/auth/totp/setup', { password: form.get('password') }))
      })}
    >
      <p className="text-sm text-muted">
        À chaque connexion, l'application vous donnera un code à 6 chiffres, renouvelé toutes les
        30 secondes. Vos autres appareils seront déconnectés.
      </p>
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
      <Button type="submit" variant="primary" pending={pending}>
        Continuer
      </Button>
    </form>
  )
}

/** Pour l'appareil qui affiche lui-même le QR code : la clé se recopie dans l'application. */
function SecretKey({ secret }: { secret: string }) {
  const grouped = secret.match(/.{1,4}/g)?.join(' ') ?? secret
  return (
    <details className="text-sm">
      <summary className="w-fit cursor-pointer text-muted transition-colors hover:text-text">
        Impossible de scanner ? Saisir la clé à la main
      </summary>
      <div className="mt-2 flex items-center justify-between gap-3 rounded-2xl bg-bg px-4 py-3">
        <code className="font-mono text-[0.9375rem] tracking-wide break-all text-text">
          {grouped}
        </code>
        <CopyButton text={secret} label="Copier la clé" />
      </div>
    </details>
  )
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false)
  // Le presse-papiers n'est accessible qu'en HTTPS.
  if (!navigator.clipboard) return null
  return (
    <Button
      variant="quiet"
      className="shrink-0 px-3"
      aria-label={label}
      onClick={async () => {
        await navigator.clipboard.writeText(text)
        setCopied(true)
      }}
    >
      {copied ? (
        <Check className="size-4.5 text-ok" aria-hidden />
      ) : (
        <Copy className="size-4.5" aria-hidden />
      )}
    </Button>
  )
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  return (
    <div className="mt-5 grid gap-4">
      <p className="text-sm text-muted">
        <strong className="font-medium text-text">C'est activé.</strong> Si vous perdez votre
        téléphone, chacun de ces codes remplace une fois celui de l'application. Notez-les en lieu
        sûr : ils ne seront plus affichés.
      </p>
      <ul aria-label="Codes de secours" className="grid grid-cols-2 gap-2 rounded-2xl bg-bg p-4">
        {codes.map((code) => (
          <li key={code} className="text-center font-mono text-[0.9375rem] tracking-wide">
            {code}
          </li>
        ))}
      </ul>
      <div className="flex items-center justify-between gap-3">
        <CopyButton text={codes.join('\n')} label="Copier les codes" />
        <Button variant="primary" className="flex-1" onClick={onDone}>
          C'est noté
        </Button>
      </div>
    </div>
  )
}

function DisableForm({ onDone }: { onDone: () => void }) {
  const client = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setPending(true)
    setError(null)
    try {
      await post('/auth/totp/disable', { password: form.get('password'), code: form.get('code') })
      await client.invalidateQueries({ queryKey: keys.totp })
      toast('Validation en deux étapes désactivée.')
      onDone()
    } catch (cause) {
      setError(message(cause))
    } finally {
      setPending(false)
    }
  }
  return (
    <form onSubmit={submit} className="mt-5 grid gap-4">
      <p className="text-sm text-muted">
        Votre mot de passe suffira de nouveau pour vous connecter.
      </p>
      <Field
        label="Mot de passe"
        name="password"
        type="password"
        autoComplete="current-password"
        required
      />
      <Field
        label="Code de l'application ou code de secours"
        name="code"
        autoComplete="one-time-code"
        autoCapitalize="none"
        spellCheck={false}
        maxLength={20}
        required
      />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" variant="danger" pending={pending}>
        Désactiver
      </Button>
    </form>
  )
}
