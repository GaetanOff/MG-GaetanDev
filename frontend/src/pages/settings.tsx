import { useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { type FormEvent, type ReactNode, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Shortcuts } from '@/components/shortcuts'
import { TwoFactor } from '@/components/two-factor'
import { Button } from '@/components/ui/button'
import { Field, SwitchRow } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/sheet'
import { PageTitle, Panel, SectionTitle, Skeleton } from '@/components/ui/states'
import { type AlarmSwitches, type Preferences, type User, post } from '@/lib/api'
import { formatDayMonth, formatMoment } from '@/lib/format'
import {
  type PushSupport,
  getPushSupport,
  subscribeToPush,
  unsubscribeFromPush,
} from '@/lib/push'
import {
  keys,
  useAlarmSwitches,
  useAppConfig,
  useConnectSaic,
  useDashboard,
  useDemoScenario,
  useDeviceSessions,
  useDisconnectDevice,
  useEnableAlarms,
  useForgetSaic,
  usePreferences,
  useSaicAccount,
  useSetDemoScenario,
  useUpdatePreferences,
} from '@/lib/queries'

export function SettingsPage({ user }: { user: User }) {
  return (
    <>
      <PageTitle>Réglages</PageTitle>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="grid min-w-0 gap-4">
          {user.mode === 'demo' ? <DemoSection /> : <SaicSection />}
          <VehicleSection />
        </div>
        <div className="grid min-w-0 gap-4">
          <NotificationsSection />
          <AccountSection user={user} />
        </div>
      </div>
      <p className="mt-10 text-center text-sm text-muted">
        Développé par{' '}
        <a
          href="https://gaetandev.fr/"
          target="_blank"
          rel="noreferrer"
          className="inline-block py-2 font-medium text-text underline decoration-muted/50 underline-offset-4 transition-colors hover:decoration-text"
        >
          Gaëtan FAUCHER
        </a>
      </p>
    </>
  )
}

const message = (error: unknown) => (error instanceof Error ? error.message : 'La demande a échoué.')

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Panel>
      <SectionTitle>{title}</SectionTitle>
      <div className="mt-2">{children}</div>
    </Panel>
  )
}

// Compte MG

const SESSIONS = {
  active: 'Session ouverte',
  idle: 'Session fermée, rouverte à la prochaine synchronisation',
  paused: "En pause : l'application officielle utilise le compte",
  invalid_credentials: 'MG refuse ces identifiants',
  not_configured: 'Non configuré',
}

function SaicSection() {
  const { data } = useSaicAccount(true)
  const forget = useForgetSaic()
  const [editing, setEditing] = useState(false)

  if (!data) {
    return (
      <Section title="Compte MG iSMART">
        <Skeleton className="h-40" />
      </Section>
    )
  }
  const broken = data.session === 'invalid_credentials'
  return (
    <Section title="Compte MG iSMART">
      {data.configured && !editing ? (
        <>
          <p>{data.username}</p>
          <p className={clsx('text-sm', broken ? 'text-danger' : 'text-muted')}>
            {SESSIONS[data.session]}
            {data.updated_at && !broken && ` · enregistré le ${formatDayMonth(data.updated_at)}`}
          </p>
          <div className="mt-5 flex gap-2.5">
            <Button onClick={() => setEditing(true)}>Modifier</Button>
            <Button
              variant="danger"
              pending={forget.isPending}
              onClick={() =>
                forget.mutate(undefined, {
                  onSuccess: () => toast('Compte MG retiré. Votre historique est conservé.'),
                  onError: (error) => toast.error(message(error)),
                })
              }
            >
              Retirer le compte
            </Button>
          </div>
        </>
      ) : (
        <SaicForm
          onDone={() => setEditing(false)}
          onCancel={data.configured ? () => setEditing(false) : undefined}
        />
      )}
    </Section>
  )
}

