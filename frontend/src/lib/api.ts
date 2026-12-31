export type AppMode = 'demo' | 'live'

export type ConnectionStatus =
  | 'not_configured'
  | 'syncing'
  | 'paused'
  | 'error'
  | 'unavailable'
  | 'stale'
  | 'online'

export interface Connection {
  status: ConnectionStatus
  error_code: string | null
  message: string | null
  captured_at: string | null
  last_sync_at: string | null
  paused_until: string | null
  refresh_available_at: string | null
}

export type ClimateState = 'off' | 'fan' | 'on' | 'defrost'

/** Un champ absent n'est pas communiqué par la voiture. Il ne vaut jamais « faux ». */
export interface VehicleValues {
  locked?: boolean
  door_driver?: boolean
  door_passenger?: boolean
  door_rear_left?: boolean
  door_rear_right?: boolean
  boot?: boolean
  bonnet?: boolean
  window_driver?: boolean
  window_passenger?: boolean
  window_rear_left?: boolean
  window_rear_right?: boolean
  engine_running?: boolean
  fuel_pct?: number
  fuel_range_km?: number
  odometer_km?: number
  interior_temp_c?: number
  exterior_temp_c?: number
  aux_battery_v?: number
  tyre_front_left_bar?: number
  tyre_front_right_bar?: number
  tyre_rear_left_bar?: number
  tyre_rear_right_bar?: number
  climate?: ClimateState
  seat_heat_left?: boolean
  seat_heat_right?: boolean
  hybrid_battery_raw?: number
  latitude?: number
  longitude?: number
  position_at?: string
}

export type CommandType =
  | 'lock'
  | 'unlock'
  | 'climate_start'
  | 'climate_stop'
  | 'seat_heat'
  | 'find_car'

export type ClimateMode = 'fan' | 'cool' | 'heat' | 'defrost'

export interface CommandParams {
  mode?: ClimateMode
  left?: boolean
  right?: boolean
  horn?: boolean
}

export type CommandStatus =
  | 'queued'
  | 'sent'
  | 'processing'
  | 'confirmed'
  | 'received'
  | 'unconfirmed'
  | 'failed'

/** Qui a demandé la commande : vous dans l'app, une programmation ou un raccourci. */
export type CommandSource = 'app' | 'schedule' | 'shortcut'

export interface Command {
  id: string
  /** Le dégivrage arrière n'est plus proposé, mais l'historique en garde la trace. */
  type: CommandType | 'rear_window_heat'
  params: CommandParams
  source: CommandSource
  status: CommandStatus
  error_code: string | null
  detail: string | null
  created_at: string
  sent_at: string | null
  accepted_at: string | null
  finished_at: string | null
}

export interface CommandCapability {
  type: CommandType
  /** Modes de climatisation proposés. null : tous. */
  modes: ClimateMode[] | null
}

export interface Vehicle {
  name: string
  model_year: string | null
  series: string | null
  color: string | null
  vin_suffix: string
  values: VehicleValues
  doors_observed_at: string | null
  locked_observed_at: string | null
  /** La voiture a roulé depuis, sans que le GPS donne une nouvelle position. */
  position_unconfirmed: boolean
  /** L'autonomie n'a pas été recalculée depuis le dernier trajet. */
  range_outdated: boolean
  commands: CommandCapability[]
}

export interface Dashboard {
  connection: Connection
  vehicle: Vehicle | null
  active_command: Command | null
}

export interface Consumption {
  value: number
  margin: number
  litres: number
}

export interface Trip {
  id: number
  started_at: string
  ended_at: string
  /** Rien ne date le départ : `started_at` ne sert alors qu'au tri. */
  start_unknown: boolean
  distance_km: number
  start_odometer_km: number
  end_odometer_km: number
  fuel_start_pct: number | null
  fuel_end_pct: number | null
  refuelled: boolean
  in_progress: boolean
  consumption: Consumption | null
}

export type StatsRange = '30d' | '90d' | '1y'

export interface Stats {
  range: StatsRange
  collecting_since: string | null
  distance_km: number
  trip_count: number
  consumption: Consumption | null
  distance_unit: 'day' | 'week' | 'month'
  distance: { start: string; distance_km: number; trips: number }[]
  consumption_unit: 'week' | 'month'
  consumption_trend: { start: string; consumption: Consumption | null }[]
  odometer: { at: string; km: number }[]
}

export type JournalKind = 'trip' | 'command' | 'event'

export interface JournalEntry {
  id: string
  kind: JournalKind
  at: string
  /** À renvoyer pour lire la suite. */
  cursor: string
  trip: Trip | null
  command: Command | null
  event: { type: string; title: string; body: string } | null
}

export interface Notification {
  id: number
  type: string
  title: string
  body: string
  occurred_at: string
  read_at: string | null
}

