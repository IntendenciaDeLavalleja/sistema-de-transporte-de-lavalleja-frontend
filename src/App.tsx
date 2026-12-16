import { Component, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ArrowDownToLine, ArrowUpRight, Box, ChevronDown, CircleHelp, Focus, Home, Layers3, LoaderCircle, Maximize, Minus, Moon, Mountain, Plus, RefreshCw, RotateCcw, RotateCw, Route, Scan, Settings2, Sun, View, X } from 'lucide-react'
import CityScene from './scene/CityScene'
import { TransitPanel } from './transit/TransitPanel'
import { adminURL, systemName, useFix, useTransit } from './transit/api'
import type { LineInfo } from './transit/api'
import type { TransitStop, TransitTelemetry } from './transit/TransitScene'
import { CITY } from './types'
import type { Building, Command, Layer, Layers, Manifest, ViewState } from './types'

const defaults: Layers = { buildings: true, roads: true, streetNames: true, terrain: true, green: true, borders: true, shadows: true, ortho: false, ao: true }
const labels: Record<Layer, string> = { buildings: 'Edificios', roads: 'Calles y aceras', streetNames: 'Nombres de calles', terrain: 'Relieve del terreno', green: 'Espacios verdes', borders: 'Bordes arquitectónicos', shadows: 'Sombras suaves', ortho: 'Ortofoto · sector central', ao: 'Oclusión ambiental' }
const fmt = new Intl.NumberFormat('es-UY')
const heightNames: Record<string, string> = { mds_minus_mdt: 'MDS 2025 − MDT 2017–2018', source_height: 'Altura de la fuente vectorial', building_levels: 'Número de plantas × 3,3 m', default_estimate: 'Valor aproximado por defecto' }

