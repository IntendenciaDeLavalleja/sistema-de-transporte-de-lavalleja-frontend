import { useEffect, useRef } from 'react'
import type { RefObject } from 'react'
import { useFrame } from '@react-three/fiber'
import { Vector3 } from 'three'
import { CITY } from '../types'
import type { Manifest } from '../types'

interface StreetName {
 id: string; name: string; short_name: string | null; priority: number
 position: [number, number, number]; start: [number, number, number]; end: [number, number, number]
}
type Box = { left: number; right: number; top: number; bottom: number }
const overlaps = (a: Box, b: Box) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top

export function StreetNames({ manifest, enabled, container, markers }: {
 markers?: Box[]
 manifest: Manifest; enabled: boolean; container: RefObject<HTMLDivElement | null>
}) {
 const names = useRef<StreetName[]>([])
 const pool = useRef<HTMLSpanElement[]>([])
 const retained = useRef(new Set<string>())
 const widthCache = useRef(new Map<string, number>())
 const measure = useRef<CanvasRenderingContext2D | null>(null)
 const vectors = useRef([new Vector3(), new Vector3(), new Vector3()])
 const url = manifest.street_names?.url
 const updated = manifest.street_names?.generated_at
 useEffect(() => {
  const host = container.current
  if (!host) return
  const controller = new AbortController()
  names.current = []; retained.current.clear(); host.dataset.labelCount = '0'
  const canvas = document.createElement('canvas')
  measure.current = canvas.getContext('2d')
  if (measure.current) measure.current.font = '600 11px "Segoe UI", Arial, sans-serif'
  pool.current = Array.from({ length: 60 }, () => {
   const span = document.createElement('span'); span.className = 'street-label'; span.style.display = 'none'
   host.appendChild(span); return span
  })
  if (url) {
   host.dataset.state = 'loading'
   fetch(CITY + url, { signal: controller.signal, cache: 'no-cache' }).then(response => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    return response.json() as Promise<{ labels: StreetName[] }>
   }).then(data => { names.current = data.labels; host.dataset.state = 'ready' })
    .catch(error => { if (error.name !== 'AbortError') { host.dataset.state = 'error'; console.warn(`Nombres de calles: ${error.message}`) } })
  } else host.dataset.state = 'unavailable'
  return () => { controller.abort(); host.replaceChildren(); pool.current = []; names.current = [] }
 }, [container, url, updated])

 useFrame(({ camera, size }) => {
  const host = container.current
  if (!host) return
  if (!enabled || !names.current.length) {
   for (const node of pool.current) node.style.display = 'none'
   host.dataset.labelCount = '0'; return
  }
  // Use logical screen pixels, independent of the 3D renderer's adaptive resolution.
  camera.updateMatrixWorld()
  const { width, height } = size
  const [position, start, end] = vectors.current
  // At city scale the 170 m anchors are shorter than most names. Prefer
  // arterials, use compact titles, and leave space around transport markers.
  const overview = camera.zoom < .5
  const candidates = []
  for (const name of names.current) {
   if (overview && name.priority > 3) continue
   position.fromArray(name.position).project(camera)
   if (position.z < -1 || position.z > 1) continue
   const x = (position.x + 1) * width / 2, y = (1 - position.y) * height / 2
   if (x < 20 || x > width - 20 || y < 155 || y > height - 150) continue
   start.fromArray(name.start).project(camera); end.fromArray(name.end).project(camera)
   const dx = (end.x - start.x) * width / 2, dy = -(end.y - start.y) * height / 2
   const span = Math.hypot(dx, dy)
   const textWidth = (text: string) => {
    if (!widthCache.current.has(text)) widthCache.current.set(text, (measure.current?.measureText(text).width || text.length * 6) + (text.length - 1) * .25)
    return widthCache.current.get(text)!
   }
   let text = name.name, length = textWidth(text)
   if (length + 16 > span && name.short_name) { text = name.short_name; length = textWidth(text) }
   if (overview) {
    text = text.replace(/^Avenida /, 'Av. ').replace(/\bDoctor /, 'Dr. ').replace(/\bBrigadier /, 'Brig. ').replace(/\bGeneral /, 'Gral. ')
    length = textWidth(text)
    if (span < 14 || length > span * 4) continue
   } else if (length + 16 > span) continue
   let angle = Math.atan2(dy, dx)
   if (angle > Math.PI / 2) angle -= Math.PI
   if (angle < -Math.PI / 2) angle += Math.PI
   const halfWidth = Math.abs(Math.cos(angle)) * length / 2 + Math.abs(Math.sin(angle)) * 8 + 7
   const halfHeight = Math.abs(Math.sin(angle)) * length / 2 + Math.abs(Math.cos(angle)) * 8 + 7
   const box = { left: x - halfWidth, right: x + halfWidth, top: y - halfHeight, bottom: y + halfHeight }
   if (box.left < 12 || box.right > width - 12 || box.top < 145 || box.bottom > height - 140) continue
   if (markers && (width > 760 ? box.left < 365 : box.bottom > height * .5)) continue
   if (markers?.some(marker => overlaps(marker, box))) continue
   candidates.push({ name, text, x, y, angle, box, distance: (x - width / 2) ** 2 + (y - height / 2) ** 2 })
  }
  candidates.sort((a, b) => a.name.priority - b.name.priority || Number(retained.current.has(b.name.id)) - Number(retained.current.has(a.name.id)) || a.distance - b.distance)
  const boxes: Box[] = [], repeated = new Map<string, [number, number][]>()
  const keep = new Set<string>(), limit = overview ? (width < 600 ? 5 : 16) : width < 600 ? 20 : 60
  let count = 0
  for (const label of candidates) {
   if (count >= limit) break
   const key = label.name.name.toLocaleLowerCase('es')
   if ((overview && repeated.has(key)) || boxes.some(box => overlaps(box, label.box)) || repeated.get(key)?.some(([x, y]) => Math.hypot(x - label.x, y - label.y) < 330)) continue
   const node = pool.current[count]
   if (!node) break
   if (node.textContent !== label.text) node.textContent = label.text
   node.dataset.streetName = label.name.name
   node.style.display = 'block'
   node.style.transform = `translate3d(${label.x.toFixed(1)}px,${label.y.toFixed(1)}px,0) translate(-50%,-50%) rotate(${label.angle}rad)`
   keep.add(label.name.id); boxes.push(label.box)
   const locations = repeated.get(key) || []; locations.push([label.x, label.y]); repeated.set(key, locations)
   count++
  }
  for (let i = count; i < pool.current.length; i++) pool.current[i].style.display = 'none'
  host.dataset.labelCount = String(count); retained.current = keep
 })
 return null
}
