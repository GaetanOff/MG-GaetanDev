import {
  QueryCache,
  QueryClient,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import {
  type AlarmSwitches,
  ApiError,
  type AppConfig,
  type ClimateSchedule,
  type Command,
  type CreatedShortcutKey,
  type CommandParams,
  type CommandType,
  type Dashboard,
  type DeviceSession,
  type JournalEntry,
  type JournalKind,
  type Notification,
  type Preferences,
  type SaicAccount,
  type ScheduleInput,
  type ShortcutAction,
  type ShortcutKey,
  type Stats,
  type StatsRange,
  type TotpStatus,
  type Trip,
  type User,
  del,
  dropUnknown,
  get,
  isCommandActive,
  patch,
  post,
  put,
  withField,
} from '@/lib/api'
import { usePasswordGate } from '@/lib/password-gate'

const IDLE_REFRESH_MS = 60_000
const BUSY_REFRESH_MS = 1_200
const COMMAND_REFRESH_MS = 900

export const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({
    // Session expirée, quelle que soit la page : retour à l'écran de connexion.
    onError: (error) => {
      if (error instanceof ApiError && error.status === 401) {
        queryClient.setQueryData(keys.user, null)
      }
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      // Une erreur 4xx ne se corrige pas en insistant.
      retry: (count, error) =>
        count < 2 &&
        !(
          error instanceof ApiError &&
          ((error.status >= 400 && error.status < 500) || error.code === 'no_vehicle')
        ),
    },
  },
})

export const keys = {
  user: ['user'] as const,
  dashboard: ['dashboard'] as const,
  history: ['history'] as const,
  notifications: ['notifications'] as const,
  preferences: ['preferences'] as const,
  saic: ['saic'] as const,
  alarms: ['alarms'] as const,
  sessions: ['sessions'] as const,
  totp: ['totp'] as const,
  schedules: ['schedules'] as const,
  shortcutKeys: ['shortcut-keys'] as const,
}

export function useUser() {
  return useQuery({
    queryKey: keys.user,
    queryFn: async () => {
      try {
        return withField(await get<User>('/auth/me'), 'email')
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
    staleTime: Infinity,
  })
}

export function useDashboard() {
  return useQuery({
    queryKey: keys.dashboard,
    queryFn: async () => dropUnknown(withField(await get<Dashboard>('/vehicle'), 'connection')),
    refetchInterval: ({ state }) => {
      const data = state.data
      const busy = data?.connection.status === 'syncing' || isCommandActive(data?.active_command)
      return busy ? BUSY_REFRESH_MS : IDLE_REFRESH_MS
    },
    refetchOnWindowFocus: 'always',
  })
}

export function useRefreshVehicle() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => post<void>('/vehicle/refresh'),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.dashboard }),
  })
}

export interface CommandRequest {
  type: CommandType
  params?: CommandParams
}

/** Identifie un geste. Disponible aussi hors HTTPS, contrairement à crypto.randomUUID. */
export const newKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')

export function useSendCommand() {
  const client = useQueryClient()
  const { mutateAsync, isPending } = useMutation({
    // La clé accompagne le geste : si le réseau coupe, le renvoi ne lance pas de seconde commande.
    mutationFn: async ({ type, params = {}, key }: CommandRequest & { key: string }) =>
      withField(
        await post<Command>('/commands', {
          type,
          params,
          confirmed: true,
          idempotency_key: key,
        }),
        'id',
      ),
    retry: (count, error) => count < 2 && error instanceof ApiError && error.isOffline,
    retryDelay: 1_000,
    onSuccess: (command) => {
      client.setQueryData(['command', command.id], command)
      client.setQueryData<Dashboard>(
        keys.dashboard,
        (current) => current && { ...current, active_command: command },
      )
    },
  })
  return { isPending, send: mutateAsync }
}

/**
 * Cherche une commande dont la réponse s'est perdue. Elle n'est jamais renvoyée : un ordre qui
 * part des minutes plus tard surprendrait. null : le serveur ne l'a jamais reçue.
 */