function SaicForm({ onDone, onCancel }: { onDone: () => void; onCancel?: () => void }) {
  const connect = useConnectSaic()
  const [username, setUsername] = useState('')
  const isPhone = /^[+\d][\d\s.]*$/.test(username.trim())

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const country = String(form.get('country') ?? '').replace(/\D/g, '')
    connect.mutate(
      {
        username: username.trim(),
        password: String(form.get('password')),
        ...(isPhone && country ? { phone_country_code: country } : {}),
      },
      {
        onSuccess: () => {
          toast.success('Compte MG relié. Première synchronisation en cours.')
          onDone()
        },
      },
    )
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <p className="text-sm text-muted">
        Les identifiants de l'application MG iSMART. Ils sont vérifiés auprès de MG, puis chiffrés
        sur votre serveur. MG n'accepte qu'une session : l'application officielle sera déconnectée.
      </p>
      <Field
        label="Adresse e-mail ou téléphone"
        value={username}
        onChange={(event) => setUsername(event.target.value)}
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        required
      />
      {isPhone && (
        <Field label="Indicatif du pays" name="country" defaultValue="33" inputMode="numeric" required />
      )}
      <Field
        label="Mot de passe MG"
        name="password"
        type="password"
        autoComplete="off"
        hint="En cas de refus, essayez avec un mot de passe de 16 lettres et chiffres au plus."
        required
      />
      {connect.error && (
        <p role="alert" className="text-sm text-danger">
          {connect.error.message}
        </p>
      )}
      <div className="flex gap-2.5">
        <Button type="submit" variant="primary" pending={connect.isPending}>
          {connect.isPending ? 'Vérification' : 'Relier le compte'}
        </Button>
        {onCancel && <Button onClick={onCancel}>Annuler</Button>}
      </div>
    </form>
  )
}

// Démonstration

const SCENARIOS = [
  ['normal', 'Tout va bien'],
  ['open', 'Voiture ouverte'],
  ['stale', 'Données anciennes'],
  ['unreachable', 'Voiture injoignable'],
  ['server_error', 'Serveurs MG en panne'],
  ['paused', "Application officielle active"],
  ['command_fails', 'Commandes refusées'],
  ['command_unconfirmed', 'Commandes sans confirmation'],
  ['started', 'Démarrage de la voiture'],
  ['alarm', 'Alerte de la voiture'],
] as const

function DemoSection() {
  const { data } = useDemoScenario(true)
  const change = useSetDemoScenario()
  const current = change.isPending ? change.variables : data?.scenario
  return (
    <Section title="Démonstration">
      <p className="text-sm text-muted">
        Choisissez une situation pour voir comment l'application réagit. Aucune voiture réelle n'est
        concernée.
      </p>
      <div role="radiogroup" aria-label="Situation simulée" className="mt-3 divide-y divide-line">
        {SCENARIOS.map(([value, label]) => {
          const checked = value === current
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={checked}
              onClick={() =>
                change.mutate(value, { onError: (error) => toast.error(message(error)) })
              }
              className="flex min-h-12.5 w-full items-center justify-between gap-4 text-left transition-colors hover:text-text"
            >
              <span className={checked ? undefined : 'text-muted'}>{label}</span>
              <span
                aria-hidden
                className={clsx(
                  'size-5 shrink-0 rounded-full border-2 transition-colors',
                  checked ? 'border-[6px] border-accent' : 'border-muted/45',
                )}
              />
            </button>
          )
        })}
      </div>
    </Section>
  )
}

// Notifications

const NOTIFICATIONS: [keyof Preferences, string, string][] = [
  ['notify_alarm', 'Alerte de la voiture', 'Anomalie, alarme ou déplacement signalé par MG'],
  ['notify_vehicle_start', 'Voiture démarrée', 'À chaque démarrage, y compris les vôtres'],
  ['notify_schedule', 'Chauffage programmé', 'Lancé, ou pourquoi il ne l’a pas été'],
  ['notify_unlocked', 'Voiture restée déverrouillée', 'Après 15 minutes moteur arrêté'],
  ['notify_command_failed', 'Commande échouée', 'Ou restée sans confirmation'],
  ['notify_sync_error', 'Synchronisation interrompue', 'Après environ une heure sans réponse'],
  ['notify_vehicle_info', 'État de la voiture', 'Carburant bas, batterie 12 V, pneus'],
]

function NotificationsSection() {
  const { data: preferences } = usePreferences()
  const update = useUpdatePreferences()
  return (
    <Section title="Notifications">
      <PushRow />
      <div className="mt-2 divide-y divide-line">
        {NOTIFICATIONS.map(([key, label, hint]) => (
          <SwitchRow
            key={key}
            label={label}
            hint={hint}
            checked={preferences?.[key] ?? false}
            disabled={!preferences}
            onChange={(value) =>
              update.mutate({ [key]: value }, { onError: (error) => toast.error(message(error)) })
            }
          />
        ))}
      </div>
      <MgAlarms />
    </Section>
  )
}

const ALARM_LABELS: [keyof AlarmSwitches, string][] = [
  ['start', 'démarrage'],
  ['fault', 'anomalies'],
  ['motion', 'déplacement'],
]

