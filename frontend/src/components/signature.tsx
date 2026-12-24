import clsx from 'clsx'

export function Signature({ className }: { className?: string }) {
  return (
    <p className={clsx('text-center text-sm text-muted', className)}>
      Développé par{' '}
      <a
        href="https://gaetandev.fr/"
        target="_blank"
        rel="noreferrer"
        className="inline-block py-2 font-medium text-text underline decoration-muted/50 underline-offset-4 transition-colors hover:decoration-text"
      >
        Gaëtan FAUCHER
      </a>
    </p>
  )
}
