import clsx from 'clsx'
import { LoaderCircle } from 'lucide-react'
import type { ComponentProps } from 'react'

const VARIANTS = {
  primary: 'metal disabled:bg-none disabled:bg-raised disabled:text-muted disabled:shadow-none',
  secondary: 'tile text-text disabled:text-muted',
  quiet: 'rounded-2xl text-text transition-colors hover:bg-raised disabled:text-muted',
  danger: 'tile text-danger disabled:text-muted',
}

type Variant = keyof typeof VARIANTS

const buttonClass = (variant: Variant, className?: string) =>
  clsx(
    'inline-flex min-h-12.5 items-center justify-center gap-2.5 px-5 font-medium narrow:tight narrow:px-3',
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
        'relative grid size-11 place-items-center rounded-full text-muted transition-colors hover:bg-raised hover:text-text disabled:opacity-50',
        className,
      )}
      {...props}
    />
  )
}