/** MG n'envoie un message que si l'alerte est aussi activée sur le compte MG. */
function MgAlarms() {
  const { data, error } = useAlarmSwitches()
  const enable = useEnableAlarms()
  const { data: dashboard } = useDashboard()

  if (dashboard?.connection.status === 'not_configured') return null
  if (error) {
    return (
      <p className="mt-3 text-sm text-muted">
        Impossible de savoir pour l'instant quelles alertes sont activées chez MG.
      </p>
    )
  }
  if (!data) return <Skeleton className="mt-3 h-12" />

  const list = (wanted: boolean) =>
    ALARM_LABELS.filter(([key]) => data[key] === wanted).map(([, label]) => label)
  const on = list(true)
  const off = list(false)
  const missing = off.length > 0 || (data.start === null && data.fault === null)
  return (
    <div className="mt-3 text-sm text-muted">
      <p>
        MG n'envoie que les alertes activées sur votre compte MG.
        {on.length > 0 && ` Activées : ${on.join(', ')}.`}
        {off.length > 0 && ` Désactivées : ${off.join(', ')}.`}
        {data.start === null && data.fault === null && ' Aucune ne l’est pour l’instant.'}
      </p>
      {missing && (
        <Button
          className="mt-3"
          pending={enable.isPending}
          onClick={() =>
            enable.mutate(undefined, {
              onSuccess: (switches) =>
                toast(
                  switches.start || switches.fault
                    ? 'Alertes activées chez MG.'
                    : "MG n'a pas activé les alertes.",
                ),
              onError: (cause) => toast.error(message(cause)),
            })
          }
        >
          Activer chez MG
        </Button>
      )}
    </div>
  )
}

const PUSH_TEXT: Record<PushSupport, string> = {
  ready: 'Recevez les alertes sur cet appareil, même application fermée.',
  subscribed: 'Cet appareil est inscrit sur votre serveur et reçoit les alertes.',
  unconfirmed:
    "Votre serveur n'a pas confirmé l'inscription de cet appareil : il ne reçoit peut-être pas les alertes.",
  denied:
    "Les notifications sont bloquées pour cette application. Réautorisez-les dans les réglages de l'appareil.",
  'install-first':
    "Sur iPhone, ajoutez d'abord l'application à l'écran d'accueil : Partager, puis « Sur l'écran d'accueil ». Ouvrez-la depuis cette icône, et revenez ici.",
  unsupported: 'Ce navigateur ne prend pas en charge les notifications.',
}

function PushRow() {
  const { data: config } = useAppConfig()
  const [support, setSupport] = useState<PushSupport | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    getPushSupport().then(setSupport, () => setSupport('unsupported'))
  }, [])

  if (!config || !support) return <Skeleton className="h-16" />
  if (!config.push_public_key) {
    return (
      <p className="text-sm text-muted">
        Les alertes s'affichent dans l'application. Pour les recevoir sur votre téléphone, ajoutez
        les clés VAPID à la configuration du serveur.
      </p>
    )
  }
  const publicKey = config.push_public_key
  const run = async (action: () => Promise<PushSupport>) => {
    setPending(true)
    try {
      setSupport(await action())
    } catch (error) {
      toast.error(message(error))
    } finally {
      setPending(false)
    }
  }
  const test = async () => {
    try {
      const { delivered } = await post<{ delivered: number }>('/notifications/push/test')
      toast(delivered > 0 ? 'Notification envoyée.' : "Aucun appareil n'a accepté l'envoi.")
    } catch (error) {
      toast.error(message(error))
    }
  }

  return (
    <>
      <p className="text-sm text-muted">{PUSH_TEXT[support]}</p>
      <div className="mt-3 flex gap-2.5 empty:hidden">
        {(support === 'ready' || support === 'unconfirmed') && (
          <Button
            variant="primary"
            pending={pending}
            onClick={() => run(() => subscribeToPush(publicKey))}
          >
            Activer sur cet appareil
          </Button>
        )}
        {support === 'subscribed' && (
          <>
            <Button onClick={test}>Envoyer un test</Button>
            <Button variant="quiet" pending={pending} onClick={() => run(unsubscribeFromPush)}>
              Désactiver
            </Button>
          </>
        )}
      </div>
    </>
  )
}

// Voiture

