import { AnimatePresence, motion } from 'motion/react'
import large from '@/assets/mg3-1620.webp'
import small from '@/assets/mg3-840.webp'
import { ClimateScene } from '@/components/vehicle/climate-scene'
import { type ClimateEffect, EFFECTS } from '@/lib/climate'

interface VehicleStageProps {
  /** Incrémenté à chaque verrouillage confirmé : les clignotants répondent. */
  flash?: number
  /** Données absentes ou anciennes : la voiture reste visible, mais éteinte. */
  dimmed?: boolean
  /** Chauffage, froid ou ventilation en marche. */
  climate?: ClimateEffect | null
  className?: string
}

// Centres des optiques, en pourcentage de l'image.
const HEADLIGHTS = [
  { left: '56%', top: '47.8%', width: '25%', strength: 0.75 },
  { left: '92.4%', top: '46.5%', width: '9%', strength: 0.6 },
]
const INDICATORS = [
  { left: '56%', top: '47.8%', width: '30%', strength: 1 },
  { left: '92.4%', top: '46.5%', width: '15%', strength: 1 },
  { left: '27.8%', top: '28%', width: '9%', strength: 0.9 },
]

export function VehicleStage({ flash = 0, dimmed, climate, className }: VehicleStageProps) {
  // Une voiture éteinte à l'écran ne peut pas sembler chauffer.
  const effect = dimmed ? null : climate
  return (
    <div className={`studio ${dimmed ? '[--sol:0.35]' : ''} ${className ?? ''}`}>
      <AnimatePresence>
        {effect && (
          <motion.div
            key={effect}
            aria-hidden
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.8 }}
            className="pointer-events-none absolute inset-x-0 top-[62%] -bottom-[16%] -z-1"
          >
            <div
              className="breathe size-full"
              style={{
                background: `radial-gradient(50% 50%, color-mix(in srgb, ${EFFECTS[effect].tint} 50%, transparent), color-mix(in srgb, ${EFFECTS[effect].tint} 18%, transparent) 55%, transparent)`,
              }}
            />
          </motion.div>
        )}
      </AnimatePresence>
      <div className="relative mx-auto aspect-[1620/840] short:max-w-96">
        <motion.img
          src={large}
          srcSet={`${small} 840w, ${large} 1620w`}
          sizes="(min-width: 60rem) 52rem, 100vw"
          width={1620}
          height={840}
          alt="MG3 Hybrid+ Luxury gris foncé, vue de trois quarts avant"
          fetchPriority="high"
          draggable={false}
          initial={{ opacity: 0 }}
          animate={{ opacity: dimmed ? 0.5 : 1 }}
          transition={{ duration: 0.7, ease: 'easeOut' }}
          className="size-full select-none"
        />
        {!dimmed && (
          <motion.div
            aria-hidden
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.55, duration: 0.5 }}
          >
            {HEADLIGHTS.map((light) => (
              <Glow key={light.left} {...light} color="214 228 242" />
            ))}
          </motion.div>
        )}
        <AnimatePresence>
          {effect && (
            <motion.div
              key={effect}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.8 }}
              className="absolute inset-0"
            >
              <ClimateScene effect={effect} />
            </motion.div>
          )}
        </AnimatePresence>
        {flash > 0 && (
          <div key={flash} aria-hidden className="hazard">
            {INDICATORS.map((light) => (
              <Glow key={light.left} {...light} color="255 164 56" />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

interface GlowProps {
  left: string
  top: string
  width: string
  color: string
  strength: number
}

function Glow({ left, top, width, color, strength }: GlowProps) {
  return (
    <div
      className="absolute aspect-[2/1] -translate-x-1/2 -translate-y-1/2 mix-blend-screen"
      style={{
        left,
        top,
        width,
        background: `radial-gradient(closest-side, rgb(${color} / ${strength}), rgb(${color} / ${strength * 0.22}) 45%, transparent)`,
      }}
    />
  )
}
