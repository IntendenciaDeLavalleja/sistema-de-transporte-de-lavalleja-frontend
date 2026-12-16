import type { ActiveFix, Fix, Leg, LineInfo } from './api'
import { useEffect, useMemo, useRef } from 'react'
import type { RefObject } from 'react'
import { useFrame } from '@react-three/fiber'
import { Line } from '@react-three/drei'
import type { BufferGeometry, Camera } from 'three'
import { BoxGeometry, Color, CylinderGeometry, Float32BufferAttribute, Group, PerspectiveCamera, Vector3 } from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

type Position = [number, number, number]

export interface TransitStop {
 id: string
 name: string
 order: number
 distance: number
 position: Position
 overview_elevation?: number
}

export interface TransitRoute extends LineInfo {
 revision: number
 legs: Leg[]
 duration: number
 loop: boolean
 length: number
 points: Position[]
 overview_elevations?: number[]
 stops: TransitStop[]
}

export interface TransitTelemetry {
 routeId: string
 progress: number
 speedKmh: number
 nextStopId: string
 nextStopName: string
 etaSeconds: number
 dwelling: boolean
}

export interface TransitSceneProps {
 route: TransitRoute
 fix?: Fix
 showBus: boolean
 followBus: boolean
 activeStopId?: string
 onSelectStop?: (stop: TransitStop) => void
 onTelemetry?: (value: TransitTelemetry) => void
 onInterruptFollow?: () => void
}

export interface TransitPose {
 position: Vector3
 streetEye: Vector3
 streetTarget: Vector3
 heading: number
 routeId: string
}

export type MarkerBounds = {left: number; right: number; top: number; bottom: number}
export type TransitMarkerElements = {
 bounds: MarkerBounds[]
 stops: Map<string, HTMLButtonElement>
 bus: HTMLDivElement | null
}

const STREET_TRAIL_DISTANCE = 16
const MIN_STREET_DISTANCE = 12
const STREET_EYE_HEIGHT = 2.65
const STREET_TARGET_HEIGHT = 1.8
const DAY_BUS_BODY = '#d8193f'
const DAY_BUS_TRIM = '#fff1de'
const DAY_BUS_BADGE = '#b71538'

function prepareRoute(route: TransitRoute) {
 const points = route.points.map(point => new Vector3(...point))
 const distances = [0]
 for (let i = 1; i < points.length; i++) {
  distances.push(distances[i - 1] + points[i - 1].distanceTo(points[i]))
 }
 const length = distances[distances.length - 1]
 return { points, distances, length, stops: route.stops, legs: route.legs, duration: route.duration, loop: route.loop }
}

function samplePosition(prepared: ReturnType<typeof prepareRoute>, distance: number, target: Vector3, elevations?: number[]) {
 const { points, distances, length } = prepared
 const wrapped = prepared.loop ? ((distance % length) + length) % length : Math.max(0, Math.min(length, distance))
 let start = 0
 let end = distances.length - 1
 while (end - start > 1) {
  const middle = (start + end) >>> 1
  if (distances[middle] <= wrapped) start = middle
  else end = middle
 }
 const span = distances[end] - distances[start]
 const fraction = span > 0 ? (wrapped - distances[start]) / span : 0
 target.copy(points[start]).lerp(points[end], fraction)
 if (elevations) target.y = elevations[start] + (elevations[end] - elevations[start]) * fraction
}

function sampleStreetCamera(prepared: ReturnType<typeof prepareRoute>, distance: number, pose: TransitPose) {
 const { streetEye, streetTarget } = pose
 samplePosition(prepared, distance, streetTarget)
 // A loop can double back toward the camera. Sample farther along the
 // approach to keep the eye outside the bus while staying over the street.
 for (let trail = STREET_TRAIL_DISTANCE; trail <= 64; trail += 2) {
  samplePosition(prepared, distance - trail, streetEye)
  const separation = Math.hypot(streetEye.x - streetTarget.x, streetEye.z - streetTarget.z)
  if (separation >= MIN_STREET_DISTANCE) break
 }
 if (!prepared.loop && distance < STREET_TRAIL_DISTANCE) {
  samplePosition(prepared, distance + STREET_TRAIL_DISTANCE, streetEye)
  streetEye.sub(streetTarget).negate().add(streetTarget)
 }
 streetEye.y += STREET_EYE_HEIGHT
 streetTarget.y += STREET_TARGET_HEIGHT
}

function stopElevation(stop: TransitStop, overview: boolean) {
 return (overview ? stop.overview_elevation : undefined) ?? stop.position[1]
}

