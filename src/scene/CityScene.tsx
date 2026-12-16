import { useEffect, useMemo, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { Canvas, useThree } from '@react-three/fiber'
import type { ThreeEvent } from '@react-three/fiber'
import { Line, OrthographicCamera, SoftShadows } from '@react-three/drei'
import { Bloom, EffectComposer, N8AO, ToneMapping } from '@react-three/postprocessing'
import { ToneMappingMode } from 'postprocessing'
import { BufferGeometry, Float32BufferAttribute, Group, LineBasicMaterial, LineSegments, Mesh, MeshStandardMaterial, Vector3 } from 'three'
import type { OrbitControls } from 'three-stdlib'
import { CameraRig } from '../controls/CameraRig'
import { TransitMarkerProjection, TransitMarkers, TransitScene } from '../transit/TransitScene'
import type { TransitMarkerElements, TransitPose, TransitSceneProps } from '../transit/TransitScene'
import { StreetNames } from './StreetNames'
import { addFacadeCoordinates, nightBuildingMaterial } from './architecturalNight'
import { loadOutline } from './loadOutline'
import { loadModel, disposeModel } from '../loaders/model'
import { CITY } from '../types'
import type { Building, Command, Layers, Manifest, Tile, ViewState } from '../types'

const colors: Record<string, string> = { buildings: '#f3f4f1', roads: '#d9dfd8', terrain: '#eceeea', sidewalks: '#f0f1ed', green: '#c7d9c7', borders: '#9ebfa3' }
const nightColors: Record<string, string> = {
 roads: '#131d27',
 terrain: '#070d15',
 sidewalks: '#17232e',
 green: '#0b171a',
 borders: '#384b58',
}

function layerName(mesh: Mesh) { return String(mesh.userData.layer || mesh.name).split('_')[0] }
function contains(point: [number, number], ring: [number, number][]) {
 let inside = false
 for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
  const [xi, zi] = ring[i], [xj, zj] = ring[j]
  if ((zi > point[1]) !== (zj > point[1]) && point[0] < (xj - xi) * (point[1] - zi) / (zj - zi) + xi) inside = !inside
 }
 return inside
}

