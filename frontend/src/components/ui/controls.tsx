import * as SwitchPrimitive from '@radix-ui/react-switch'
import clsx from 'clsx'
import { type ComponentProps, type ReactNode, useId } from 'react'

interface SwitchRowProps {
  label: string
  hint?: ReactNode
  checked: boolean
  disabled?: boolean
  onChange: (checked: boolean) => void
}

export function SwitchRow({ label, hint, checked, disabled, onChange }: SwitchRowProps) {
  const id = useId()
  return (
    <div className="flex items-center justify-between gap-6 py-4">
      <div className="min-w-0">
        <label htmlFor={id} className="block">
          {label}
        </label>
        {hint && <p className="mt-0.5 text-sm text-muted">{hint}</p>}
      </div>
      <Switch id={id} checked={checked} disabled={disabled} onChange={onChange} />
    </div>
  )
}

interface SwitchProps {
  checked: boolean
  disabled?: boolean
  onChange: (checked: boolean) => void
  id?: string
  label?: string
}

export function Switch({ checked, disabled, onChange, id, label }: SwitchProps) {
  return (
    <SwitchPrimitive.Root
      id={id}
      aria-label={label}
      checked={checked}
      disabled={disabled}
      onCheckedChange={onChange}
      className="relative h-7.5 w-12.5 shrink-0 rounded-full bg-line shadow-[inset_0_1px_3px_rgb(0_0_0/0.5)] transition-colors duration-200 after:absolute after:-inset-2.5 data-[state=checked]:bg-accent disabled:opacity-50"
    >
      <SwitchPrimitive.Thumb className="block size-6 translate-x-0.75 rounded-full bg-muted shadow-[0_2px_5px_rgb(0_0_0/0.4)] transition-transform duration-200 ease-out-soft data-[state=checked]:translate-x-5.75 data-[state=checked]:bg-bg" />
    </SwitchPrimitive.Root>
  )
}

interface SegmentedProps<T extends string> {
  label: string
  value: T
  options: readonly { value: T; label: string }[]
  onChange: (value: T) => void
}

export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: SegmentedProps<T>) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="flex w-full gap-1 rounded-2xl bg-surface p-1 shadow-[inset_0_1px_3px_rgb(0_0_0/0.5)] sm:w-fit"
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          onClick={() => onChange(option.value)}
          className={clsx(
            'min-h-10 flex-1 rounded-xl px-2.5 text-sm whitespace-nowrap narrow:tight narrow:px-1 narrow:text-xs sm:px-4.5',
            option.value === value ? 'tile rounded-xl font-medium text-text' : 'text-muted transition-colors hover:text-text',
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

interface FieldProps extends ComponentProps<'input'> {
  label: string
  hint?: string
}

export function Field({ label, hint, className, ...props }: FieldProps) {
  const id = useId()
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-2 block text-sm text-muted">
        {label}
      </label>
      <input
        id={id}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className="h-13 w-full rounded-2xl border border-line bg-bg px-4.5 text-text transition-colors focus:border-accent focus:outline-none"
        {...props}
      />
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-xs text-muted">
          {hint}
        </p>
      )}
    </div>
  )
}