function vehicleAt(prepared: ReturnType<typeof prepareRoute>, fix: ActiveFix) {
 const { legs, duration, length, stops } = prepared
 let distance = fix.distance
 let speed = fix.speedKmh / 3.6
 let dwelling = false
 let time = 0
 if (fix.mode === 'simulation') {
  time = (fix.elapsed + (performance.now() - fix.received) / 1000) % duration
  const leg = legs.find(item => time < item.at + item.seconds) || legs[legs.length - 1]
  const t = time - leg.at - leg.dwell
  const top = 1.5 * leg.ramp
  if (t < 0) {
   distance = leg.start
   speed = 0
   dwelling = true
  } else if (t < leg.ramp) {
   speed = t * 1.5
   distance = leg.start + t * speed / 2
  } else if (t < leg.ramp + leg.cruise) {
   speed = top
   distance = leg.start + top * (t - leg.ramp / 2)
  } else {
   const left = Math.max(0, leg.seconds - leg.dwell - t)
   speed = left * 1.5
   distance = leg.end - left * speed / 2
  }
 }
 const nextStop = (dwelling ? stops.find(p => Math.abs(p.distance-distance)<.1) : stops.find(p => p.distance>distance))
  ?? (prepared.loop ? stops[0] : undefined)
 let eta = 0
 if (nextStop && !dwelling) {
  const index = legs.findIndex(l => Math.abs(l.start-nextStop.distance)<.01)
  const arrival = index < 0 ? duration : legs[index].at
  const remaining = nextStop.distance - distance
  eta = fix.mode==='simulation' ? (arrival - time + duration) % duration :
   speed>0 ? (remaining < 0 ? remaining + length : remaining)/speed : -1
 }
 return { distance, speed, nextStop, eta, dwelling }
}

function makeBusGeometry(body: string, night: boolean) {
 const parts: BufferGeometry[] = []
 const trim = night ? '#edf5f9' : DAY_BUS_TRIM

 // Static parts share one vertex-colored mesh, so details cost no extra draw calls.
 function add(part: BufferGeometry, color: string, [x, y, z]: Position) {
  const geometry = part.index ? part.toNonIndexed() : part
  if (geometry !== part) part.dispose()
  geometry.translate(x, y, z)
  const { r, g, b } = new Color(color)
  const colors = new Float32Array(geometry.getAttribute('position').count * 3)
  for (let i = 0; i < colors.length; i += 3) {
   colors[i] = r
   colors[i + 1] = g
   colors[i + 2] = b
  }
  geometry.setAttribute('color', new Float32BufferAttribute(colors, 3))
  parts.push(geometry)
 }

 function box(size: Position, position: Position, color: string) {
  add(new BoxGeometry(...size), color, position)
 }

 add(new RoundedBoxGeometry(2.65, 2.85, 10.6, 1, .3), body, [0, 1.92, 0])
 add(new RoundedBoxGeometry(2.52, .29, 10.15, 1, .12), trim, [0, 3.33, 0])
 box([2.53, .42, 10.4], [0, .62, 0], '#18212f')
 if (!night) {
  add(new RoundedBoxGeometry(1.68, .065, 8.8, 1, .025), body, [0, 3.48, .03])
  box([2.22, .22, .12], [0, .89, 5.25], '#18212f')
  box([2.22, .22, .12], [0, .89, -5.25], '#18212f')
 }

 for (const side of [-1, 1]) {
  box([.025, .92, 9.12], [side * 1.333, 2.48, -.12], '#182737')
  for (const z of [2.55, .85, -.85, -2.55]) {
   box([.018, .93, .11], [side * 1.348, 2.48, z], night ? body : '#3b4855')
  }
  if (!night) box([.029, .19, 9.53], [side * 1.329, 1.78, -.04], trim)
  for (const z of [-3.25, 3.2]) {
   add(new CylinderGeometry(.56, .56, .39, 10).rotateZ(Math.PI / 2), '#121a23', [side * 1.18, .57, z])
   if (!night) add(new CylinderGeometry(.25, .25, .045, 10).rotateZ(Math.PI / 2), '#c1c5ca', [side * 1.38, .57, z])
  }
  box([.41, .23, .04], [side * .89, 1.3, 5.31], '#fff2bc')
  box([.35, .24, .04], [side * .89, 1.3, -5.31], '#ff6979')
 }

 box([2.2, .95, .04], [0, 2.56, 5.31], '#152637')
 box([2.04, .79, .04], [0, 2.55, -5.31], '#1b2c3e')
 box([1.65, .16, .035], [0, 3.05, 5.33], night ? '#d3faff' : trim)
 const geometry = mergeGeometries(parts)
 for (const part of parts) part.dispose()
 return geometry
}