function Sector({ tile, layers, night, overview = false, onStatus, onSelect }: {
 tile: Tile; layers: Layers; night: boolean; overview?: boolean; onStatus: (id: string, status: string) => void; onSelect: (building: Building | null) => void
}) {
 const [scene, setScene] = useState<Group | null>(null)
 const metadata = useRef<Building[]>([])
 const originalMaterials = useRef(new Map<Mesh, Mesh['material']>())
 const nightMaterials = useRef(new Map<Mesh, ReturnType<typeof nightBuildingMaterial>>())
 const gl = useThree(state => state.gl)
 const controls = useThree(state => state.controls) as unknown as OrbitControls | undefined
 useEffect(() => {
  const controller = new AbortController(); let model: Group | null = null
  onStatus(tile.id, 'loading')
  loadModel(CITY + tile.url, controller.signal).then(group => {
   model = group
   group.traverse(object => {
    const mesh = object as Mesh
    if (!mesh.isMesh || layerName(mesh) !== 'buildings') return
    originalMaterials.current.set(mesh, mesh.material)
    const placeholder = new BufferGeometry().setAttribute('position', new Float32BufferAttribute([], 3))
    const outline = new LineSegments(placeholder, new LineBasicMaterial({ transparent: true, depthWrite: false }))
    outline.name = 'architectural-edges'
    outline.raycast = () => {}
    mesh.add(outline)
    void loadOutline(mesh.geometry, controller.signal).then(geometry => {
     if (!geometry) return
     if (controller.signal.aborted) {
      geometry.dispose()
      return
     }
     placeholder.dispose()
     outline.geometry = geometry
    })
   })
   setScene(group); onStatus(tile.id, 'ready')
   if (!overview) fetch(CITY + tile.metadata_url, { signal: controller.signal }).then(response => {
    if (!response.ok) throw new Error('No metadata')
    return response.json()
   }).then(data => { metadata.current = data.buildings }).catch(error => { if (error.name !== 'AbortError') console.warn(`Metadatos no disponibles: ${tile.id}`) })
  }).catch(error => { if (error.name !== 'AbortError') { onStatus(tile.id, 'error'); console.warn(`${tile.id}: ${error.message}`) } })
  return () => {
   controller.abort()
   for (const [mesh, material] of originalMaterials.current) mesh.material = material
   originalMaterials.current.clear()
   for (const material of nightMaterials.current.values()) material.dispose()
   nightMaterials.current.clear()
   if (model) disposeModel(model)
   gl.shadowMap.needsUpdate = true
   onStatus(tile.id, 'unloaded')
  }
 }, [tile.id, tile.url, tile.metadata_url, overview, onStatus, gl])
 useEffect(() => {
  scene?.traverse(object => {
   const mesh = object as Mesh
   if (!mesh.isMesh) return
   const layer = layerName(mesh)
   if (layer === 'buildings') {
    const original = originalMaterials.current.get(mesh)
    if (night && original) {
     let material = nightMaterials.current.get(mesh)
     if (!material) {
      const hasCoordinates = !overview && addFacadeCoordinates(mesh.geometry)
      material = nightBuildingMaterial(hasCoordinates)
      nightMaterials.current.set(mesh, material)
     }
    material.uniforms.architectureDetail.value = layers.borders ? 1 : 0
     mesh.material = material
    } else if (original) mesh.material = original
   }
   const palette = night ? nightColors : colors
   if (palette[layer]) {
    const material = mesh.material as MeshStandardMaterial
    material.color.set(palette[layer]); material.roughness = 1; material.metalness = 0
    material.emissive.set(night ? palette[layer] : '#000000')
    material.emissiveIntensity = night ? .24 : 0
   }
   if (layer === 'buildings') {
    const showOutline = layers.borders && (!overview || night)
    const outline = mesh.getObjectByName('architectural-edges') as LineSegments<BufferGeometry, LineBasicMaterial> | undefined
    if (outline) {
     outline.visible = showOutline
     outline.material.color.set(night ? '#d5e2ed' : '#9ebfa3')
     outline.material.opacity = night ? (overview ? .38 : .74) : .3
    }
   }
   mesh.visible = layer === 'sidewalks' ? layers.roads : layer in layers ? layers[layer as keyof Layers] : true
   mesh.castShadow = !night && layers.shadows && layer === 'buildings'
   mesh.receiveShadow = !night && layers.shadows
  })
  gl.shadowMap.needsUpdate = true
 }, [scene, layers, gl, night, overview])
 function click(event: ThreeEvent<MouseEvent>) {
  if (event.delta > 4 || overview) return
  event.stopPropagation()
  const p: [number, number] = [event.point.x, event.point.z]
  const building = metadata.current.find(item => contains(p, item.footprint) && !item.holes.some(hole => contains(p, hole)))
  onSelect(building || null)
 }
 function center(event: ThreeEvent<MouseEvent>) {
  event.stopPropagation()
  if (controls?.object.type === 'OrthographicCamera') {
   const next = new Vector3(event.point.x, event.point.y, event.point.z)
   controls.object.position.add(next.clone().sub(controls.target))
   controls.target.copy(next)
  }
 }
 return scene ? <group position={tile.position}><primitive object={scene} onClick={click} onDoubleClick={center} dispose={null} /></group> : null
}

function Selection({ building, base, night }: { building: Building; base: number; night: boolean }) {
 const points = useMemo(() => building.footprint.map(([x, z]) => [x, building.ground_elevation_m - base + building.height_m + .25, z] as [number, number, number]), [building, base])
 return <Line points={points} color={night ? '#78f4ce' : '#4a8061'} lineWidth={2} depthTest={false} renderOrder={10} />
}

