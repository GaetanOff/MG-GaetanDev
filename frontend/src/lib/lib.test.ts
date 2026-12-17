import { describe, expect, it } from 'vitest'
import { niceTicks } from '@/components/charts'
import { seatPrompt } from '@/components/command-confirm'
import { connectionNotice } from '@/components/connection-status'
import { describeOpenings } from '@/components/vehicle/body-map'
import { describeHeatedSeats } from '@/components/vehicle/heated-seats'
import { type Command, type CommandStatus, type Connection, type Dashboard, dropUnknown } from '@/lib/api'
import { climateEffect } from '@/lib/climate'
import { commandOutcome, sourceNote, statusTone } from '@/lib/commands'
import { describeDays, describeNextRun, describeThreshold } from '@/lib/schedule'
import {
  formatAgo,
  formatDay,
  formatKm,
  formatLongMonth,
  formatMoment,
  formatShortDay,
} from '@/lib/format'

const now = new Date('2026-12-16T18:00:00')

describe('climatisation', () => {
  const command = (created_at: string, change: Partial<Command> = {}): Command => ({
    id: created_at,
    type: 'climate_start',
    params: { mode: 'heat' },
    source: 'app',
    status: 'confirmed',
    error_code: null,
    detail: null,
    created_at,
    sent_at: null,
    accepted_at: null,
    finished_at: null,
    ...change,
  })
  const heat = command('2026-12-16T17:40:00Z')

  it('croit la voiture quand elle est précise, arrêt compris', () => {
    expect(climateEffect('off', [heat])).toBeNull()
    expect(climateEffect(undefined, [heat])).toBeNull()
    expect(climateEffect('fan', [heat])).toBe('fan')
  })

  it('distingue chaud et froid par la dernière commande confirmée', () => {
    const cool = command('2026-12-16T17:50:00Z', { params: { mode: 'cool' } })
    expect(climateEffect('on', [heat, cool])).toBe('cool')
    expect(climateEffect('on', [heat, { ...cool, status: 'failed' }])).toBe('heat')
    expect(climateEffect('on', [heat, { ...cool, status: 'processing' }])).toBe('heat')
  })

  it('ne devine pas quand rien ne tranche', () => {
    const later = '2026-12-16T17:50:00Z'
    expect(climateEffect('on', [])).toBe('on')
    expect(climateEffect('on', [heat, command(later, { type: 'climate_stop', params: {} })])).toBe('on')
    expect(
      climateEffect('on', [heat, command(later, { params: { mode: 'cool' }, status: 'unconfirmed' })]),
    ).toBe('on')
  })
})

describe('sièges chauffants', () => {
  it('nomme le siège qui chauffe, et se tait quand la voiture ne dit rien', () => {
    expect(describeHeatedSeats({ seat_heat_left: true, seat_heat_right: true })).toBe('Sièges chauffants')
    expect(describeHeatedSeats({ seat_heat_left: true, seat_heat_right: false })).toBe('Siège conducteur')
    expect(describeHeatedSeats({ seat_heat_right: true })).toBe('Siège passager')
    expect(describeHeatedSeats({ seat_heat_left: false, seat_heat_right: false })).toBeNull()
    expect(describeHeatedSeats({})).toBeNull()
  })

  it('demande confirmation pour allumer, jamais pour éteindre', () => {
    const both = { seat_heat_left: true, seat_heat_right: true }
    const driver = { seat_heat_left: true, seat_heat_right: false }
    expect(seatPrompt({ left: true, right: false }, {})).toMatchObject({
      title: 'Chauffer le siège conducteur ?',
      description: 'Le siège passager reste éteint.',
    })
    expect(seatPrompt({ left: true, right: true }, driver)).toMatchObject({
      title: 'Chauffer le siège passager ?',
      description: 'Le siège conducteur continue de chauffer.',
    })
    expect(seatPrompt({ left: true, right: false }, both)).toBeNull()
    expect(seatPrompt({ left: false, right: false }, driver)).toBeNull()
  })
})

describe('dates', () => {
  it('compte en jours de calendrier, pas en tranches de 24 h', () => {
    expect(formatDay('2026-12-15T23:50:00', now)).toBe('Hier')
    expect(formatDay('2026-12-16T00:05:00', now)).toBe("Aujourd'hui")
    expect(formatMoment('2026-12-12T08:05:00', now)).toBe('le 12 décembre à 08:05')
  })

  it('garde le jour du calendrier d’une date sans heure, quel que soit le fuseau', () => {
    expect(formatShortDay('2026-11-17')).toBe('17 nov.')
    expect(formatLongMonth('2025-12-01')).toBe('décembre 2025')
  })

  it('arrondit l’ancienneté vers le bas', () => {
    expect(formatAgo('2026-12-16T17:59:40', now.getTime())).toBe("à l'instant")
    expect(formatAgo('2026-12-16T16:01:00', now.getTime())).toBe('il y a 1 h')
    expect(formatAgo('2026-12-13T18:00:00', now.getTime())).toBe('il y a 3 jours')
    expect(formatAgo('2026-12-15T17:00:00', now.getTime())).toBe('hier')
    expect(formatAgo('2026-12-14T20:00:00', now.getTime())).toBe('il y a 2 jours')
  })

  it('garde le dixième pour les petites distances', () => {
    expect(formatKm(12.4)).toBe('12,4')
    expect(formatKm(13054.4).replace(/\s/g, ' ')).toBe('13 054')
  })
})

