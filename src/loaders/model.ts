import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js'
import { Group, Material, Mesh, Texture } from 'three'

let active = 0
const queue: (() => void)[] = []
async function slot(signal: AbortSignal) {
 if (signal.aborted) throw new DOMException('Aborted', 'AbortError')
 if (active >= 3) await new Promise<void>((resolve) => queue.push(resolve))
 active++
 if (signal.aborted) { release(); throw new DOMException('Aborted', 'AbortError') }
}
function release() { active--; queue.shift()?.() }
export async function loadModel(url: string, signal: AbortSignal) {
 await slot(signal)
 try {
  const response = await fetch(url, { signal })
  if (!response.ok) throw new Error(`Sector no disponible (${response.status})`)
  const buffer = await response.arrayBuffer()
  if (signal.aborted) throw new DOMException('Aborted', 'AbortError')
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
  const gltf = await loader.parseAsync(buffer, url.slice(0, url.lastIndexOf('/') + 1))
  if (signal.aborted) { disposeModel(gltf.scene); throw new DOMException('Aborted', 'AbortError') }
  return gltf.scene
 } finally { release() }
}
export function disposeModel(group: Group) {
 const materials = new Set<Material>(); const textures = new Set<Texture>()
 group.traverse(object => {
  const mesh = object as Mesh
  if (mesh.geometry) mesh.geometry.dispose()
  if (mesh.material) {
   for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
    materials.add(material)
    Object.values(material).forEach(value => { if (value instanceof Texture) textures.add(value) })
   }
  }
 })
 textures.forEach(texture => texture.dispose()); materials.forEach(material => material.dispose())
}