export function useLostCommand(key: string | null) {
  return useQuery({
    queryKey: ['lost-command', key],
    queryFn: async () => {
      try {
        return await get<Command>(`/commands/by-key/${key}`)
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null
        throw error
      }
    },
    enabled: key !== null,
    staleTime: Infinity,
    networkMode: 'always',
    retry: (_count, error) => !(error instanceof ApiError && error.status === 401),
    retryDelay: 3_000,
  })
}

export function useCommand(id: string | null) {
  return useQuery({
    queryKey: ['command', id],
    queryFn: () => get<Command>(`/commands/${id}`),
    enabled: id !== null,
    staleTime: 0,
    refetchInterval: ({ state }) =>
      !state.data || isCommandActive(state.data) ? COMMAND_REFRESH_MS : false,
  })
}

export const useStats = (range: StatsRange) =>
  useQuery({
    queryKey: ['stats', range],
    queryFn: async () => withField(await get<Stats>(`/stats?range=${range}`), 'trip_count'),
    placeholderData: (previous) => previous,
  })

export const useRecentTrips = (limit: number) =>
  useQuery({
    queryKey: ['trips', limit],
    queryFn: () => get<Trip[]>(`/trips?limit=${limit}`),
  })

const JOURNAL_PAGE = 30

export const useJournal = (kind: JournalKind | null) =>
  useInfiniteQuery({
    queryKey: [...keys.history, kind],
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: String(JOURNAL_PAGE) })
      if (kind) params.set('kind', kind)
      if (pageParam) params.set('before', pageParam)
      return get<JournalEntry[]>(`/history?${params}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.length < JOURNAL_PAGE ? undefined : page.at(-1)?.cursor),
  })

export const useNotifications = () =>
  useQuery({
    queryKey: keys.notifications,
    queryFn: async () =>
      withField(await get<{ unread: number; items: Notification[] }>('/notifications'), 'items'),
    refetchInterval: IDLE_REFRESH_MS,
  })

export function useMarkNotificationsRead() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => post<void>('/notifications/read'),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.notifications }),
  })
}

type NotificationList = { unread: number; items: Notification[] }

/** Retire une notification, ou toutes sans identifiant. Elle reste dans l'historique. */
export function useDismissNotification() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id?: number) => del<void>(id === undefined ? '/notifications' : `/notifications/${id}`),
    // Retirée tout de suite de la liste : attendre le serveur ferait sauter l'affichage.
    onMutate: async (id) => {
      await client.cancelQueries({ queryKey: keys.notifications })
      const previous = client.getQueryData<NotificationList>(keys.notifications)
      if (previous) {
        const gone = previous.items.filter((item) => id === undefined || item.id === id)
        client.setQueryData<NotificationList>(keys.notifications, {
          unread: previous.unread - gone.filter((item) => !item.read_at).length,
          items: previous.items.filter((item) => !gone.includes(item)),
        })
      }
      return { previous }
    },
    onError: (_error, _id, context) => {
      if (context?.previous) client.setQueryData(keys.notifications, context.previous)
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.notifications }),
  })
}

export const useAppConfig = () =>
  useQuery({
    queryKey: ['app-config'],
    queryFn: () => get<AppConfig>('/settings/app'),
    staleTime: Infinity,
  })

export const usePreferences = () =>
  useQuery({ queryKey: keys.preferences, queryFn: () => get<Preferences>('/settings/preferences') })

export function useUpdatePreferences() {
  const client = useQueryClient()
  const guard = usePasswordGate()
  return useMutation({
    mutationFn: (change: Partial<Preferences>) =>
      guard(() => patch<Preferences>('/settings/preferences', change)),
    onMutate: async (change) => {
      await client.cancelQueries({ queryKey: keys.preferences })
      const previous = client.getQueryData<Preferences>(keys.preferences)
      client.setQueryData<Preferences>(keys.preferences, (p) => p && { ...p, ...change })
      return { previous }
    },
    onError: (_error, _change, context) =>
      client.setQueryData(keys.preferences, context?.previous),
    onSuccess: (saved) => client.setQueryData(keys.preferences, saved),
  })
}

export const useSaicAccount = (enabled: boolean) =>
  useQuery({
    queryKey: keys.saic,
    queryFn: () => get<SaicAccount>('/settings/saic'),
    enabled,
  })

export function useConnectSaic() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { username: string; password: string; phone_country_code?: string }) =>
      put<SaicAccount>('/settings/saic', body),
    onSuccess: (account) => {
      client.setQueryData(keys.saic, account)
      client.invalidateQueries({ queryKey: keys.dashboard })
    },
  })
}

export function useForgetSaic() {
  const client = useQueryClient()
  const guard = usePasswordGate()
  return useMutation({
    mutationFn: () => guard(() => del<void>('/settings/saic')),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: keys.saic })
      client.invalidateQueries({ queryKey: keys.dashboard })
    },
  })
}

export const useAlarmSwitches = () =>
  useQuery({
    queryKey: keys.alarms,
    queryFn: () => get<AlarmSwitches>('/settings/alarms'),
    staleTime: 5 * 60_000,
    retry: false,
  })

export function useEnableAlarms() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => post<AlarmSwitches>('/settings/alarms'),
    onSuccess: (switches) => client.setQueryData(keys.alarms, switches),
  })
}

export const useTotpStatus = () =>
  useQuery({ queryKey: keys.totp, queryFn: () => get<TotpStatus>('/auth/totp') })

export const useDeviceSessions = () =>
  useQuery({ queryKey: keys.sessions, queryFn: () => get<DeviceSession[]>('/auth/sessions') })

export function useDisconnectDevice() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => del<void>(`/auth/sessions/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.sessions }),
  })
}

