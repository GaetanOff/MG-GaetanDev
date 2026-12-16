import { type FormEvent, type ReactNode, createContext, use, useCallback, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Field } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/sheet'
import { ApiError, post } from '@/lib/api'

type Guard = <T>(action: () => Promise<T>) => Promise<T>

const Context = createContext<Guard>((action) => action())

/** Rejoue une action refusée faute de mot de passe récent, après l'avoir demandé. */
export const usePasswordGate = () => use(Context)

export function PasswordGate({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const settle = useRef<((confirmed: boolean) => void) | null>(null)

  const close = (confirmed: boolean) => {
    setOpen(false)
    settle.current?.(confirmed)
    settle.current = null
  }

  const guard = useCallback<Guard>(async (action) => {
    try {
      return await action()
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.code === 'password_required')) throw cause
      setError(null)
      setOpen(true)
      const confirmed = await new Promise<boolean>((resolve) => (settle.current = resolve))
      if (!confirmed) throw new ApiError(403, 'password_required', 'Annulé.')
      return action()
    }
  }, [])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const password = new FormData(event.currentTarget).get('password')
    setPending(true)
    try {
      await post('/auth/confirm', { password })
      close(true)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'La demande a échoué.')
    } finally {
      setPending(false)
    }
  }

  return (
    <Context value={guard}>
      {children}
      <Sheet
        open={open}
        onOpenChange={(next) => !next && close(false)}
        title="Confirmez que c'est vous"
        description="Vous avez choisi de protéger cette action par votre mot de passe."
      >
        <form onSubmit={submit} className="mt-5 grid gap-4">
          <Field
            label="Mot de passe"
            name="password"
            type="password"
            autoComplete="current-password"
            required
          />
          {error && (
            <p role="alert" className="text-sm text-danger">
              {error}
            </p>
          )}
          <Button type="submit" variant="primary" pending={pending}>
            Confirmer
          </Button>
        </form>
      </Sheet>
    </Context>
  )
}