function BusModel({ color, night }: { color: string; night: boolean }) {
 const body = night ? color : DAY_BUS_BODY
 const geometry = useMemo(() => makeBusGeometry(body, night), [body, night])
 useEffect(() => () => geometry.dispose(), [geometry])
 return <mesh geometry={geometry}><meshBasicMaterial vertexColors /></mesh>
}

export function TransitScene({ route, fix, showBus, followBus, activeStopId, onTelemetry, night, busPose, overview }: TransitSceneProps & {
 night: boolean
 overview: boolean
 busPose: RefObject<TransitPose | null>
}) {
 const prepared = useMemo(() => prepareRoute(route), [route])
 const elevations = overview ? route.overview_elevations : undefined
 const routePoints = useMemo(() => route.points.map(([x, y, z], index) =>
  new Vector3(x, (elevations?.[index] ?? y) + .62, z)), [route, elevations])
 const routeTint = useMemo(() => new Color(route.color).lerp(new Color('#fff'), night ? .17 : .03), [route.color, night])
 const bus = useRef<Group>(null)
 const first = useRef(new Vector3())
 const last = useRef(new Vector3())
 const pose = useRef<TransitPose>({
  position: new Vector3(), streetEye: new Vector3(), streetTarget: new Vector3(), heading: 0, routeId: '',
 })
 const lastUpdate = useRef(-Infinity)
 const displayed = useRef(false)

 useFrame(({ clock, camera }, delta) => {
  if (!showBus || !prepared.length || !prepared.duration || fix?.status!=='ok') {
   busPose.current = null
   displayed.current = false
   return
  }
  const elapsed = clock.elapsedTime
  const current = vehicleAt(prepared, fix)
  const currentPose = pose.current
  const changedRoute = currentPose.routeId !== route.id
  const street = camera instanceof PerspectiveCamera
  samplePosition(prepared, current.distance, currentPose.position, street ? undefined : elevations)
  currentPose.position.y += .27
  samplePosition(prepared, current.distance - 3.25, first.current)
  samplePosition(prepared, current.distance + 3.25, last.current)
  const dx = last.current.x - first.current.x
  const dz = last.current.z - first.current.z
  const heading = Math.atan2(dx, dz)
  const angleDifference = Math.atan2(Math.sin(heading - currentPose.heading), Math.cos(heading - currentPose.heading))
  currentPose.heading = changedRoute ? heading : currentPose.heading + angleDifference * (1 - Math.exp(-delta * 9))
  currentPose.routeId = route.id
  if (street && showBus && followBus) sampleStreetCamera(prepared, current.distance, currentPose)
  busPose.current = currentPose
  if (bus.current) {
   bus.current.position.copy(currentPose.position)
   const pitch = street ? Math.atan2(last.current.y - first.current.y, Math.hypot(dx, dz)) : 0
   if (street) bus.current.position.y = (first.current.y + last.current.y) / 2 + .06
   bus.current.rotation.set(-pitch, currentPose.heading, 0, 'YXZ')
   const zoom = 'zoom' in camera ? Number(camera.zoom) : 1
   bus.current.scale.setScalar(street ? 1 : Math.max(1, Math.min(2.4, 2.15 / zoom)))
  }
  if (showBus && (changedRoute || !displayed.current || elapsed - lastUpdate.current >= .25)) {
   onTelemetry?.({ routeId: route.id, progress: current.distance / prepared.length, speedKmh: Math.round(current.speed * 3.6),
    nextStopId: current.nextStop?.id || '', nextStopName: current.nextStop?.name || '', etaSeconds: Math.ceil(current.eta), dwelling: current.dwelling })
   lastUpdate.current = elapsed
  }
  displayed.current = showBus
 }, -2)

 if (routePoints.length < 2) return null
 return <group name={`transit-${route.id}`}>
  <Line points={routePoints} color={night ? routeTint : '#f8fafc'} lineWidth={night ? 10 : 7}
   transparent opacity={night ? .18 : .73} depthWrite={false} renderOrder={21} raycast={() => {}} />
  <Line points={routePoints} color={routeTint} lineWidth={night ? 3.8 : 3.6}
   transparent opacity={.97} depthWrite={false} renderOrder={22} raycast={() => {}} />
  {route.stops.map(stop => {
   const active = stop.id === activeStopId
   return <group key={stop.id} position={[stop.position[0], stopElevation(stop, overview), stop.position[2]]}>
    <mesh position={[0, .85, 0]} rotation={[-Math.PI / 2, 0, 0]} renderOrder={23} raycast={() => {}}>
     <circleGeometry args={[active ? 5 : 3.75, 18]} />
     <meshBasicMaterial color={routeTint} depthWrite={false} />
    </mesh>
   </group>
  })}
  {showBus && <group ref={bus} name={`bus-${route.id}`}>
   <BusModel color={route.color} night={night} />
  </group>}
 </group>
}