export const useSchedules = () =>
  useQuery({ queryKey: keys.schedules, queryFn: () => get<ClimateSchedule[]>('/schedules') })

export interface ScheduleChange extends ScheduleInput {
  id?: number
  /** Le moteur peut démarrer : activer une programmation se confirme. */
  confirmed?: boolean
}

export function useSaveSchedule() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, below_c, confirmed = false, ...rest }: ScheduleChange) =>
      id === undefined
        ? post<ClimateSchedule>('/schedules', { ...rest, below_c, confirmed })
        : patch<ClimateSchedule>(`/schedules/${id}`, {
            ...rest,
            ...(below_c === null ? { clear_below: true } : { below_c }),
            confirmed,
          }),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.schedules }),
  })
}

export function useToggleSchedule() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) =>
      patch<ClimateSchedule>(`/schedules/${id}`, { enabled, confirmed: enabled }),
    onMutate: async ({ id, enabled }) => {
      await client.cancelQueries({ queryKey: keys.schedules })
      const previous = client.getQueryData<ClimateSchedule[]>(keys.schedules)
      client.setQueryData<ClimateSchedule[]>(keys.schedules, (list) =>
        list?.map((s) => (s.id === id ? { ...s, enabled } : s)),
      )
      return { previous }
    },
    onError: (_error, _change, context) => client.setQueryData(keys.schedules, context?.previous),
    onSettled: () => client.invalidateQueries({ queryKey: keys.schedules }),
  })
}

export function useDeleteSchedule() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => del<void>(`/schedules/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.schedules }),
  })
}

export const useShortcutKeys = () =>
  useQuery({
    queryKey: keys.shortcutKeys,
    queryFn: () => get<ShortcutKey[]>('/settings/shortcuts'),
  })

export function useCreateShortcutKey() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { name: string; actions: ShortcutAction[]; password: string }) =>
      post<CreatedShortcutKey>('/settings/shortcuts', body),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.shortcutKeys }),
  })
}

export function useRevokeShortcutKey() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => del<void>(`/settings/shortcuts/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.shortcutKeys }),
  })
}

export const useDemoScenario = (enabled: boolean) =>
  useQuery({
    queryKey: ['demo-scenario'],
    queryFn: () => get<{ scenario: string }>('/demo/scenario'),
    enabled,
  })

export function useSetDemoScenario() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (scenario: string) => put<{ scenario: string }>('/demo/scenario', { scenario }),
    onSuccess: (data) => {
      client.setQueryData(['demo-scenario'], data)
      client.invalidateQueries({ queryKey: keys.dashboard })
      client.invalidateQueries({ queryKey: keys.notifications })
      client.invalidateQueries({ queryKey: keys.history })
    },
  })
}