describe('ouvertures', () => {
  const closed = {
    door_driver: false,
    door_passenger: false,
    door_rear_left: false,
    door_rear_right: false,
    boot: false,
  }

  it('n’affirme rien sans donnée', () => {
    expect(describeOpenings({})).toEqual({ text: 'État des portes inconnu', open: false })
  })

  it('ne dit pas « portes fermées » si la voiture n’a transmis que le coffre', () => {
    expect(describeOpenings({ boot: false }).text).toBe('Rien de signalé ouvert')
  })

  it('accorde la phrase', () => {
    expect(describeOpenings(closed).text).toBe('Portes et coffre fermés')
    expect(describeOpenings({ ...closed, boot: true }).text).toBe('Coffre ouvert')
    expect(describeOpenings({ ...closed, door_driver: true }).text).toBe('Porte conducteur ouverte')
    expect(describeOpenings({ ...closed, door_driver: true, door_passenger: true }).text).toBe(
      'Porte conducteur et porte passager ouvertes',
    )
    expect(describeOpenings({ ...closed, door_driver: true, boot: true }).text).toBe(
      'Porte conducteur et coffre ouverts',
    )
  })
})

describe('valeurs inconnues', () => {
  it('traite null comme une absence, jamais comme « faux »', () => {
    const vehicle = { values: { locked: null, fuel_pct: 0, boot: false } }
    const cleaned = dropUnknown({ vehicle } as unknown as Dashboard)
    expect(cleaned.vehicle?.values).toEqual({ fuel_pct: 0, boot: false })
  })
})

describe('commandes', () => {
  const command = (status: CommandStatus, detail: string | null = null): Command => ({
    id: '1',
    type: 'lock',
    params: {},
    source: 'app',
    status,
    error_code: null,
    detail,
    created_at: '',
    sent_at: null,
    accepted_at: null,
    finished_at: null,
  })

  it('n’annonce la voiture verrouillée qu’une fois confirmée', () => {
    for (const status of ['queued', 'sent', 'processing', 'received', 'unconfirmed', 'failed'] as const) {
      expect(commandOutcome(command(status))).not.toContain('est verrouillée')
      expect(statusTone(status)).not.toBe('ok')
    }
    expect(commandOutcome(command('confirmed'))).toBe('La voiture est verrouillée.')
  })
})

describe('graduations', () => {
  it('tombent sur des valeurs rondes qui encadrent les données', () => {
    expect(niceTicks([205, 12], true)).toEqual([0, 100, 200, 300])
    expect(niceTicks([11960, 13054], false)).toEqual([11500, 12000, 12500, 13000, 13500])
  })

  it('supportent une série plate ou vide', () => {
    expect(niceTicks([], true)).toEqual([0, 1])
    const flat = niceTicks([13054], false)
    expect(flat.length).toBeGreaterThan(1)
    expect(flat[0]).toBeLessThanOrEqual(13054)
    expect(flat.at(-1)).toBeGreaterThanOrEqual(13054)
  })
})

describe('état de la connexion', () => {
  const connection = (status: Connection['status']): Connection => ({
    status,
    error_code: null,
    message: null,
    captured_at: null,
    last_sync_at: null,
    paused_until: null,
    refresh_available_at: null,
  })

  it('reste discret quand tout va bien', () => {
    expect(connectionNotice(connection('online'))).toBeNull()
    expect(connectionNotice(connection('syncing'))).toBeNull()
    expect(connectionNotice(connection('error'))).toBe('La synchronisation a échoué.')
  })
})

describe('chauffage programmé', () => {
  it('résume les jours comme on les dit', () => {
    expect(describeDays([0, 1, 2, 3, 4, 5, 6])).toBe('Tous les jours')
    expect(describeDays([4, 3, 2, 1, 0])).toBe('En semaine')
    expect(describeDays([5, 6])).toBe('Le week-end')
    expect(describeDays([1, 2, 3])).toBe('Du mardi au jeudi')
    expect(describeDays([0, 2, 4])).toBe('Lun., mer. et ven.')
    expect(describeDays([6, 0])).toBe('Lun. et dim.')
    expect(describeDays([2])).toBe('Le mercredi')
  })

  it('annonce le prochain chauffage', () => {
    expect(describeNextRun('2026-12-16T19:30:00', now)).toBe("aujourd'hui à 19:30")
    expect(describeNextRun('2026-12-17T07:40:00', now)).toBe('demain à 07:40')
    expect(describeNextRun('2026-12-21T07:40:00', now)).toBe('lundi à 07:40')
  })

  it('écrit le seuil avec un vrai signe moins', () => {
    expect(describeThreshold(null)).toBeNull()
    expect(describeThreshold(3)).toBe('sous 3 °C')
    expect(describeThreshold(-2)).toBe('sous −2 °C')
  })

  it("ne précise que les commandes lancées hors de l'app", () => {
    expect(sourceNote('app')).toBeNull()
    expect(sourceNote('schedule')).toBe('programmé')
    expect(sourceNote('shortcut')).toBe('par raccourci')
  })
})
