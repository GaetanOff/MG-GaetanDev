import type { ReactNode } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const LINE = 'var(--color-line)'
const MUTED = 'var(--color-muted)'
const ACCENT = 'var(--color-accent)'
const BG = 'var(--color-bg)'

const tick = { fill: MUTED, fontSize: 12, fontFamily: 'var(--font-read)' }

export interface ChartPoint {
  label: string
  /** Libellé complet, pour l'infobulle et le tableau. */
  title: string
  value: number | null
  detail?: string
}

interface ChartProps {
  points: ChartPoint[]
  unit: string
  format: (value: number) => string
  caption: string
}

interface TooltipContentProps {
  active?: boolean
  payload?: readonly { payload?: unknown }[]
  unit: string
  format: (value: number) => string
}

function TooltipContent({ active, payload, unit, format }: TooltipContentProps) {
  const point = payload?.[0]?.payload as ChartPoint | undefined
  if (!active || !point || point.value === null) return null
  return (
    <div className="rounded-lg bg-raised px-3 py-2 text-sm shadow-[0_8px_24px_rgb(0_0_0/0.4)]">
      <p className="text-muted">{point.title}</p>
      <p className="reading text-base">
        {format(point.value)} {unit}
      </p>
      {point.detail && <p className="text-xs text-muted">{point.detail}</p>}
    </div>
  )
}

/** Le tracé est décoratif pour les lecteurs d'écran : le tableau porte les mêmes valeurs. */
function Frame({ points, unit, format, caption, children }: ChartProps & { children: ReactNode }) {
  return (
    <figure>
      <div className="h-52 w-full" aria-hidden>
        {children}
      </div>
      <details className="mt-2">
        <summary className="w-fit cursor-pointer text-xs text-muted">Voir les valeurs</summary>
        <table className="mt-2 w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead className="sr-only">
            <tr>
              <th>Période</th>
              <th>{unit}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {points.map((point) => (
              <tr key={point.title}>
                <th scope="row" className="py-1.5 text-left font-normal text-muted">
                  {point.title}
                </th>
                <td className="reading py-1.5 text-right">
                  {point.value === null ? 'Pas assez de données' : `${format(point.value)} ${unit}`}
                  {point.detail && <span className="text-muted"> ({point.detail})</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}

const axes = {
  x: {
    dataKey: 'label',
    tick,
    tickLine: false,
    axisLine: { stroke: LINE },
    minTickGap: 22,
    tickMargin: 8,
  },
  y: { tick, tickLine: false, axisLine: false, width: 44 },
} as const

const margin = { top: 8, right: 6, bottom: 0, left: -8 }

/** Graduations rondes (1, 2 ou 5 × 10ⁿ) qui encadrent les valeurs. */
export function niceTicks(values: number[], fromZero: boolean, count = 4): number[] {
  if (values.length === 0) return [0, 1]
  const max = Math.max(...values)
  const min = fromZero ? 0 : Math.min(...values)
  const rough = (max - min || Math.abs(max) || 1) / count
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = ([1, 2, 5, 10].find((factor) => factor * power >= rough) ?? 10) * power
  const first = Math.floor(min / step)
  const last = Math.max(Math.ceil(max / step), first + 1)
  return Array.from({ length: last - first + 1 }, (_, index) =>
    Number(((first + index) * step).toPrecision(12)),
  )
}

function useScale(points: ChartPoint[], fromZero: boolean) {
  const ticks = niceTicks(
    points.flatMap((point) => (point.value === null ? [] : [point.value])),
    fromZero,
  )
  return { ticks, domain: [ticks[0] ?? 0, ticks.at(-1) ?? 1], interval: 0 } as const
}

const formatTick = (value: number) => value.toLocaleString('fr-FR')

export function Columns(props: ChartProps) {
  const scale = useScale(props.points, true)
  return (
    <Frame {...props}>
      <ResponsiveContainer>
        <BarChart
          data={props.points}
          margin={margin}
          barCategoryGap="22%"
          accessibilityLayer={false}
        >
          <CartesianGrid vertical={false} stroke={LINE} />
          <XAxis {...axes.x} />
          <YAxis {...axes.y} {...scale} tickFormatter={formatTick} />
          <Tooltip
            cursor={{ fill: 'var(--color-surface)' }}
            content={<TooltipContent unit={props.unit} format={props.format} />}
          />
          <Bar
            dataKey="value"
            fill={ACCENT}
            fillOpacity={0.82}
            activeBar={{ fillOpacity: 1 }}
            radius={[4, 4, 0, 0]}
            maxBarSize={24}
            isAnimationActive={false}
          />
        </BarChart>
      </ResponsiveContainer>
    </Frame>
  )
}

interface TrendProps extends ChartProps {
  /** Faux pour un kilométrage : partir de zéro écraserait la courbe. */
  fromZero?: boolean
  dots?: boolean
}

export function Trend({ fromZero = false, dots = false, ...props }: TrendProps) {
  const scale = useScale(props.points, fromZero)
  return (
    <Frame {...props}>
      <ResponsiveContainer>
        <LineChart data={props.points} margin={margin} accessibilityLayer={false}>
          <CartesianGrid vertical={false} stroke={LINE} />
          <XAxis {...axes.x} />
          <YAxis {...axes.y} {...scale} tickFormatter={formatTick} />
          <Tooltip
            cursor={{ stroke: MUTED, strokeWidth: 1 }}
            content={<TooltipContent unit={props.unit} format={props.format} />}
          />
          <Line
            dataKey="value"
            stroke={ACCENT}
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            // Une période sans données reste un trou : la relier inventerait une valeur.
            connectNulls={false}
            dot={dots ? { r: 4, fill: ACCENT, stroke: BG, strokeWidth: 2 } : false}
            activeDot={{ r: 5, fill: ACCENT, stroke: BG, strokeWidth: 2 }}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </Frame>
  )
}