function VehicleSection() {
  const { data: preferences } = usePreferences()
  const { data: config } = useAppConfig()
  const { data: dashboard } = useDashboard()
  const update = useUpdatePreferences()
  const vehicle = dashboard?.vehicle
  const save = (change: Partial<Preferences>) =>
    update.mutate(change, { onError: (error) => toast.error(message(error)) })

  return (
    <Section title="Voiture">
      {vehicle && (
        <p className="text-sm text-muted">
          {[vehicle.name, vehicle.model_year, vehicle.series, `VIN •••${vehicle.vin_suffix}`]
            .filter(Boolean)
            .join(' · ')}
        </p>
      )}
      <div className="divide-y divide-line">
        <SwitchRow
          label="Ventiler avant de chauffer ou refroidir"
          hint="À activer seulement si la climatisation s'allume sans souffler. Consomme une commande de plus."
          checked={preferences?.fan_before_climate ?? false}
          disabled={!preferences}
          onChange={(value) => save({ fan_before_climate: value })}
        />
        <SwitchRow
          label="Afficher la batterie hybride"
          hint="MG ne documente pas cette valeur. Elle est probable, mais non vérifiée."
          checked={preferences?.show_hybrid_battery ?? false}
          disabled={!preferences}
          onChange={(value) => save({ show_hybrid_battery: value })}
        />
      </div>
      {config && (
        <p className="mt-3 text-sm text-muted">
          L'état est lu toutes les {config.poll_minutes} minutes sans réveiller la voiture
          {config.wake_hours > 0
            ? `, et une lecture complète a lieu toutes les ${config.wake_hours} heures pour ménager la batterie 12 V.`
            : '.'}
        </p>
      )}
    </Section>
  )
}

// Compte

function AccountSection({ user }: { user: User }) {
  const client = useQueryClient()
  const [changing, setChanging] = useState(false)
  const logout = async () => {
    try {
      await post('/auth/logout')
      client.setQueryData(keys.user, null)
    } catch (error) {
      toast.error(message(error))
    }
  }
  return (
    <Section title="Votre compte">
      <p className="text-sm text-muted">{user.email}</p>
      <div className="mt-4 flex flex-wrap gap-2.5">
        {user.mode === 'live' && (
          <Button onClick={() => setChanging(true)}>Changer le mot de passe</Button>
        )}
        <Button onClick={logout}>Se déconnecter</Button>
      </div>
      {user.mode === 'live' && <TwoFactor />}
      {user.mode === 'live' && <AskPassword />}
      {user.mode === 'live' && <Devices />}
      {user.mode === 'live' && <Shortcuts />}
      <Sheet open={changing} onOpenChange={setChanging} title="Changer le mot de passe">
        <PasswordForm onDone={() => setChanging(false)} />
      </Sheet>
    </Section>
  )
}

function AskPassword() {
  const { data: preferences } = usePreferences()
  const update = useUpdatePreferences()
  return (
    <div className="mt-4 border-y border-line">
      <SwitchRow
        label="Mot de passe pour déverrouiller"
        hint="Demandé aussi pour retirer le compte MG. Valable 5 minutes après chaque saisie."
        checked={preferences?.ask_password ?? false}
        disabled={!preferences || update.isPending}
        onChange={(value) =>
          update.mutate({ ask_password: value }, { onError: (error) => toast.error(message(error)) })
        }
      />
    </div>
  )
}

function Devices() {
  const { data } = useDeviceSessions()
  const disconnect = useDisconnectDevice()
  if (!data) return null
  return (
    <div className="mt-7">
      <h3 className="font-medium">Appareils connectés</h3>
      <p className="mt-0.5 text-sm text-muted">
        Déconnecter un appareil perdu coupe aussi ses notifications.
      </p>
      <ul className="mt-2 divide-y divide-line">
        {data.map((session) => (
          <li key={session.id} className="flex items-center justify-between gap-4 py-3">
            <span>
              {session.device}
              <span className="block text-sm text-muted">
                {session.current ? 'Cet appareil' : `Vu ${formatMoment(session.last_seen_at)}`}
                {session.notifications && ' · reçoit les alertes'}
              </span>
            </span>
            {!session.current && (
              <Button
                aria-label={`Déconnecter ${session.device}`}
                disabled={disconnect.isPending}
                onClick={() =>
                  disconnect.mutate(session.id, {
                    onSuccess: () => toast.success('Appareil déconnecté.'),
                    onError: (error) => toast.error(message(error)),
                  })
                }
              >
                Déconnecter
              </Button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function PasswordForm({ onDone }: { onDone: () => void }) {
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setPending(true)
    setError(null)
    try {
      await post('/auth/password', {
        current_password: form.get('current'),
        new_password: form.get('next'),
      })
      toast.success('Mot de passe changé. Vos autres appareils et vos clés de raccourci sont retirés.')
      onDone()
    } catch (cause) {
      setError(message(cause))
    } finally {
      setPending(false)
    }
  }
  return (
    <form onSubmit={submit} className="mt-5 grid gap-4">
      <Field label="Mot de passe actuel" name="current" type="password" autoComplete="current-password" required />
      <Field
        label="Nouveau mot de passe"
        name="next"
        type="password"
        autoComplete="new-password"
        minLength={12}
        hint="12 caractères minimum."
        required
      />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" variant="primary" pending={pending}>
        Changer le mot de passe
      </Button>
    </form>
  )
}
