import type { ClimateMode, Command, CommandStatus, CommandType } from '@/lib/api'

const CLIMATE_LABELS: Record<ClimateMode, string> = {
  heat: 'Chauffage',
  cool: 'Climatisation',
  fan: 'Ventilation',
  defrost: 'Dégivrage avant',
}

const LABELS: Record<CommandType, string> = {
  lock: 'Verrouillage',
  unlock: 'Déverrouillage',
  climate_start: 'Climatisation',
  climate_stop: 'Arrêt de la climatisation',
  seat_heat: 'Sièges chauffants',
  rear_window_heat: 'Dégivrage arrière',
  find_car: 'Appel de la voiture',
}

export function commandLabel({ type, params }: Pick<Command, 'type' | 'params'>): string {
  if (type === 'climate_start' && params.mode) return CLIMATE_LABELS[params.mode]
  return LABELS[type]
}

export const STATUS_LABELS: Record<CommandStatus, string> = {
  queued: 'Envoi',
  sent: 'Envoyée',
  processing: 'En cours',
  confirmed: 'Confirmée',
  received: 'Reçue',
  unconfirmed: 'Non confirmée',
  failed: 'Échouée',
}

export function commandOutcome(command: Command): string {
  switch (command.status) {
    case 'queued':
    case 'sent':
      return 'Commande envoyée au serveur MG.'
    case 'processing':
      return 'La voiture traite la commande.'
    case 'confirmed':
      return CONFIRMED[command.type]
    case 'received':
      return "La voiture a répondu. L'effet ne se mesure pas à distance."
    case 'unconfirmed':
    case 'failed':
      return command.detail ?? 'La commande a échoué.'
  }
}

const CONFIRMED: Record<CommandType, string> = {
  lock: 'La voiture est verrouillée.',
  unlock: 'La voiture est déverrouillée.',
  climate_start: 'La voiture indique que la climatisation est active.',
  climate_stop: 'La climatisation est arrêtée.',
  seat_heat: 'La voiture a appliqué le réglage des sièges.',
  rear_window_heat: 'La voiture a appliqué le réglage.',
  find_car: 'La voiture a répondu.',
}

export const statusTone = (status: CommandStatus) =>
  status === 'confirmed'
    ? 'ok'
    : status === 'failed'
      ? 'danger'
      : status === 'unconfirmed'
        ? 'warn'
        : 'neutral'
