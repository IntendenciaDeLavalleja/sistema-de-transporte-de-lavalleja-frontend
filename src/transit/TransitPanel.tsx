import { BusFront, ChevronDown, ChevronRight, Crosshair, EyeOff, Focus, MapPin, Clock3, X } from 'lucide-react'
import { days, states, ink } from './api'
import type { Fix, LineInfo } from './api'
import { memo, useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import type { TransitRoute, TransitStop, TransitTelemetry } from './TransitScene'

interface TransitPanelProps {
  routes: LineInfo[]
  empty: boolean
  fix?: Fix
  route?: TransitRoute
  stopId?: string
  telemetry: TransitTelemetry | null
  showBus: boolean
  followBus: boolean
  error: boolean
  onRetry: () => void
  onRoute: (route: LineInfo) => void
  onStop: (stop: TransitStop) => void
  onFit: () => void
  onFollow: () => void
  onHideBus: () => void
}

const decimal = new Intl.NumberFormat('es-UY', { maximumFractionDigits: 1 })

function etaLabel(seconds: number) {
  if (seconds < 60) return `${Math.max(1, Math.ceil(seconds))} s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes} min ${String(Math.floor(seconds % 60)).padStart(2, '0')} s`
}

const montevideoTime = () => new Date().toLocaleString('sv-SE', { timeZone: 'America/Montevideo' })

const Departures = memo(function Departures({ line }: { line: LineInfo }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [day, setDay] = useState<number>()
  const [now, setNow] = useState(montevideoTime)
  const schedules = line.schedules ?? []
  const available = schedules.some((s) => s.days.length > 0 && s.times.length > 0)
  useEffect(() => {
    if (!available) return
    const id = setInterval(() => setNow(montevideoTime()), 15000)
    return () => clearInterval(id)
  }, [available])
  const today = (new Date(now.slice(0, 10) + 'T12:00:00Z').getUTCDay() + 6) % 7
  const picked = day ?? today
  const list = schedules
    .filter((s) => s.days.includes(picked))
    .flatMap((s) => s.times.map((time) => ({ time, demo: s.demo })))
    .sort((a, b) => a.time.localeCompare(b.time))
  const next = list.find((x) => picked === today && x.time >= now.slice(11, 16))
  const hint = !available ? 'No disponibles' : next ? 'Próxima ' + next.time + (next.demo ? ' · Ejemplo' : '') : ''
  return (
    <>
      <button
        type="button"
        className="schedule-button"
        disabled={!available}
        aria-haspopup="dialog"
        aria-labelledby="schedule-action"
        aria-describedby={hint ? 'schedule-hint' : undefined}
        onClick={() => dialog.current?.showModal()}
      >
        <Clock3 size={16} aria-hidden="true" />
        <span id="schedule-action">Ver horarios</span>
        {hint && <small id="schedule-hint">{hint}</small>}
        {available && <ChevronRight size={15} aria-hidden="true" />}
      </button>
      {available && (
        <dialog
          ref={dialog}
          className="departures"
          closedby="any"
          aria-labelledby="schedule-title schedule-line"
          onClose={() => setDay(undefined)}
        >
          <header>
            <div>
              <h2 id="schedule-title">Horarios de salida</h2>
              <p id="schedule-line">
                <span style={{ background: line.color, color: ink(line.color) }}>{line.id}</span>
                {line.name}
              </p>
            </div>
            <form method="dialog">
              <button type="submit" aria-label="Cerrar horarios"><X size={19} /></button>
            </form>
          </header>
          <div className="schedule-day">
            <label htmlFor="day-select">Día del servicio</label>
            <select id="day-select" value={picked} onChange={(e) => setDay(Number(e.target.value))}>
              {days.map((d, i) => (
                <option key={d} value={i}>
                  {d}
                  {i === today ? ' · Hoy' : ''}
                </option>
              ))}
            </select>
          </div>
          {list.length ? (
            <>
              <p className="schedule-info">
                Hora de Uruguay
                {next && <strong>Próxima salida · {next.time}</strong>}
              </p>
              {list.some((x) => x.demo) && <p className="schedule-demo">* Horarios de ejemplo</p>}
              <div className="departure-grid" key={picked}>
                {list.map((x) => (
                  <time key={x.time} dateTime={x.time} className={x === next ? 'coming' : ''}>
                    {x.time}
                    {x.demo ? '*' : ''}
                  </time>
                ))}
              </div>
            </>
          ) : (
            <p className="schedule-empty">Sin horarios publicados para este día.</p>
          )}
        </dialog>
      )}
    </>
  )
})

export function TransitPanel({
  routes,
  route,
  fix,
  empty,
  stopId,
  telemetry,
  showBus,
  followBus,
  error,
  onRetry,
  onRoute,
  onStop,
  onFit,
  onFollow,
  onHideBus,
}: TransitPanelProps) {
  const current = telemetry?.routeId === route?.id && showBus && fix?.status === 'ok' ? telemetry : null
  const accent = route?.color || '#35e5ce'
  const followLabel = followBus ? 'Soltar cámara' : 'Seguir recorrido del bus'
  return (
    <aside
      className="transit-panel glass"
      aria-label="Líneas de transporte"
      style={{ '--line-color': accent } as CSSProperties}
    >
      <div className="transit-heading">
        <h2>Líneas de bus</h2>
        <BusFront size={19} aria-hidden="true" />
      </div>
      {routes.length > 0 && (
        <div className="line-picker" role="group" aria-label="Elegir línea">
          {routes.map((option) => (
            <button
              key={option.id}
              className="line-option"
              style={{ '--option-color': option.color, '--option-ink': ink(option.color) } as CSSProperties}
              type="button"
              aria-label={option.id + ' ' + option.name}
              aria-pressed={option.id === route?.id}
              onClick={() => onRoute(option)}
            >
              {option.id}
            </button>
          ))}
        </div>
      )}
      {error && (
        <p className="transit-message">
          No se pudieron cargar las líneas. <button onClick={onRetry}>Reintentar</button>
        </p>
      )}
      {!error && !route && (
        <p className="transit-message">{empty ? 'No hay líneas publicadas.' : 'Cargando líneas…'}</p>
      )}
      {route && (
        <>
          <div className="route-caption">
            <div>
              <h3>{route.name}</h3>
              <p>
                {route.name !== route.description ? route.description + ' · ' : ''}
                {decimal.format(route.length / 1000)} km · {route.loop ? 'Circuito' : 'Trayecto'}{' '}
              </p>
            </div>
            <button type="button" className="route-fit" onClick={onFit}>
              <Focus size={15} /> Ver recorrido
            </button>
          </div>
          <Departures key={route.id} line={route} />
          <details className="stops-details" open>
            <summary>
              <span>
                <MapPin size={14} /> Paradas <small>{route.stops.length}</small>
              </span>
              <ChevronDown size={14} />
            </summary>
            {!route.stops.length && <p className="transit-message">Sin paradas vinculadas a este recorrido.</p>}
            <ol className="stops-list" aria-label={`Paradas de ${route.id}`}>
              {route.stops.map((stop) => (
                <li key={stop.id}>
                  <button
                    type="button"
                    onClick={() => onStop(stop)}
                    aria-current={stop.id === stopId ? 'location' : undefined}
                    className={stop.id === current?.nextStopId ? 'next-stop' : ''}
                  >
                    <span className="stop-number">{String(stop.order).padStart(2, '0')}</span>
                    <span>{stop.name}</span>
                    {stop.id === current?.nextStopId && (
                      <span className="stop-next-label">{current.dwelling ? 'En parada' : 'Próxima'}</span>
                    )}
                  </button>
                </li>
              ))}
            </ol>
          </details>
          <div className="tracking">
            {showBus && !current && (
              <p className="signal-notice" aria-live="polite">
                {states[fix?.status || 'loading']}
              </p>
            )}
            {route.mode === 'off' && <p className="signal-notice">Seguimiento desactivado</p>}
            {current && (
              <section
                className="bus-status"
                aria-label={route.mode === 'simulation' ? 'Posición simulada del bus' : 'Posición GPS del bus'}
                data-progress={current.progress}
                data-speed={current.speedKmh}
              >
                <div className="bus-status-line">
                  <div>
                    <span className="simulation-light" />
                    {current.dwelling ? 'En parada' : 'En recorrido'}
                  </div>
                  <span className="bus-speed">{decimal.format(current.speedKmh)} km/h</span>
                </div>
                <div className="bus-progress" aria-hidden="true">
                  <span style={{ width: `${Math.min(100, Math.max(0, current.progress * 100))}%` }} />
                </div>
                <div className="bus-next">
                  <span>
                    {!current.nextStopName
                      ? 'Sin próxima parada'
                      : current.dwelling
                        ? current.nextStopName
                        : `Próxima · ${current.nextStopName}`}
                  </span>
                  {current.nextStopName && (
                    <strong>
                      {current.dwelling ? 'Detenido' : current.etaSeconds < 0 ? '—' : etaLabel(current.etaSeconds)}
                    </strong>
                  )}
                </div>
                {route.mode !== 'simulation' && fix?.observedAt && (
                  <div className="bus-next">
                    GPS ·{' '}
                    {new Date(fix.observedAt * 1000).toLocaleTimeString('es-UY', { timeZone: 'America/Montevideo' })}
                  </div>
                )}
              </section>
            )}
            <div className="tracking-actions">
              <button
                className="tracking-button"
                disabled={route.mode === 'off'}
                style={!followBus ? { color: ink(route.color) } : undefined}
                type="button"
                aria-pressed={followBus}
                onClick={onFollow}
              >
                <Crosshair size={17} />
                {followLabel}
              </button>
              {showBus && (
                <button
                  className="hide-bus"
                  type="button"
                  title="Ocultar bus"
                  aria-label="Ocultar bus"
                  onClick={onHideBus}
                >
                  <EyeOff size={17} />
                </button>
              )}
            </div>
          </div>
        </>
      )}
    </aside>
  )
}
