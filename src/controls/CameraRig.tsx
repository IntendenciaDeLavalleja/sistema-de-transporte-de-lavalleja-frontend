import { useCallback, useEffect, useMemo, useRef } from 'react'
import type { RefObject } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { MOUSE, OrthographicCamera, PerspectiveCamera, Spherical, TOUCH, Vector3 } from 'three'
import type { OrbitControls as OrbitImpl } from 'three-stdlib'
import type { Command, Manifest, ViewState } from '../types'
import type { TransitPose, TransitSceneProps, TransitRoute } from '../transit/TransitScene'

const MIN_ZOOM = .045
const MAX_ZOOM = 24
const clampZoom = (zoom: number) => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, zoom))
const mouseButtons = { LEFT: MOUSE.PAN, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.ROTATE }
const touches = { ONE: TOUCH.PAN, TWO: TOUCH.DOLLY_PAN }
const streetMouse = { LEFT: MOUSE.ROTATE, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.ROTATE }
const streetTouches = { ONE: TOUCH.ROTATE, TWO: TOUCH.DOLLY_ROTATE }
const streetFollowTouches = { ONE: TOUCH.ROTATE, TWO: TOUCH.DOLLY_PAN }
const streetZoomLimit = (zoom: number) => Math.max(.62, Math.min(2.8, zoom))
const STREET_PIVOT = 1.1
// The 18 de Julio label supplies a centerline anchor and the local street bearing.
const STREET_EYE = new Vector3(21.29, 14.01, 68.36)
const STREET_DIRECTION = new Vector3(-.778, -.045, -.628).normalize()

type Motion = { position: Vector3; target: Vector3; zoom: number; zoomOnly?: boolean }
type Viewport = { width: number; height: number }

function cameraBasis(spherical: Spherical) {
 const backward = new Vector3().setFromSphericalCoords(1, spherical.phi, spherical.theta)
 const right = new Vector3(Math.cos(spherical.theta), 0, -Math.sin(spherical.theta))
 const up = new Vector3().crossVectors(backward, right)
 return { backward, right, up }
}

function groundShift(basis: ReturnType<typeof cameraBasis>, x: number, y: number) {
 const shift = new Vector3().addScaledVector(basis.right, x).addScaledVector(basis.up, y)
 return shift.addScaledVector(basis.backward, -shift.y / basis.backward.y)
}

function padding({ width, height }: Viewport) {
 return width <= 760 ? { left: 16, right: 16, top: 84, bottom: Math.min(285, height * .38) }
  : { left: Math.min(380, width * .4), right: 40, top: 92, bottom: 118 }
}

function paddedTarget(target: Vector3, spherical: Spherical, zoom: number, size: Viewport) {
 const pad = padding(size)
 return target.add(groundShift(cameraBasis(spherical), (pad.right - pad.left) / (2 * zoom), (pad.top - pad.bottom) / (2 * zoom)))
}

function followOnMap(camera: OrthographicCamera, controls: OrbitImpl, bus: TransitPose, zoom: number, size: Viewport, delta?: number) {
 const spherical = new Spherical().setFromVector3(camera.position.clone().sub(controls.target))
 const destination = paddedTarget(bus.position.clone(), spherical, zoom, size)
 const shift = destination.sub(controls.target).multiplyScalar(delta === undefined ? 1 : 1 - Math.exp(-delta * 5))
 controls.target.add(shift)
 camera.position.add(shift)
 camera.zoom += (zoom - camera.zoom) * (delta === undefined ? 1 : 1 - Math.exp(-delta * 8))
 camera.updateProjectionMatrix()
}

function followAtStreetLevel(camera: PerspectiveCamera, pivot: Vector3, bus: TransitPose, amount: number) {
 camera.position.lerp(bus.streetEye, amount)
 pivot.copy(bus.streetTarget).sub(camera.position).normalize().multiplyScalar(STREET_PIVOT).add(camera.position)
}