export default function CityScene({ manifest, layers, command, view, onView, onStatus, onSelect, selected, streetLabels, night = false, transit }: {
 manifest: Manifest; layers: Layers; command: Command | null; view: ViewState; onView: (view: ViewState) => void
 onStatus: (id: string, status: string) => void; onSelect: (building: Building | null) => void; selected: Building | null; streetLabels: RefObject<HTMLDivElement | null>
 night?: boolean
 transit?: TransitSceneProps
}) {
 const [renderQuality, setRenderQuality] = useState(1)
 const busPose = useRef<TransitPose | null>(null)
 const transitMarkers = useRef<TransitMarkerElements>({ stops: new Map(), bus: null, bounds: [] })
 const streetView = view.projection === 'street'
 const far = !streetView && (view.zoom < .25 || view.width / view.zoom > 4700)
 const active = useMemo(() => {
  if (far) return []
  const radius = streetView ? 820 : Math.max(view.width, view.height) / view.zoom * .75 + 450
  return manifest.tiles.map(tile => ({ tile, distance: Math.hypot((tile.bounds[0] + tile.bounds[2]) / 2 - view.x, (tile.bounds[1] + tile.bounds[3]) / 2 - view.z) }))
   .filter(item => item.distance < radius).sort((a, b) => a.distance - b.distance).slice(0, 36).map(item => item.tile)
 }, [manifest, far, streetView, view.x, view.z, view.zoom, view.width, view.height])
 const overview = useMemo(() => ({ id: 'overview', position: [0, 0, 0], url: manifest.overview.url, metadata_url: '', bounds: manifest.bounds } as Tile), [manifest])
 const initialZoom = Math.min(window.innerWidth / 1400, window.innerHeight / 900)
 const target = manifest.initial_target || [0, 10, 0]
 return <div style={{ position: 'absolute', inset: 0 }}><Canvas shadows dpr={Math.max(1, Math.min(window.devicePixelRatio || 1, 1.5)) * renderQuality} performance={{ min: .65, max: 1, debounce: 400 }} gl={{ antialias: true, preserveDrawingBuffer: true, powerPreference: 'high-performance' }}
  onPointerMissed={() => onSelect(null)} aria-label="Maqueta tridimensional navegable de Minas">
  <color attach="background" args={[night ? '#030509' : '#e9ede8']} />
  {night && streetView && <fog attach="fog" args={['#030509', 90, 450]} />}
  <ShadowCache />
  <RenderResolution onQuality={setRenderQuality} />
  <OrthographicCamera makeDefault position={[target[0] + 800, target[1] + 1140, target[2] + 1300]} zoom={initialZoom} near={.5} far={25000} />
  <ambientLight intensity={night ? .68 : .8} />
  <hemisphereLight args={[night ? '#e0eeff' : '#ffffff', night ? '#343e52' : '#b4bdaa', night ? .85 : 1.2]} />
  <directionalLight position={[-1100, 1800, -650]} intensity={night ? 1.3 : 2.5} color={night ? '#cbdcff' : '#fffdf5'} castShadow={!night && layers.shadows}
   shadow-mapSize={[2048, 2048]} shadow-camera-left={-1800} shadow-camera-right={1800} shadow-camera-top={1800} shadow-camera-bottom={-1800}
   shadow-camera-near={100} shadow-camera-far={6000} shadow-bias={-.00006} shadow-normalBias={.3} />
  {!night && layers.shadows && <SoftShadows size={18} samples={8} focus={.5} />}
  {far ? <Sector key={manifest.generated_at + '-overview'} tile={overview} layers={layers} night={night} overview onStatus={onStatus} onSelect={onSelect} /> : active.map(tile =>
   <Sector key={manifest.generated_at + tile.id} tile={tile} layers={layers} night={night} onStatus={onStatus} onSelect={onSelect} />)}
  {layers.ortho && manifest.orthophotos.filter(ortho => 'model_url' in ortho).map(ortho =>
   <PhotoModel key={ortho.sheet} url={String((ortho as unknown as { model_url: string }).model_url)} />)}
  {selected && layers.buildings && <Selection building={selected} base={manifest.origin.base_elevation_m} night={night} />}
  {transit && <TransitScene {...transit} night={night} busPose={busPose} overview={far} />}
  <CameraRig command={command} manifest={manifest} onView={onView} transit={transit} busPose={busPose} />
  {transit && !streetView && <TransitMarkerProjection route={transit.route} elements={transitMarkers.current} busPose={busPose} overview={far} />}
  <StreetNames manifest={manifest} enabled={layers.streetNames && !streetView} container={streetLabels} markers={transit && transitMarkers.current.bounds} />
  <EffectComposer multisampling={0}>
   <N8AO enabled={!night && layers.ao && !far} quality="low" aoRadius={4} intensity={1.15} distanceFalloff={1} halfRes color="#7f8f79" />
   {night && <Bloom luminanceThreshold={.38} luminanceSmoothing={.25} intensity={.23} mipmapBlur levels={3} />}
   <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
  </EffectComposer>
 </Canvas>{transit && !streetView && <TransitMarkers {...transit} night={night} elements={transitMarkers.current} />}</div>
}

function RenderResolution({ onQuality }: { onQuality: (quality: number) => void }) {
 const quality = useThree(state => state.performance.current)
 // Keep Canvas's configured DPR in sync, including when live metrics rerender its parent.
 useEffect(() => onQuality(quality), [quality, onQuality])
 return null
}

function ShadowCache() {
 const gl = useThree(state => state.gl)
 useEffect(() => {
  const previous = gl.shadowMap.autoUpdate
  gl.shadowMap.autoUpdate = false
  gl.shadowMap.needsUpdate = true
  return () => { gl.shadowMap.autoUpdate = previous }
 }, [gl])
 return null
}

function PhotoModel({ url }: { url: string }) {
 const [scene, setScene] = useState<Group | null>(null)
 useEffect(() => {
  const controller = new AbortController(); let model: Group | null = null
  loadModel(CITY + url, controller.signal).then(group => { model = group; setScene(group) }).catch(error => { if (error.name !== 'AbortError') console.warn(error) })
  return () => { controller.abort(); if (model) disposeModel(model) }
 }, [url])
 return scene ? <primitive object={scene} dispose={null} /> : null
}
