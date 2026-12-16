import type { CSSProperties } from 'react'
import { type ClimateEffect, EFFECTS } from '@/lib/climate'

// Contours des vitres, relevés sur l'image de 1620 × 840. Le rétroviseur reste devant la lumière.
const GLASS = [
  'M545 65C640 50 800 52 900 66c100 20 220 82 308 154-168 12-408 6-553 0-30-60-65-110-110-155Z',
  'M360 232c8-52 22-112 42-157 38-7 78-1 103 17 35 28 60 68 80 103l-38 28v-23c-7-20-32-26-77-26-40 0-68 6-70 22l2 22 18 18Z',
  'M182 206c23-56 63-94 118-114l74-15c-18 48-29 103-39 154-55-1-110-9-153-25Z',
]

// Ondes de chaleur, au pied du pare-brise et sur le capot.
const WAVES = [
  { x: 690, y: 205, delay: 0 },
  { x: 800, y: 215, delay: -1.5 },
  { x: 910, y: 218, delay: -0.6 },
  { x: 1020, y: 222, delay: -2.2 },
  { x: 1130, y: 232, delay: -1.1 },
]

const FLAKES = [
  { x: 560, y: -20, size: 1, delay: 0 },
  { x: 700, y: 60, size: 0.7, delay: -2.1 },
  { x: 820, y: -40, size: 1.15, delay: -3.4 },
  { x: 930, y: 50, size: 0.8, delay: -0.9 },
  { x: 1060, y: -10, size: 1, delay: -2.7 },
  { x: 1180, y: 70, size: 1.2, delay: -4.2 },
  { x: 1320, y: 40, size: 0.75, delay: -1.6 },
  { x: 1430, y: 110, size: 1, delay: -3.8 },
]

// Filets d'air, du capot vers le hayon, comme en soufflerie.
const STREAMS = [
  { d: 'M1690 400C1450 312 1300 262 1200 234 1080 112 880 52 690 44 480 38 280 84 110 236', delay: 0 },
  { d: 'M1700 330C1450 246 1300 208 1200 172 1050 60 850 4 640 4 400 4 230 60 50 186', delay: -1.3 },
  { d: 'M1700 262C1420 184 1290 146 1190 106 1040 8 850-40 640-40 380-40 190 18 10 128', delay: -0.6 },
  { d: 'M1700 470C1500 384 1330 318 1190 288 1000 250 820 252 660 262', delay: -2 },
]

const delayed = (seconds: number): CSSProperties => ({ animationDelay: `${seconds}s` })

/** Ce qui se passe dans la voiture se voit dehors : l'habitacle s'éclaire, et l'air bouge. */
export function ClimateScene({ effect }: { effect: ClimateEffect }) {
  return (
    <svg
      viewBox="0 0 1620 840"
      aria-hidden
      style={{ color: EFFECTS[effect].tint }}
      className="pointer-events-none absolute inset-0 size-full overflow-visible"
      data-climate={effect}
    >
      <defs>
        <radialGradient id="habitacle" gradientUnits="userSpaceOnUse" cx="760" cy="240" r="620">
          <stop offset="0" stopColor="currentColor" stopOpacity="0.8" />
          <stop offset="0.5" stopColor="currentColor" stopOpacity="0.4" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0.12" />
        </radialGradient>
        <linearGradient id="onde" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="currentColor" stopOpacity="0" />
          <stop offset="0.5" stopColor="currentColor" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      <g className="breathe" fill="url(#habitacle)">
        {GLASS.map((d) => (
          <path key={d} d={d} />
        ))}
      </g>
      {(effect === 'heat' || effect === 'defrost') &&
        WAVES.map(({ x, y, delay }) => (
          <path
            key={x}
            d={`M${x} ${y}c-26-32 26-62 0-94s26-62 0-94`}
            fill="none"
            stroke="url(#onde)"
            strokeWidth="11"
            strokeLinecap="round"
            className="heat-wave"
            style={delayed(delay)}
          />
        ))}
      {effect === 'cool' &&
        FLAKES.map(({ x, y, size, delay }) => (
          <g key={x} transform={`translate(${x} ${y}) scale(${size})`}>
            <path
              d="M0-26V26M-22.5-13 22.5 13M-22.5 13 22.5-13M-7-21 0-14 7-21M-7 21 0 14 7 21M14.7-16.6 12-7l9.7 2.6M-14.7 16.6-12 7l-9.7-2.6M-14.7-16.6-12-7l-9.7 2.6M14.7 16.6 12 7l9.7-2.6"
              fill="none"
              stroke="#e3f2ff"
              strokeWidth="4.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="snowflake"
              style={delayed(delay)}
            />
          </g>
        ))}
      {(effect === 'fan' || effect === 'on') &&
        STREAMS.map(({ d, delay }) => (
          <path
            key={d}
            d={d}
            pathLength={100}
            fill="none"
            stroke="currentColor"
            strokeWidth="5"
            strokeLinecap="round"
            strokeDasharray="20 100"
            className="air-stream"
            style={delayed(delay)}
          />
        ))}
    </svg>
  )
}