export function TransitMarkers({ route, showBus, activeStopId, onSelectStop, night, elements }: TransitSceneProps & {
 night: boolean
 elements: TransitMarkerElements
}) {
 return <div className="transit-map-labels" style={{ position: 'absolute', inset: 0, pointerEvents: 'none', overflow: 'hidden', zIndex: 1 }}>
  {route.stops.map((stop, index) => {
   const active = stop.id === activeStopId
   return <button key={stop.id} type="button" title={stop.name}
    ref={element => { if (element) elements.stops.set(stop.id, element); else elements.stops.delete(stop.id) }}
    className={`map-stop-marker${active ? ' is-selected' : ''}`} aria-label={`Parada ${stop.order}. ${stop.name} · punto ${index+1}`} aria-pressed={active}
    onClick={() => onSelectStop?.(stop)}
    style={{ position: 'absolute', left: 0, top: 0, visibility: 'hidden', pointerEvents: 'auto',
     color: active ? '#111d2b' : '#f2f8fc', background: active ? route.color : '#102131', border: `1px solid ${route.color}`,
     borderRadius: '50%', width: active ? 24 : 20, height: active ? 24 : 20, display: 'grid', placeItems: 'center',
     font: '600 10px "IBM Plex Mono", Consolas, monospace', lineHeight: 1, padding: 0, cursor: 'pointer',
     boxShadow: night ? `0 0 10px ${route.color}55` : '0 1px 5px #14233440' }}>{stop.order}</button>
  })}
  {showBus && <div className="map-bus-label" ref={element => { elements.bus = element }} style={{ position: 'absolute', left: 0, top: 0,
   visibility: 'hidden', display: 'flex', gap: 5, alignItems: 'center', whiteSpace: 'nowrap', color: night ? '#eaf8ff' : '#fff8ee',
   background: night ? '#0c1d2c' : DAY_BUS_BADGE, border: `1px solid ${night ? route.color : DAY_BUS_TRIM}`, padding: '3px 6px', borderRadius: 5,
   font: '600 10px "IBM Plex Mono", Consolas, monospace', boxShadow: night ? `0 0 11px ${route.color}50` : '0 2px 8px #550b2855' }}>
   <span style={{ background: night ? route.color : DAY_BUS_TRIM, width: 4, height: 4, borderRadius: '50%' }} />{route.id}
  </div>}
 </div>
}

function placeMarker(bounds: MarkerBounds[], element: HTMLElement, world: Vector3, camera: Camera, width: number, height: number, above = 0) {
 world.project(camera)
 const visible = world.z > -1 && world.z < 1 && Math.abs(world.x) < 1.04 && Math.abs(world.y) < 1.04
 element.style.visibility = visible ? 'visible' : 'hidden'
 if (!visible) return
 const x = (world.x + 1) * width / 2
 const y = (1 - world.y) * height / 2 - above
 const padding = above ? 66 : 14
 bounds.push({left: x-padding, right: x+padding, top: y-14, bottom: y+14})
 element.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) translate(-50%, -50%)`
}

export function TransitMarkerProjection({ route, elements, busPose, overview }: {
 route: TransitRoute
 elements: TransitMarkerElements
 busPose: RefObject<TransitPose | null>
 overview: boolean
}) {
 const world = useRef(new Vector3())
 useFrame(({ camera, size }) => {
  camera.updateMatrixWorld()
  elements.bounds.length = 0
  for (const stop of route.stops) {
   const element = elements.stops.get(stop.id)
   if (element) placeMarker(elements.bounds, element, world.current.set(stop.position[0], stopElevation(stop, overview), stop.position[2]), camera, size.width, size.height)
  }
  const bus = busPose.current
  if (elements.bus && bus?.routeId === route.id) {
   placeMarker(elements.bounds, elements.bus, world.current.copy(bus.position), camera, size.width, size.height, 24)
  }
 })
 return null
}