export default function App() {
 const streetLabels = useRef<HTMLDivElement>(null)
 const commandId = useRef(0)
 const [theme, setTheme] = useState<'day' | 'night'>(() => {
  try { return localStorage.getItem('minas-theme') === 'day' ? 'day' : 'night' }
  catch { return 'night' }
 })
 const fitOnLoad = useRef(true)
 const [routeId, setRouteId] = useState<string>()
 const [routeAttempt, setRouteAttempt] = useState(0)
 const [stopId, setStopId] = useState<string>()
 const [showBus, setShowBus] = useState(false)
 const [followBus, setFollowBus] = useState(false)
 const [telemetry, setTelemetry] = useState<TransitTelemetry | null>(null)
 const [manifest, setManifest] = useState<Manifest | null>(null)
 const [error, setError] = useState('')
 const [progress, setProgress] = useState('Preparando escena')
 const [panel, setPanel] = useState<'layers' | 'about' | 'help' | null>(null)
 const [layers, setLayers] = useState<Layers>(() => { try { return { ...defaults, ...JSON.parse(localStorage.getItem('minas-layers') || '{}'), ortho: false } } catch { return defaults } })
 const [view, setView] = useState<ViewState>({ x: 0, z: 0, zoom: Math.min(window.innerWidth / 1400, window.innerHeight / 900), azimuth: .55, width: window.innerWidth, height: window.innerHeight, fps: 0, drawCalls: 0, triangles: 0, geometries: 0 })
 const [command, setCommand] = useState<Command | null>(null)
 const [statuses, setStatuses] = useState<Record<string, string>>({})
 const [selected, setSelected] = useState<Building | null>(null)
 const [retry, setRetry] = useState(0)
 const [mode, setMode] = useState('iso')
 const [fullScreen, setFullScreen] = useState(false)
 const [webglError, setWebglError] = useState(false)
 const {lines, route, error:routesError, empty} = useTransit(manifest?.area==='minas', routeId, routeAttempt)
 const fix = useFix(showBus ? route?.key : undefined, route?.revision || 0, route?.mode)
 const visible = showBus && fix?.status === 'ok'
 useEffect(() => { try { localStorage.setItem('minas-theme', theme) } catch { /* Optional preference. */ } }, [theme])
 useEffect(() => {
  let cancelled = false
  const update = async () => {
   try {
    const response = await fetch(CITY + 'manifest.json', { cache: 'no-store' })
    if (!response.ok) throw new Error('Mapa no disponible')
    const data: Manifest = await response.json()
    if (!cancelled) { setManifest(prior => prior?.generated_at === data.generated_at && prior.coverage_complete === data.coverage_complete && prior.street_names?.generated_at === data.street_names?.generated_at ? prior : data); setError('') }
   } catch { if (!cancelled) setError('No se pudo cargar el mapa de Minas. Revisá tu conexión e intentá de nuevo.') }
   try {
    const response = await fetch('/reports/progress.json', { cache: 'no-store' })
    if (response.ok) { const data = await response.json(); if (!cancelled) setProgress(data.status === 'complete' ? 'Cargando el mapa de Minas…' : data.message) }
   } catch { /* Viewer also works with an exported model directory alone. */ }
  }
  void update(); const timer = window.setInterval(update, 15000)
  return () => { cancelled = true; window.clearInterval(timer) }
 }, [retry])
 useEffect(() => { try { localStorage.setItem('minas-layers', JSON.stringify(layers)) } catch { /* Storage may be unavailable. */ } }, [layers])
 useEffect(() => { setSelected(null) }, [manifest?.generated_at])
 useEffect(() => { const update = () => setFullScreen(Boolean(document.fullscreenElement)); document.addEventListener('fullscreenchange', update); return () => document.removeEventListener('fullscreenchange', update) }, [])
 const onStatus = useCallback((id: string, status: string) => setStatuses(prior => { if (prior[id] === status) return prior; const next = { ...prior }; if (status === 'unloaded') delete next[id]; else next[id] = status; return next }), [])
 const onView = useCallback((next: ViewState) => setView(next), [])
 const onSelect = useCallback((next: Building | null) => setSelected(next), [])
 const stopFollowing = useCallback(() => setFollowBus(false), [])
 useEffect(() => {
  // Pick a default from the catalog without undoing a click while the initial route loads.
  if (lines.length) setRouteId(current => lines.some(line => line.id === current) ? current : lines[0].id)
 }, [lines])
 useEffect(() => {
  if (route && fitOnLoad.current) {
   fitOnLoad.current=false
   if(!showBus) setCommand({id:++commandId.current,type:'route'})
  }
  if (route?.mode==='off' || empty) { setShowBus(false); setFollowBus(false); setTelemetry(null) }
 }, [route, showBus, empty])
 const act = (type: Command['type']) => {
  setCommand({ id: ++commandId.current, type })
  if (['top', 'iso', 'overview', 'reset'].includes(type)) setMode(type === 'reset' ? 'iso' : type)
  if (['route', 'stop', 'top', 'iso', 'overview', 'reset', 'center'].includes(type)) setFollowBus(false)
 }
 function hideBus() {
  setShowBus(false)
  setFollowBus(false)
  setTelemetry(null)
 }
 function selectRoute(next: LineInfo) {
  setSelected(null)
  if (next.id === route?.id) return act('route')
  fitOnLoad.current=true
  setRouteId(next.id)
  setStopId(undefined)
  hideBus()
 }
 function selectStop(stop: TransitStop) {
  setStopId(stop.id)
  setSelected(null)
  act('stop')
 }
 function startFollowing() {
  setStopId(undefined)
  setSelected(null)
  setShowBus(true)
  setFollowBus(true)
 }
 const streetView = view.projection === 'street'
 function toggleStreetView() {
  if (!streetView && manifest?.area === 'minas' && route?.mode!=='off') startFollowing()
  act('street')
 }
 const loaded = Object.values(statuses).filter(status => status === 'ready').length
 const loading = Object.values(statuses).filter(status => status === 'loading').length
 const failed = Object.values(statuses).filter(status => status === 'error').length
 const mapLoading = loading > 0 || (!loaded && !failed)
 const scaleMetres = [20, 50, 100, 200, 500, 1000, 2000].find(metres => metres * view.zoom >= 70) || 2000
 const northAngle = Math.atan2(Math.sin(view.azimuth), Math.cos(view.polar ?? .78) * Math.cos(view.azimuth)) * 180 / Math.PI
 async function fullscreen() { try { if (document.fullscreenElement) await document.exitFullscreen(); else await document.documentElement.requestFullscreen() } catch { setProgress('Pantalla completa no disponible en este navegador') } }
 const togglePanel = (next: typeof panel) => setPanel(prior => prior === next ? null : next)
 return <main className="viewer mobility" data-theme={theme} data-camera={streetView ? 'street' : 'map'} data-zoom={view.zoom.toFixed(4)} data-target-x={view.x.toFixed(2)} data-target-z={view.z.toFixed(2)} data-fps={view.fps} data-draw-calls={view.drawCalls} data-geometries={view.geometries}>
  {manifest && !webglError && <SceneBoundary key={retry} onError={() => setWebglError(true)}>
   <CityScene key={manifest.area} manifest={manifest} layers={layers} command={command} view={view} onView={onView} onStatus={onStatus}
    onSelect={onSelect} selected={selected} streetLabels={streetLabels} night={theme === 'night'}
    transit={route && manifest.area === 'minas' ? { route, fix, showBus:visible, followBus:visible && followBus, activeStopId: stopId, onSelectStop: selectStop, onTelemetry: setTelemetry, onInterruptFollow: stopFollowing } : undefined} />
  </SceneBoundary>}
  <div ref={streetLabels} className="street-label-layer" role="group" aria-label="Nombres de calles" hidden={!layers.streetNames} />
  <header className="mobility-header">
   <div className="brand"><div className="brand-mark"><Route size={22} strokeWidth={1.75} /></div><div><h1>{systemName}</h1><p>Minas · Lavalleja, Uruguay</p></div></div>
   <nav className="theme-switch" aria-label="Iluminación del mapa">
    <button type="button" aria-label="Día" aria-pressed={theme === 'day'} onClick={() => setTheme('day')}><Sun size={16} /><span>Día</span></button>
    <button type="button" aria-label="Noche" aria-pressed={theme === 'night'} onClick={() => setTheme('night')}><Moon size={15} /><span>Noche</span></button>
   </nav>
   <div className="header-meta"><a className="admin-link" href={adminURL} title="Administración" aria-label="Administración"><Settings2 size={16}/><span>Administración</span></a><span className="simulation-badge"><span className="simulation-light" />{!route?'Red urbana':route.mode==='off'?'Sin GPS':route.mode==='simulation'?'Simulación':visible?'GPS activo':'GPS'}</span></div>
  </header>
  <nav className="top-actions" aria-label="Opciones del mapa">
   <button className="glass text-button street-view-button" type="button" aria-label="Vista a nivel de calle"
    aria-pressed={streetView} title={streetView ? 'Volver al mapa' : 'Vista a nivel de calle'} disabled={!manifest || webglError}
    onClick={toggleStreetView}>
    <View size={17} /><span>{streetView ? 'Volver al mapa' : 'A nivel de calle'}</span>
   </button>
   <button className={`glass text-button ${panel === 'layers' ? 'active' : ''}`} aria-label="Capas" onClick={() => togglePanel('layers')} aria-expanded={panel === 'layers'}><Layers3 size={17} /><span>Capas</span><ChevronDown size={13} /></button>
   <button className="glass icon-button" title="Información y fuentes" aria-label="Información y fuentes" onClick={() => togglePanel('about')}><CircleHelp size={18} /></button>
   <button className="glass icon-button fullscreen-tool" title="Pantalla completa" aria-label="Pantalla completa" aria-pressed={fullScreen} onClick={() => void fullscreen()}><Maximize size={17} /></button>
  </nav>
  {manifest?.area === 'minas' && <TransitPanel routes={lines} route={route} fix={fix} empty={empty} stopId={stopId} telemetry={telemetry}
   showBus={showBus} followBus={followBus} error={routesError} onRetry={() => setRouteAttempt(attempt => attempt + 1)}
   onRoute={selectRoute} onStop={selectStop} onFit={() => act('route')} onFollow={followBus ? stopFollowing : startFollowing} onHideBus={hideBus} />}
  {panel && <aside className="panel glass" aria-label={panel === 'layers' ? 'Capas del modelo' : panel === 'about' ? 'Información del modelo' : 'Ayuda de navegación'}>
   <div className="panel-heading"><span>{panel === 'layers' ? 'Explorá la maqueta' : panel === 'about' ? 'Una ciudad, datos reales' : 'Movete por Minas'}</span><button className="icon-button" aria-label="Cerrar panel" onClick={() => setPanel(null)}><X size={16} /></button></div>
   {panel === 'layers' && <><p className="panel-intro">Elegí qué querés observar.</p>{(Object.keys(labels) as Layer[]).map(layer => <label className="layer-row" key={layer}><span>{labels[layer]}</span><input type="checkbox" checked={layers[layer]} disabled={layer === 'ortho' && !manifest?.orthophotos.length} onChange={event => setLayers(prior => ({ ...prior, [layer]: event.target.checked }))} /><span className="switch" /></label>)}<div className="panel-note"><Settings2 size={14} /><span>Desactivá oclusión y sombras para una navegación más liviana.</span></div></>}
   {panel === 'about' && <><p className="panel-intro">Minas reconstruida con contornos geográficos, edificios extruidos y elevación real. Las alturas son aproximadas.</p><div className="facts"><div><span>Extensión de la grilla</span><strong>{manifest?.coverage_km2.toLocaleString('es-UY')} km²</strong></div><div><span>Alturas MDS − MDT</span><strong>{fmt.format(manifest?.height_sources.mds_minus_mdt || 0)}</strong></div><div><span>Sectores de 500 m</span><strong>{manifest?.tiles.length}</strong></div></div><div className="source-links">{manifest?.attributions.map(source => <a key={source.url} href={source.url} target="_blank" rel="noreferrer">{source.label}<ArrowUpRight size={13} /></a>)}</div><p className="panel-note">El terreno periférico sin MDT usa una envolvente inferior del MDS. Las fuentes corresponden a fechas distintas.</p><a className="report-link" href="/reports/summary.json" target="_blank" rel="noreferrer"><ArrowDownToLine size={14} />Informe de cobertura real</a><div className="performance">Medición actual: {view.fps} FPS · {view.drawCalls} llamadas · {fmt.format(view.triangles)} triángulos</div></>}
   {panel === 'help' && <><div className="help-row"><span>Arrastrar</span><strong>Desplazar</strong></div><div className="help-row"><span>Rueda / pellizcar</span><strong>Zoom</strong></div><div className="help-row"><span>Botón derecho / Ctrl + arrastrar</span><strong>Rotar e inclinar</strong></div><div className="help-row"><span>Doble clic</span><strong>Centrar un punto</strong></div><div className="help-row"><span>Clic en un edificio</span><strong>Ver sus datos</strong></div><div className="help-row"><span>W A S D · Q E · R</span><strong>Mover · girar · restablecer</strong></div><p className="panel-note">En una pantalla táctil: un dedo gira; dos dedos desplazan y acercan.</p></>}
  </aside>}
  {selected && <aside className="inspector glass" aria-label="Datos del edificio"><div className="panel-heading"><span><Box size={16} />Edificio seleccionado</span><button className="icon-button" aria-label="Cerrar edificio" onClick={() => setSelected(null)}><X size={16} /></button></div><div className="building-height">{selected.height_m.toLocaleString('es-UY', { maximumFractionDigits: 1 })}<small>m <span>de altura aproximada</span></small></div><dl><div><dt>Contorno</dt><dd>{selected.geometry_source === 'overture' ? 'Overture Maps' : 'OpenStreetMap'}</dd></div><div><dt>Altura</dt><dd>{heightNames[selected.height_source] || selected.height_source}</dd></div><div><dt>Confianza del cálculo</dt><dd>{Math.round(selected.confidence * 100)} %</dd></div><div><dt>Elevación de la base</dt><dd>{selected.ground_elevation_m.toFixed(1)} m</dd></div></dl><p>Es una aproximación geográfica, con cubierta plana simplificada.</p></aside>}
  {(!manifest || webglError) && <div className="welcome glass"><Mountain size={32} strokeWidth={1.2} /><h2>{webglError ? 'No se pudo iniciar la escena 3D' : 'Preparando Minas'}</h2><p>{webglError ? 'Reintentá con efectos reducidos y comprobá que WebGL esté habilitado.' : error || progress}</p><button className="primary-button" onClick={() => { setWebglError(false); setLayers({ ...defaults, ao: false, shadows: false }); setRetry(prior => prior + 1) }}><RefreshCw size={15} />Reintentar</button></div>}
  {manifest && <div className={`loading-status glass ${mapLoading ? 'is-loading' : ''}`} role="status">
   {mapLoading ? <LoaderCircle size={13} className="spin" /> : <span className="live-dot" />}
   <span>{mapLoading ? 'Cargando mapa 3D…' : failed ? `${failed} sector(es) sin cargar` : 'Modelo listo'}</span>
   {failed > 0 && <button onClick={() => setRetry(prior => prior + 1)}>Reintentar</button>}
  </div>}
  <div className="compass" title="Orientación norte"><span>N</span><svg width="38" height="38" viewBox="0 0 38 38" role="img" aria-label="Norte geográfico" style={{ transform: `rotate(${northAngle}deg)` }}><circle cx="19" cy="19" r="17" fill="none" stroke="currentColor" strokeWidth="1" /><path d="M19 7 25 29 19 24 13 29Z" fill="currentColor" fillOpacity=".28" stroke="currentColor" strokeWidth="1" /></svg></div>
  <nav className="toolbar glass" aria-label="Controles de cámara">
   <div className="view-tabs"><button aria-label="Vista isométrica" className={!streetView && mode === 'iso' ? 'selected' : ''} onClick={() => act('iso')}><Box size={16} /><span>Isométrica</span></button><button aria-label="Vista superior" className={!streetView && mode === 'top' ? 'selected' : ''} onClick={() => act('top')}><Scan size={16} /><span>Superior</span></button></div>
   <div className="toolbar-separator" />
   <Tool label="Rotar a la izquierda" onClick={() => act('left')}><RotateCcw /></Tool><Tool label="Rotar a la derecha" onClick={() => act('right')}><RotateCw /></Tool><Tool label="Inclinar cámara" onClick={() => act('tilt')}><Mountain /></Tool><div className="toolbar-separator" />
   <Tool label="Centrar Minas" onClick={() => act('center')}><Focus /></Tool><Tool label="Vista general de la ciudad" onClick={() => act('overview')}><Maximize /></Tool><Tool label="Restablecer vista" onClick={() => act('reset')}><Home /></Tool>
  </nav>
  <nav className="zoom-tools glass" aria-label="Zoom"><Tool label="Acercar" onClick={() => act('zoomIn')}><Plus /></Tool><Tool label="Alejar" onClick={() => act('zoomOut')}><Minus /></Tool></nav>
  <footer className="map-footer"><div className="scale"><div style={{ width: Math.min(200, scaleMetres * view.zoom) }} /><span>{scaleMetres >= 1000 ? `${scaleMetres / 1000} km` : `${scaleMetres} m`}</span></div><button className="navigation-hint" onClick={() => togglePanel('help')}>{followBus ? 'Arrastrá para soltar la cámara' : streetView ? 'Arrastrá para mirar' : 'Arrastrá para explorar'} <span>·</span> Rueda para acercar<CircleHelp size={13} /></button><button className="attribution-button" onClick={() => togglePanel('about')}>IDE Uruguay · Overture · © OSM</button></footer>
 </main>
}

function Tool({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) { return <button className="tool" aria-label={label} title={label} onClick={onClick}>{children}</button> }
class SceneBoundary extends Component<{ children: ReactNode; onError: () => void }, { failed: boolean }> {
 state = { failed: false }
 static getDerivedStateFromError() { return { failed: true } }
 componentDidCatch() { this.props.onError() }
 render() { return this.state.failed ? null : this.props.children }
}
