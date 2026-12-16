import clsx from 'clsx'
import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { IconButton } from '@/components/ui/button'
import type { Command, CommandStatus } from '@/lib/api'
import { useCommandCenter } from '@/lib/command-center'
import { STATUS_LABELS, commandLabel, commandOutcome, statusTone } from '@/lib/commands'

const PROGRESS: Record<CommandStatus, number> = {
  queued: 0,
  sent: 1,
  processing: 2,
  confirmed: 3,
  received: 3,
  unconfirmed: 3,
  failed: 3,
}

const TONES = {
  ok: { bar: 'bg-ok', text: 'text-ok' },
  warn: { bar: 'bg-warn', text: 'text-warn' },
  danger: { bar: 'bg-danger', text: 'text-danger' },
  neutral: { bar: 'bg-accent', text: 'text-text' },
}

/** Suit la commande en cours sur toutes les pages : envoyée, en cours, puis son issue réelle. */
export function CommandTracker() {
  const { command, sending, busy, dismiss } = useCommandCenter()
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--nav-height)+var(--safe-bottom))] z-30 px-3 pb-3 lg:inset-x-auto lg:right-6 lg:bottom-3 lg:w-96 lg:px-0"
    >
      {sending && !command && (
        <p className="flex items-baseline justify-between gap-3 rounded-xl bg-raised px-4.5 py-3.5">
          <span className="font-medium">{sending}</span>
          <span className="text-sm text-muted">Envoi au serveur…</span>
        </p>
      )}
      <AnimatePresence>
        {command && (
          <motion.div
            key={command.id}
            initial={{ y: 24, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 16, opacity: 0 }}
            transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
            className="pointer-events-auto rounded-xl bg-raised py-3.5 pr-2 pl-4.5 shadow-[0_12px_32px_rgb(0_0_0/0.45)]"
          >
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <p className="flex items-baseline justify-between gap-3">
                  <span className="font-medium">{commandLabel(command)}</span>
                  <span className={clsx('text-sm', TONES[statusTone(command.status)].text)}>
                    {STATUS_LABELS[command.status]}
                  </span>
                </p>
                <p className="mt-0.5 text-sm text-muted">{commandOutcome(command)}</p>
              </div>
              {busy ? (
                <span className="w-2" />
              ) : (
                <IconButton label="Fermer" className="-mt-2" onClick={dismiss}>
                  <X className="size-4.5" aria-hidden />
                </IconButton>
              )}
            </div>
            <Steps command={command} />
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

function Steps({ command }: { command: Command }) {
  const reached = PROGRESS[command.status]
  return (
    <div aria-hidden className="mt-3 mr-2.5 grid grid-cols-3 gap-1">
      {[1, 2, 3].map((step) => (
        <span key={step} className="h-[3px] overflow-hidden rounded-full bg-line">
          <span
            className={clsx(
              'block h-full rounded-full transition-[width] duration-500 ease-out-soft',
              TONES[statusTone(command.status)].bar,
              reached >= step ? 'w-full' : 'w-0',
            )}
          />
        </span>
      ))}
    </div>
  )
}