function routeFit(route: TransitRoute, spherical: Spherical, size: Viewport) {
 const basis = cameraBasis(spherical)
 const point = new Vector3()
 let minX = Infinity, minY = Infinity, minHeight = Infinity
 let maxX = -Infinity, maxY = -Infinity, maxHeight = -Infinity
 for (const position of route.points) {
  point.fromArray(position)
  const x = point.dot(basis.right), y = point.dot(basis.up)
  minX = Math.min(minX, x); maxX = Math.max(maxX, x)
  minY = Math.min(minY, y); maxY = Math.max(maxY, y)
  minHeight = Math.min(minHeight, point.y); maxHeight = Math.max(maxHeight, point.y)
 }
 const pad = padding(size)
 const zoom = clampZoom(Math.min((size.width - pad.left - pad.right) / Math.max(100, maxX - minX + 170),
  (size.height - pad.top - pad.bottom) / Math.max(100, maxY - minY + 150)))
 const target = groundShift(basis, (minX + maxX) / 2, (minY + maxY) / 2)
 const height = (minHeight + maxHeight) / 2
 target.addScaledVector(basis.backward, height / basis.backward.y)
 return { target: paddedTarget(target, spherical, zoom, size), zoom }
}

export function CameraRig({ command, manifest, onView, transit, busPose }: {
 command: Command | null
 manifest: Manifest
 onView: (view: ViewState) => void
 transit?: TransitSceneProps
 busPose?: RefObject<TransitPose | null>
}) {
 const ref = useRef<OrbitImpl>(null)
 const streetRef = useRef<OrbitImpl>(null)
 const { camera, size, gl, performance, set, get } = useThree()
 const mapCamera = useRef<OrthographicCamera>(null)
 const streetCamera = useMemo(() => new PerspectiveCamera(52, 1, .2, 3000), [])
 const streetPivot = useMemo(() => STREET_EYE.clone().addScaledVector(STREET_DIRECTION, STREET_PIVOT), [])
 const streetBackward = useMemo(() => new Vector3(), [])
 const streetFollowing = useRef(false)
 const streetAngle = useRef<Spherical | null>(null)
 const streetZoom = useRef(1)
 const streetActive = camera === streetCamera
 const cam = camera instanceof OrthographicCamera ? camera : mapCamera.current
 const motion = useRef<Motion | null>(null)
 const following = useRef(false)
 const followZoom = useRef(5)
 const processedCommand = useRef<number | null>(null)
 const onInterruptFollow = useRef(transit?.onInterruptFollow)
 const keys = useRef(new Set<string>())
 const stats = useRef({ time: 0, frames: 0, elapsed: 0 })

 useEffect(() => { if (camera instanceof OrthographicCamera) mapCamera.current = camera }, [camera])
 useEffect(() => {
  const pad = padding(size)
  if (!size.width || !size.height) return
  streetCamera.setViewOffset(size.width, size.height, (pad.right - pad.left) / 2,
   (pad.bottom - pad.top) / 2, size.width, size.height)
 }, [size, streetCamera])

 useEffect(() => { onInterruptFollow.current = transit?.onInterruptFollow }, [transit?.onInterruptFollow])
 const interruptFollow = useCallback(() => {
  if (!following.current) return
  following.current = false
  onInterruptFollow.current?.()
 }, [])

 useEffect(() => {
  const active = !!(transit?.followBus && transit.showBus)
  if (active && !following.current) {
   motion.current = null
   streetAngle.current = null
   streetFollowing.current = false
   followZoom.current = Math.max(cam?.zoom ?? 0, size.width <= 760 ? 4.8 : 5.2)
  }
  following.current = active
 }, [cam, size.width, transit?.followBus, transit?.showBus, transit?.route.id])

 const zoomCamera = useCallback((factor: number, x = 0, y = 0) => {
  if (get().camera === streetCamera) {
   streetZoom.current = streetZoomLimit(streetZoom.current * factor)
   return
  }
  const controls = ref.current
  if (!cam || !controls) return
  if (following.current) {
   followZoom.current = clampZoom(followZoom.current * factor)
   return
  }
  const pending = motion.current?.zoomOnly ? motion.current : null
  const previousZoom = pending?.zoom ?? cam.zoom
  const zoom = clampZoom(previousZoom * factor)
  const target = (pending?.target ?? controls.target).clone()
  const position = (pending?.position ?? cam.position).clone()
  const spherical = new Spherical().setFromVector3(position.clone().sub(target))
  const scale = 1 / previousZoom - 1 / zoom
  const shift = groundShift(cameraBasis(spherical), x * scale, y * scale)
  motion.current = { target: target.add(shift), position: position.add(shift), zoom, zoomOnly: true }
 }, [cam, get, streetCamera])

 useEffect(() => {
  const canvas = gl.domElement
  const wheel = (event: WheelEvent) => {
   if (!ref.current || !event.deltaY) return
   event.preventDefault()
   event.stopImmediatePropagation()
   const rect = canvas.getBoundingClientRect()
   const pixels = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1)
   const scale = Math.exp(-Math.max(-160, Math.min(160, pixels)) * .0027)
   zoomCamera(scale, event.clientX - rect.left - rect.width / 2, rect.top + rect.height / 2 - event.clientY)
  }
  canvas.addEventListener('wheel', wheel, { passive: false, capture: true })
  return () => canvas.removeEventListener('wheel', wheel, true)
 }, [gl, zoomCamera])

 useEffect(() => {
  const previous = gl.info.autoReset
  gl.info.autoReset = false
  return () => { gl.info.autoReset = previous; gl.info.reset() }
 }, [gl])

 useEffect(() => {
  const down = (event: KeyboardEvent) => {
   if (event.ctrlKey || event.metaKey || event.altKey || (event.target as HTMLElement)?.closest('dialog,input,textarea,select,[contenteditable=true]')) return
   const key = event.key.toLowerCase()
   if (['+', '=', '-', '_'].includes(key)) {
    zoomCamera(key === '+' || key === '=' ? 1.32 : 1 / 1.32)
    event.preventDefault()
   } else if (['w', 'a', 's', 'd', 'q', 'e', 'r'].includes(key)) {
    const street = get().camera === streetCamera
    if (street && key === 'r' && cam) set({ camera: cam })
    if (!street || (key !== 'w' && key !== 's')) interruptFollow()
    motion.current = null
    keys.current.add(key)
    event.preventDefault()
   }
  }
  const up = (event: KeyboardEvent) => keys.current.delete(event.key.toLowerCase())
  const clear = () => keys.current.clear()
  window.addEventListener('keydown', down); window.addEventListener('keyup', up); window.addEventListener('blur', clear)
  return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); window.removeEventListener('blur', clear) }
 }, [cam, get, interruptFollow, set, streetCamera, zoomCamera])

 useEffect(() => {
  const controls = ref.current
  if (!command || !cam || !controls || processedCommand.current === command.id) return
  processedCommand.current = command.id
  if (command.type === 'street') {
   motion.current = null
   streetFollowing.current = false
   const bus = busPose?.current
   const tracked = following.current && bus && bus.routeId === transit?.route.id ? bus : null
   if (streetActive) {
    if (tracked) followOnMap(cam, controls, tracked, followZoom.current, size)
    set({ camera: cam })
   } else {
    streetAngle.current = null
    streetZoom.current = 1
    streetCamera.zoom = .92
    // Start with a valid orbit radius. The first frame places it behind the live bus.
    streetCamera.position.copy(STREET_EYE)
    streetPivot.copy(STREET_EYE).addScaledVector(STREET_DIRECTION, STREET_PIVOT)
    streetCamera.lookAt(streetPivot)
    streetCamera.updateProjectionMatrix()
    set({ camera: streetCamera })
   }
   return
  }
  if (command.type === 'zoomIn' || command.type === 'zoomOut') {
   zoomCamera(command.type === 'zoomIn' ? 1.38 : 1 / 1.38)
   return
  }
  if (streetActive && (command.type === 'left' || command.type === 'right' || command.type === 'tilt')) {
   interruptFollow()
   const look = streetAngle.current ?? new Spherical().setFromVector3(streetCamera.position.clone().sub(streetPivot))
   if (command.type === 'tilt') look.phi = look.phi > 1.5 ? 1.41 : 1.53
   else look.theta += command.type === 'left' ? -Math.PI / 10 : Math.PI / 10
   streetAngle.current = look
   return
  }
  if (streetActive) set({ camera: cam })
  interruptFollow()
  let target = controls.target.clone()
  let zoom = cam.zoom
  const spherical = new Spherical().setFromVector3(cam.position.clone().sub(target))
  if (command.type === 'left') spherical.theta -= Math.PI / 8
  if (command.type === 'right') spherical.theta += Math.PI / 8
  if (command.type === 'tilt') spherical.phi = spherical.phi > 1.05 ? .55 : spherical.phi + .18
  if (command.type === 'top') { spherical.phi = .015; spherical.theta = 0 }
  if (command.type === 'iso') { spherical.phi = .78; spherical.theta = .55 }
  if (command.type === 'center') target.fromArray(manifest.initial_target || [0, 10, 0])
  if (command.type === 'reset') {
   target.fromArray(manifest.initial_target || [0, 10, 0])
   spherical.set(1600, .78, .55)
   zoom = Math.min(size.width / 1400, size.height / 900)
  }
  if (command.type === 'overview') {
   const bounds = manifest.bounds
   target.set((bounds[0] + bounds[2]) / 2, 15, (bounds[1] + bounds[3]) / 2)
   spherical.set(7000, .66, .25)
   zoom = Math.min(size.width / (bounds[2] - bounds[0] + 700), size.height / (bounds[3] - bounds[1] + 700)) * .85
  }
  if (command.type === 'route' && transit?.route.points.length) {
   spherical.set(2800, .6, .19)
   const fit = routeFit(transit.route, spherical, size)
   target = fit.target
   zoom = fit.zoom
  }
  if (command.type === 'stop' && transit) {
   const stop = transit.route.stops.find(item => item.id === transit.activeStopId)
   if (!stop) return
   zoom = Math.max(cam.zoom, size.width <= 760 ? 2.6 : 3.2)
   target = paddedTarget(new Vector3(...stop.position), spherical, zoom, size)
  }
  spherical.phi = Math.min(1.34, Math.max(.01, spherical.phi))
  motion.current = { target, position: target.clone().add(new Vector3().setFromSpherical(spherical)), zoom: clampZoom(zoom) }
 }, [command, cam, manifest, size, transit, busPose, interruptFollow, set, streetActive, streetCamera, streetPivot, zoomCamera])

 const startManual = useCallback(() => {
  motion.current = null
  interruptFollow()
 }, [interruptFollow])
 const startStreetManual = useCallback(() => { streetAngle.current = null }, [])
 const onControlChange = useCallback(() => {
  if (!following.current) performance.regress()
 }, [performance])

 const readView = (controls: OrbitImpl, zoom: number, delta: number, projection: 'street' | 'map') => {
  stats.current.time += delta
  stats.current.frames++
  stats.current.elapsed += delta
  if (stats.current.time > .3) {
   onView({ x: controls.target.x, z: controls.target.z, zoom, azimuth: controls.getAzimuthalAngle(), polar: controls.getPolarAngle(),
    width: size.width, height: size.height, projection, fps: Math.round(stats.current.frames / stats.current.elapsed),
    drawCalls: gl.info.render.calls, triangles: gl.info.render.triangles, geometries: gl.info.memory.geometries })
   stats.current = { time: 0, frames: 0, elapsed: 0 }
  }
  gl.info.reset()
 }

 useFrame((_state, delta) => {
  const bus = busPose?.current
  const tracked = bus && bus.routeId === transit?.route.id ? bus : null
  if (streetActive) {
   const controls = streetRef.current
   if (!controls) return
   const offset = streetCamera.position.clone().sub(controls.target)
   const current = new Spherical().setFromVector3(offset)
   if (Math.abs(current.radius - STREET_PIVOT) > .0001) {
    // Perspective OrbitControls dolly during a pinch. Convert it to a lens zoom.
    streetZoom.current = streetZoomLimit(streetZoom.current * STREET_PIVOT / current.radius)
    streetCamera.position.copy(controls.target).addScaledVector(offset, STREET_PIVOT / current.radius)
   }
   current.radius = STREET_PIVOT
   const held = keys.current
   if (held.has('w') || held.has('s')) {
    streetZoom.current = streetZoomLimit(streetZoom.current * Math.exp((held.has('w') ? 1 : -1) * Math.min(delta, .05)))
   }
   // A manual rotation releases the camera. A pinch changes only its radius.
   if (streetFollowing.current && offset.normalize().dot(streetBackward) < .99998) interruptFollow()
   if (following.current && tracked) {
    // Sharp reversals can require a new position on the approach to the turn.
    // Reframe there instead of gliding across the bus or nearby buildings.
    const reposition = !streetFollowing.current || streetCamera.position.distanceToSquared(tracked.streetEye) > 25
    followAtStreetLevel(streetCamera, streetPivot, tracked, reposition ? 1 : 1 - Math.exp(-delta * 14))
    streetFollowing.current = true
   } else {
    streetFollowing.current = false
    if (held.has('q') || held.has('e') || held.has('a') || held.has('d')) {
     const left = held.has('q') || held.has('a')
     current.theta += (left ? -1 : 1) * Math.min(delta, .05)
    }
    const turn = streetAngle.current
    if (turn) {
     const angle = Math.atan2(Math.sin(turn.theta - current.theta), Math.cos(turn.theta - current.theta))
     const amount = 1 - Math.exp(-delta * 9)
     current.theta += angle * amount
     current.phi += (turn.phi - current.phi) * amount
     if (Math.abs(angle) < .003 && Math.abs(turn.phi - current.phi) < .003) streetAngle.current = null
    }
    streetCamera.position.copy(streetPivot).add(offset.setFromSpherical(current))
   }
   controls.target.copy(streetPivot)
   const previousZoom = streetCamera.zoom
   streetCamera.zoom += (streetZoom.current - previousZoom) * (1 - Math.exp(-delta * 10))
   if (Math.abs(streetCamera.zoom - previousZoom) > .0001) streetCamera.updateProjectionMatrix()
   controls.update()
   if (streetFollowing.current) streetBackward.copy(streetCamera.position).sub(controls.target).normalize()
   // Keep the surrounding sectors streamed. A perspective lens has no constant map scale.
   readView(controls, streetCamera.zoom, delta, 'street')
   return
  }
  const controls = ref.current
  if (!cam || !controls) return
  if (following.current && tracked) {
   followOnMap(cam, controls, tracked, followZoom.current, size, delta)
  } else if (motion.current) {
   const smooth = motion.current
   const amount = 1 - Math.exp(-delta * 9)
   cam.position.lerp(smooth.position, amount); controls.target.lerp(smooth.target, amount)
   cam.zoom += (smooth.zoom - cam.zoom) * amount; cam.updateProjectionMatrix()
   if (cam.position.distanceTo(smooth.position) < .03 && Math.abs(cam.zoom - smooth.zoom) < .0001) {
    cam.position.copy(smooth.position); controls.target.copy(smooth.target)
    cam.zoom = smooth.zoom; cam.updateProjectionMatrix(); motion.current = null
   }
  }
  const held = keys.current
  if (held.size) {
   const step = Math.min(delta, .05) * 420 / cam.zoom
   const azimuth = controls.getAzimuthalAngle()
   const shift = new Vector3()
   if (held.has('w')) shift.add(new Vector3(-Math.sin(azimuth), 0, -Math.cos(azimuth)).multiplyScalar(step))
   if (held.has('s')) shift.add(new Vector3(Math.sin(azimuth), 0, Math.cos(azimuth)).multiplyScalar(step))
   if (held.has('a')) shift.add(new Vector3(-Math.cos(azimuth), 0, Math.sin(azimuth)).multiplyScalar(step))
   if (held.has('d')) shift.add(new Vector3(Math.cos(azimuth), 0, -Math.sin(azimuth)).multiplyScalar(step))
   controls.target.add(shift); cam.position.add(shift)
   if (held.has('q') || held.has('e')) {
    const spherical = new Spherical().setFromVector3(cam.position.clone().sub(controls.target))
    spherical.theta += (held.has('q') ? -1 : 1) * delta
    cam.position.copy(controls.target).add(new Vector3().setFromSpherical(spherical))
   }
   if (held.has('r')) {
    controls.target.fromArray(manifest.initial_target || [0, 10, 0])
    cam.position.copy(controls.target).add(new Vector3(850, 1130, 1250))
    cam.zoom = Math.min(size.width / 1400, size.height / 900); cam.updateProjectionMatrix()
   }
  }
  const bounds = manifest.bounds
  const old = controls.target.clone()
  const margin = transit ? Math.max(100, size.width / (cam.zoom * 3)) : 100
  controls.target.x = Math.max(bounds[0] - margin, Math.min(bounds[2] + margin, controls.target.x))
  controls.target.z = Math.max(bounds[1] - margin, Math.min(bounds[3] + margin, controls.target.z))
  controls.target.y = Math.max(-100, Math.min(400, controls.target.y))
  cam.position.add(controls.target.clone().sub(old)); controls.update()
  readView(controls, cam.zoom, delta, 'map')
 })

 return <>
  {cam && <OrbitControls ref={ref} camera={cam} makeDefault enabled={!streetActive} target={manifest.initial_target || [0, 10, 0]}
   onStart={startManual} onChange={onControlChange} enableDamping dampingFactor={.085} minZoom={MIN_ZOOM} maxZoom={MAX_ZOOM}
   minPolarAngle={.01} maxPolarAngle={1.34} maxDistance={14000} minDistance={50} screenSpacePanning={false}
   mouseButtons={mouseButtons} touches={touches} />}
  {streetActive && <OrbitControls ref={streetRef} camera={streetCamera} target={streetPivot} makeDefault
   onStart={startStreetManual} onChange={onControlChange} enableDamping dampingFactor={.085}
   enablePan={false} minDistance={.42} maxDistance={2.35} minPolarAngle={1.15} maxPolarAngle={1.92}
   mouseButtons={streetMouse} touches={transit?.followBus ? streetFollowTouches : streetTouches} />}
 </>
}
