import { Check, Copy } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { toast } from 'sonner'
import { Button, IconButton } from '@/components/ui/button'
import { Field, SwitchRow } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/sheet'
import type { CreatedShortcutKey, ShortcutAction } from '@/lib/api'
import { formatAgo } from '@/lib/format'
import {
  useCreateShortcutKey,
  usePreferences,
  useRevokeShortcutKey,
  useShortcutKeys,
} from '@/lib/queries'

const ACTIONS: { action: ShortcutAction; label: string }[] = [
  { action: 'read', label: "Lire l'état et la position" },
  { action: 'lock', label: 'Verrouiller' },
  { action: 'climate', label: 'Climatisation' },
  { action: 'find_car', label: 'Feux et klaxon' },
  { action: 'unlock', label: 'Déverrouiller' },
]

const SHORT: Record<ShortcutAction, string> = {
  read: 'état',
  lock: 'verrouiller',
  climate: 'climatisation',
  find_car: 'feux',
  unlock: 'déverrouiller',
}

/** Adresses à donner à l'app Raccourcis, selon les actions confiées à la clé. */
const ENDPOINTS: { action: ShortcutAction; label: string; method: 'GET' | 'POST'; path: string }[] = [
  { action: 'read', label: 'État', method: 'GET', path: 'status' },
  { action: 'read', label: 'Position (à ouvrir)', method: 'GET', path: 'location' },
  { action: 'lock', label: 'Verrouiller', method: 'POST', path: 'commands/lock' },
  { action: 'climate', label: 'Chauffer', method: 'POST', path: 'commands/heat' },
  { action: 'climate', label: 'Refroidir', method: 'POST', path: 'commands/cool' },
  { action: 'climate', label: 'Arrêter la climatisation', method: 'POST', path: 'commands/climate-stop' },
  { action: 'find_car', label: 'Feux', method: 'POST', path: 'commands/lights' },
  { action: 'find_car', label: 'Feux et klaxon', method: 'POST', path: 'commands/horn' },
  { action: 'unlock', label: 'Déverrouiller', method: 'POST', path: 'commands/unlock' },
]

const message = (error: unknown) => (error instanceof Error ? error.message : 'La demande a échoué.')

/** Clés des raccourcis Siri : chacune ne fait que ce qu'on lui confie, et se retire ici. */
export function Shortcuts() {
  const { data } = useShortcutKeys()
  const revoke = useRevokeShortcutKey()
  const [open, setOpen] = useState(false)
  const [created, setCreated] = useState<CreatedShortcutKey | null>(null)
  if (!data) return null

  const close = (next: boolean) => {
    setOpen(next)
    if (!next) setCreated(null)
  }

  return (
    <div className="mt-7">
      <h3 className="font-medium">Siri et Raccourcis</h3>
      {data.length > 0 && (
        <ul className="mt-2 divide-y divide-line">
          {data.map((key) => (
            <li key={key.id} className="flex items-center justify-between gap-4 py-3">
              <span className="min-w-0">
                {key.name}
                <span className="block text-sm text-muted">
                  {key.actions.map((a) => SHORT[a]).join(', ')} ·{' '}
                  {key.last_used_at ? `utilisée ${formatAgo(key.last_used_at)}` : 'jamais utilisée'}
                </span>
              </span>
              <Button
                aria-label={`Retirer la clé ${key.name}`}
                disabled={revoke.isPending}
                onClick={() =>
                  revoke.mutate(key.id, {
                    onSuccess: () => toast.success('Clé retirée.'),
                    onError: (error) => toast.error(message(error)),
                  })
                }
              >
                Retirer
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Button className="mt-3" onClick={() => setOpen(true)}>
        Créer une clé
      </Button>
      <Sheet
        open={open}
        onOpenChange={close}
        title={created ? 'Votre clé' : 'Nouvelle clé de raccourci'}
        locked={created !== null}
      >
        {created ? (
          <KeyDetails created={created} onDone={() => close(false)} />
        ) : (
          <KeyForm onCreated={setCreated} />
        )}
      </Sheet>
    </div>
  )
}

function KeyForm({ onCreated }: { onCreated: (created: CreatedShortcutKey) => void }) {
  const create = useCreateShortcutKey()
  const { data: preferences } = usePreferences()
  const [actions, setActions] = useState<ShortcutAction[]>(['read', 'lock'])
  // Le mot de passe protège le déverrouillage : aucune clé ne peut le contourner.
  const unlockBlocked = preferences?.ask_password ?? false

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    create.mutate(
      {
        name: String(form.get('name')),
        actions: actions.filter((a) => a !== 'unlock' || !unlockBlocked),
        password: String(form.get('password')),
      },
      { onSuccess: onCreated },
    )
  }

  return (
    <form onSubmit={submit} className="mt-5 grid gap-4">
      <Field label="Nom" name="name" defaultValue="iPhone" maxLength={40} required />
      <div className="divide-y divide-line border-y border-line">
        {ACTIONS.map(({ action, label }) => {
          const blocked = action === 'unlock' && unlockBlocked
          return (
            <SwitchRow
              key={action}
              label={label}
              hint={blocked ? 'Impossible tant que le déverrouillage demande votre mot de passe.' : undefined}
              checked={!blocked && actions.includes(action)}
              disabled={blocked}
              onChange={(on) =>
                setActions((current) =>
                  on ? [...current, action] : current.filter((a) => a !== action),
                )
              }
            />
          )
        })}
      </div>
      <Field
        label="Mot de passe de MG Companion"
        name="password"
        type="password"
        autoComplete="current-password"
        required
      />
      {create.error && (
        <p role="alert" className="text-sm text-danger">
          {create.error.message}
        </p>
      )}
      <Button type="submit" variant="primary" pending={create.isPending} disabled={actions.length === 0}>
        Créer la clé
      </Button>
    </form>
  )
}

function KeyDetails({ created, onDone }: { created: CreatedShortcutKey; onDone: () => void }) {
  const base = `${window.location.origin}/api/shortcuts/`
  const endpoints = ENDPOINTS.filter((e) => created.key.actions.includes(e.action))
  return (
    <div className="mt-4 grid gap-5">
      <p className="text-muted">Copiez-la maintenant : elle ne sera plus affichée.</p>
      <CopyRow label="En-tête Authorization" value={`Bearer ${created.token}`} />
      <ul className="divide-y divide-line border-y border-line">
        {endpoints.map((e) => (
          <li key={e.path}>
            <CopyRow label={`${e.label} · ${e.method}`} value={`${base}${e.path}`} />
          </li>
        ))}
      </ul>
      <Button variant="primary" onClick={onDone}>
        Terminé
      </Button>
    </div>
  )
}

function CopyRow({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      toast.error('Copie impossible : sélectionnez le texte à la main.')
    }
  }
  return (
    <div className="flex items-center justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <p className="text-sm text-muted">{label}</p>
        <p className="font-mono text-sm break-all select-all">{value}</p>
      </div>
      <IconButton label={`Copier : ${label}`} onClick={copy}>
        {copied ? <Check className="size-4.5 text-ok" aria-hidden /> : <Copy className="size-4.5" aria-hidden />}
      </IconButton>
    </div>
  )
}