export interface Preferences {
  notify_unlocked: boolean
  notify_sync_error: boolean
  notify_command_failed: boolean
  notify_vehicle_info: boolean
  notify_alarm: boolean
  notify_vehicle_start: boolean
  notify_schedule: boolean
  fan_before_climate: boolean
  show_hybrid_battery: boolean
  ask_password: boolean
}

/** Chauffage programmé. Heure du serveur, jours de 0 (lundi) à 6 (dimanche). */
export interface ClimateSchedule {
  id: number
  enabled: boolean
  start_time: string
  weekdays: number[]
  /** Seulement si la prévision est sous ce seuil, en °C. null : chaque fois. */
  below_c: number | null
  next_run_at: string | null
}

export type ScheduleInput = Pick<ClimateSchedule, 'start_time' | 'weekdays' | 'below_c' | 'enabled'>

export type ShortcutAction = 'read' | 'lock' | 'climate' | 'find_car' | 'unlock'

/** Clé d'un raccourci Siri. Le serveur n'en garde que l'empreinte. */
export interface ShortcutKey {
  id: string
  name: string
  actions: ShortcutAction[]
  created_at: string
  last_used_at: string | null
}

/** Seule réponse qui contient la clé elle-même : elle n'est plus jamais renvoyée. */
export interface CreatedShortcutKey {
  key: ShortcutKey
  token: string
}

/** Alertes activées chez MG. null : type absent sur cette voiture. */
export interface AlarmSwitches {
  start: boolean | null
  fault: boolean | null
  motion: boolean | null
}

export interface AppConfig {
  map_style_url: string
  poll_minutes: number
  wake_hours: number
  tank_capacity_l: number
  push_public_key: string | null
}

export interface SaicAccount {
  configured: boolean
  username: string | null
  updated_at: string | null
  session: 'active' | 'idle' | 'paused' | 'invalid_credentials' | 'not_configured'
}

/** Appareil connecté à l'application. */
export interface DeviceSession {
  id: string
  device: string
  created_at: string
  last_seen_at: string
  current: boolean
  notifications: boolean
}

export interface User {
  email: string
  mode: AppMode
}

/** Mot de passe juste : il reste le code de l'application d'authentification. */
export interface TotpChallenge {
  totp_required: true
  challenge: string
}

export const needsCode = (reply: User | TotpChallenge): reply is TotpChallenge =>
  'totp_required' in reply

export interface TotpStatus {
  enabled: boolean
  recovery_codes_left: number
}

export interface TotpSetup {
  secret: string
  uri: string
  qr_code: string
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }

  get isOffline() {
    return this.code === 'offline'
  }

  /** La demande a pu être exécutée : la réponse s'est perdue, ou n'est pas celle du serveur. */
  get isOutcomeUnknown() {
    return this.isOffline || this.code === 'internal_error' || this.code === 'bad_response' ||
      (this.status >= 500 && this.code === 'http_error')
  }
}

const TIMEOUT_MS = 70_000

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      credentials: 'same-origin',
      signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: {
        ...(method === 'GET' ? {} : { 'X-MGC-Request': '1' }),
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'offline', 'Votre serveur est injoignable. Vérifiez votre connexion.')
  }
  if (response.status === 204) return undefined as T
  const payload: unknown = await response.json().catch(() => undefined)
  if (!response.ok) {
    const error = (payload as { error?: { code?: string; message?: string } } | null)?.error
    throw new ApiError(
      response.status,
      error?.code ?? 'http_error',
      error?.message ?? 'La demande a échoué. Réessayez.',
    )
  }
  // Une page de maintenance ou de connexion du proxy arrive en 200, mais ce n'est pas une réponse.
  if (typeof payload !== 'object' || payload === null) throw unreadable(response.status)
  return payload as T
}

const unreadable = (status: number) =>
  new ApiError(
    status,
    'bad_response',
    'Réponse illisible. Votre serveur ou son proxy est peut-être en maintenance.',
  )

/** Vérifie la présence d'un champ indispensable avant d'afficher quoi que ce soit. */
export function withField<T extends object>(payload: T, field: keyof T): T {
  if (!(field in payload)) throw unreadable(200)
  return payload
}

/** Une valeur nulle et une valeur absente disent la même chose : la voiture ne la donne pas. */
export function dropUnknown(dashboard: Dashboard): Dashboard {
  const { vehicle } = dashboard
  if (!vehicle) return dashboard
  const known = Object.entries(vehicle.values ?? {}).filter(([, value]) => value != null)
  return { ...dashboard, vehicle: { ...vehicle, values: Object.fromEntries(known) } }
}

export const get = <T>(path: string) => request<T>('GET', path)
export const post = <T>(path: string, body?: unknown) => request<T>('POST', path, body)
export const put = <T>(path: string, body?: unknown) => request<T>('PUT', path, body)
export const patch = <T>(path: string, body?: unknown) => request<T>('PATCH', path, body)
export const del = <T>(path: string, body?: unknown) => request<T>('DELETE', path, body)

export const isCommandActive = (command: Command | null | undefined) =>
  !!command && ['queued', 'sent', 'processing'].includes(command.status)
