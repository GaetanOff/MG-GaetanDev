import { formatTime } from '@/lib/format'

/** Du lundi (0) au dimanche (6), comme le serveur. */
export const DAYS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
export const DAY_LETTERS = ['L', 'M', 'M', 'J', 'V', 'S', 'D']
export const WORKDAYS = [0, 1, 2, 3, 4]

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)
const short = (day: number) => `${DAYS[day]!.slice(0, 3)}.`

/** « Tous les jours », « En semaine », « Du mardi au jeudi », « Lun., mer. et ven. » */
export function describeDays(days: number[]): string {
  const sorted = [...new Set(days)].sort((a, b) => a - b)
  const key = sorted.join(',')
  if (sorted.length === 7) return 'Tous les jours'
  if (key === '0,1,2,3,4') return 'En semaine'
  if (key === '5,6') return 'Le week-end'
  const first = sorted[0]
  const last = sorted.at(-1)
  if (first === undefined || last === undefined) return 'Aucun jour'
  if (sorted.length === 1) return `Le ${DAYS[first]}`
  if (sorted.length >= 3 && last - first === sorted.length - 1) {
    return `Du ${DAYS[first]} au ${DAYS[last]}`
  }
  const names = sorted.map(short)
  return capitalize(`${names.slice(0, -1).join(', ')} et ${names.at(-1)}`)
}

const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate())

/** « aujourd'hui à 07:40 », « demain à 07:40 », « lundi à 07:40 » : moins d'une semaine. */
export function describeNextRun(iso: string, now = new Date()): string {
  const date = new Date(iso)
  const days = Math.round((startOfDay(date).getTime() - startOfDay(now).getTime()) / 86_400_000)
  const day = days === 0 ? "aujourd'hui" : days === 1 ? 'demain' : DAYS[(date.getDay() + 6) % 7]
  return `${day} à ${formatTime(iso)}`
}

export const describeThreshold = (below: number | null) =>
  below === null ? null : `sous ${below} °C`.replace('-', '−')
