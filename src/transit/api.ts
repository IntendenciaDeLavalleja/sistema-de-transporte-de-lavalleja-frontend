import { useEffect, useState } from 'react'
import type { TransitRoute } from './TransitScene'

export type Mode = 'simulation' | 'off' | 'webhook' | 'traccar'
export interface Schedule {
  id: number
  line_id: number
  days: number[]
  times: string[]
  demo: boolean
}
export interface LineInfo {
  id: string
  key: number
  name: string
  description: string
  color: string
  mode: Mode
  schedules: Schedule[]
}
export interface Leg {
  start: number
  end: number
  at: number
  ramp: number
  dwell: number
  cruise: number
  seconds: number
}
type FixBase = { key: number; revision: number; received: number }
export type ActiveFix = FixBase & {
  status: 'ok'
  observedAt: number
  speedKmh: number
  distance: number
  longitude: number
  latitude: number
  offset: number
} & ({ mode: 'simulation'; elapsed: number } | { mode: 'webhook' | 'traccar' })
export type Fix =
  | ActiveFix
  | (FixBase & {
      status: 'unavailable' | 'unconfigured' | 'missing' | 'off_route' | 'stale' | 'off'
      mode: Mode
      observedAt?: number
    })
export const states: Record<string, string> = {
  off: 'Seguimiento desactivado',
  missing: 'Esperando la primera posición GPS',
  stale: 'Señal GPS vencida',
  off_route: 'Vehículo fuera del recorrido',
  unavailable: 'Sin conexión con el proveedor',
  unconfigured: 'Proveedor sin configurar',
  loading: 'Localizando el bus…',
  ok: 'En línea',
}
export const days = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
export const systemName = 'Sistema de Transporte Urbano de Lavalleja'

declare const __API_ORIGIN__: string
export const adminURL = __API_ORIGIN__ + '/admin'

export async function read<T>(url: string, options: RequestInit = {}): Promise<T> {
  const target = '/api/' + url
  const res = await fetch(__API_ORIGIN__ + target, {
    cache: 'no-store',
    credentials: 'omit',
    ...options,
  }).catch(() => {
    throw new Error('No se pudo contactar con el servidor.')
  })
  const data = await res.json().catch(() => null)
  if (!res.ok || !data) throw new Error(data?.error || 'No se pudo contactar con el servidor.')
  return data
}

export function useFix(key: number | undefined, revision: number, mode?: Mode) {
  const [value, setValue] = useState<Fix>()
  const [lost, setLost] = useState(false)
  useEffect(() => {
    setValue(undefined)
    setLost(false)
    if (!key || mode === 'off') return
    const controller = new AbortController()
    let timer: number
    async function update() {
      try {
        const next = await read<Fix>(`lines/${key}/position?v=${revision}`, { signal: controller.signal })
        if (!controller.signal.aborted) {
          setLost(false)
          setValue({ ...next, key: key!, received: performance.now() })
        }
      } catch {
        if (!controller.signal.aborted) {
          setValue(undefined)
          setLost(true)
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(update, mode === 'simulation' ? 4000 : 5000)
    }
    void update()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [key, revision, mode])
  if (value && value.key === key && value.revision === revision) return value
  if (lost && key && mode)
    return { key, revision, status: 'unavailable', received: performance.now(), mode } satisfies Fix
  return undefined
}

export function useTransit(enabled: boolean, selected: string | undefined, attempt: number) {
  const [catalog, setCatalog] = useState<{ lines: LineInfo[]; revision: number }>()
  const [detail, setDetail] = useState<TransitRoute>()
  const [failed, setFailed] = useState(false)
  const [routeFailed, setRouteFailed] = useState(false)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    let timer: number
    async function refresh() {
      try {
        const data = await read<{ lines: LineInfo[]; revision: number }>('lines', { signal: controller.signal })
        if (controller.signal.aborted) return
        setCatalog((old) => (old?.revision === data.revision ? old : data))
        setFailed(false)
        setTick((t) => t + 1)
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, 10000)
    }
    void refresh()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [enabled, attempt])
  const lines = catalog?.lines || []
  const key = (lines.find((l) => l.id === selected) || lines[0])?.key
  const revision = catalog?.revision
  const route = detail && detail.revision === revision && detail.key === key ? detail : undefined
  useEffect(() => {
    if (!enabled || !key || !revision || route) return
    const controller = new AbortController()
    setRouteFailed(false)
    read<TransitRoute>(`lines/${key}/route?v=${revision}`, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setDetail(data)
      })
      .catch(() => {
        if (!controller.signal.aborted) setRouteFailed(true)
      })
    return () => controller.abort()
  }, [enabled, key, revision, attempt, route, tick])
  return { lines, route, error: failed || routeFailed, empty: !!catalog && !lines.length }
}

export function ink(hex: string) {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.2 ? '#081c22' : '#fff'
}
