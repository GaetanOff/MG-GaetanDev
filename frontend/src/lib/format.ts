const number = (digits: number) =>
  new Intl.NumberFormat('fr-FR', { minimumFractionDigits: digits, maximumFractionDigits: digits })

const whole = number(0)
const tenth = number(1)
const hundredth = number(2)

export const formatInt = (value: number) => whole.format(value)
export const formatTenth = (value: number) => tenth.format(value)
export const formatHundredth = (value: number) => hundredth.format(value)

/** Sous 100 km, le dixième compte. Au-delà, il encombre. */
export const formatKm = (value: number) =>
  value < 100 ? tenth.format(value) : whole.format(value)

const time = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' })
const dayMonth = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'long' })
const shortDay = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short' })
const weekday = new Intl.DateTimeFormat('fr-FR', {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
})
const monthOnly = new Intl.DateTimeFormat('fr-FR', { month: 'short' })
const longMonth = new Intl.DateTimeFormat('fr-FR', { month: 'long', year: 'numeric' })

/** Une date sans heure est un jour du calendrier. Le navigateur la lirait en UTC. */
function toDate(iso: string): Date {
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  return day ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3])) : new Date(iso)
}

export const formatTime = (iso: string) => time.format(new Date(iso))
export const formatShortDay = (iso: string) => shortDay.format(toDate(iso))
export const formatMonth = (iso: string) => monthOnly.format(toDate(iso))
export const formatLongMonth = (iso: string) => longMonth.format(toDate(iso))
export const formatDayMonth = (iso: string) => dayMonth.format(new Date(iso))

const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate())

const calendarDays = (from: Date, to: Date) =>
  Math.round((startOfDay(to).getTime() - startOfDay(from).getTime()) / 86_400_000)

export function formatDay(iso: string, now = new Date()): string {
  const date = new Date(iso)
  const days = calendarDays(date, now)
  if (days === 0) return "Aujourd'hui"
  if (days === 1) return 'Hier'
  const label = weekday.format(date)
  return label.charAt(0).toUpperCase() + label.slice(1)
}

export function formatAgo(iso: string, now = Date.now()): string {
  const minutes = Math.floor((now - new Date(iso).getTime()) / 60_000)
  if (minutes < 1) return "à l'instant"
  if (minutes < 60) return `il y a ${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `il y a ${hours} h`
  const days = calendarDays(new Date(iso), new Date(now))
  return days === 1 ? 'hier' : `il y a ${days} jours`
}

/** « aujourd'hui à 18:42 », « hier à 18:42 », « le 12 décembre à 18:42 » */
export function formatMoment(iso: string, now = new Date()): string {
  const day = formatDay(iso, now)
  if (day === "Aujourd'hui" || day === 'Hier') return `${day.toLowerCase()} à ${formatTime(iso)}`
  return `le ${dayMonth.format(new Date(iso))} à ${formatTime(iso)}`
}
