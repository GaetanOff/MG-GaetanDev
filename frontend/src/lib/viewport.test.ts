import { describe, expect, it } from 'vitest'
import { missingHeight, placeFixed } from '@/lib/viewport'

const rest = { innerHeight: 852, offsetTop: 0, height: 852, scale: 1, typing: false }

describe('éléments fixes', () => {
  it('ne bougent pas quand l’écran montre toute la page', () => {
    expect(placeFixed(rest)).toEqual({ barTop: 0, barBottom: 0, sheetBottom: 0, visibleHeight: null })
  })

  it('suivent l’écran qu’iOS laisse décalé après le clavier', () => {
    expect(placeFixed({ ...rest, offsetTop: 24 })).toMatchObject({ barTop: 24, barBottom: -24 })
    expect(placeFixed({ ...rest, offsetTop: 24, height: 828 })).toMatchObject({ barTop: 24, barBottom: 0 })
  })

  it('laissent la barre sous le clavier, et posent la feuille dessus', () => {
    const typing = placeFixed({ ...rest, offsetTop: 40, height: 476, typing: true })
    expect(typing).toEqual({ barTop: 0, barBottom: 0, sheetBottom: 336, visibleHeight: 476 })
    // Le champ a perdu le focus, mais le clavier n'est pas encore descendu.
    expect(placeFixed({ ...rest, height: 516 })).toMatchObject({ barTop: 0, barBottom: 0 })
  })

  it('ne suivent pas une page agrandie avec deux doigts', () => {
    expect(placeFixed({ ...rest, scale: 2, offsetTop: 90, height: 426 })).toEqual({
      barTop: 0,
      barBottom: 0,
      sheetBottom: 0,
      visibleHeight: null,
    })
  })
})

describe('hauteur oubliée par iOS', () => {
  const screen = { width: 430, height: 932 }

  it('se mesure sur l’écran entier, dans les deux sens', () => {
    expect(missingHeight(screen, { width: 430, height: 932 })).toBe(0)
    expect(missingHeight(screen, { width: 430, height: 873 })).toBe(59)
    expect(missingHeight(screen, { width: 932, height: 430 })).toBe(0)
    expect(missingHeight(screen, { width: 932, height: 371 })).toBe(59)
  })

  it('ignore le clavier', () => {
    expect(missingHeight(screen, { width: 430, height: 560 })).toBe(0)
  })
})
