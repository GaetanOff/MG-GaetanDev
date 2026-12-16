import clsx from 'clsx'
import { LoaderCircle } from 'lucide-react'
import type { ComponentProps } from 'react'

const VARIANTS = {
  primary: 'bg-accent text-bg hover:bg-text disabled:bg-raised disabled:text-muted',
  secondary: 'bg-raised text-text hover:bg-line disabled:text-muted',
  quiet: 'text-text hover:bg-surface disabled:text-muted',
  danger: 'bg-raised text-danger hover:bg-line disabled:text-muted',
}

type Variant = keyof typeof VARIANTS

const buttonClass = (variant: Variant, className?: string) =>
  clsx(
    'inline-flex min-h-12 items-center justify-center gap-2 rounded-lg px-5 font-medium transition-colors active:scale-[0.985] disabled:active:scale-100',
    VARIANTS[variant],
    className,
  )

interface ButtonProps extends ComponentProps<'button'> {
  variant?: Variant
  pending?: boolean
}

export function Button({
  variant = 'secondary',
  pending = false,
  className,
  children,
  disabled,
  ...props
}: ButtonProps) {
  return (
    <button
      type="button"
      className={buttonClass(variant, className)}
      disabled={disabled || pending}
      aria-busy={pending || undefined}
      {...props}
    >
      {pending && <LoaderCircle className="size-4.5 animate-spin" aria-hidden />}
      {children}
    </button>
  )
}

interface ButtonLinkProps extends ComponentProps<'a'> {
  variant?: Variant
}

export function ButtonLink({ variant = 'secondary', className, ...props }: ButtonLinkProps) {
  return <a className={buttonClass(variant, className)} {...props} />
}

interface IconButtonProps extends ComponentProps<'button'> {
  label: string
}

export function IconButton({ label, className, ...props }: IconButtonProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={clsx(
        'relative grid size-11 place-items-center rounded-full text-muted transition-colors hover:bg-surface hover:text-text disabled:opacity-50',
        className,
      )}
      {...props}
    />
  )
}
