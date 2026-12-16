import { BufferGeometry, Triangle, Vector3 } from 'three'

// The city GLBs split vertices at face boundaries to preserve flat walls and roofs.
// Weld coincident positions for the edge lookup while keeping the original position buffer.
export function architecturalEdges(source: BufferGeometry) {
 const positions = source.getAttribute('position')
 const index = source.getIndex()
 const vertexCount = positions.count
 const cornerCount = index?.count ?? vertexCount
 const vertexIds = new Uint32Array(vertexCount)
 const vertices = new Map<string, number>()

 for (let vertex = 0; vertex < vertexCount; vertex++) {
  const x = Math.round(positions.getX(vertex) * 10000)
  const y = Math.round(positions.getY(vertex) * 10000)
  const z = Math.round(positions.getZ(vertex) * 10000)
  const key = `${x},${y},${z}`
  const existing = vertices.get(key)
  vertexIds[vertex] = existing ?? vertex
  if (existing === undefined) vertices.set(key, vertex)
 }

 const output: number[] = []
 const pending = new Map<number, number>()
 const normals = new Float32Array(cornerCount)
 const triangle = new Triangle()
 const normal = new Vector3()
 const crease = Math.cos(24 * Math.PI / 180)

 function addEdge(from: number, to: number, face: number) {
  const key = from * vertexCount + to
  const reverse = to * vertexCount + from
  const adjacent = pending.get(reverse)
  if (adjacent !== undefined && adjacent >= 0) {
   const dot = normal.x * normals[adjacent] + normal.y * normals[adjacent + 1] + normal.z * normals[adjacent + 2]
   if (dot <= crease) output.push(from, to)
   pending.set(reverse, -1)
  } else if (!pending.has(key)) {
   pending.set(key, face)
  }
 }

 for (let face = 0; face < cornerCount; face += 3) {
  const a = vertexIds[index?.getX(face) ?? face]
  const b = vertexIds[index?.getX(face + 1) ?? face + 1]
  const c = vertexIds[index?.getX(face + 2) ?? face + 2]
  if (a === b || b === c || c === a) continue
  triangle.a.fromBufferAttribute(positions, a)
  triangle.b.fromBufferAttribute(positions, b)
  triangle.c.fromBufferAttribute(positions, c)
  triangle.getNormal(normal)
  normals[face] = normal.x
  normals[face + 1] = normal.y
  normals[face + 2] = normal.z
  addEdge(a, b, face)
  addEdge(b, c, face)
  addEdge(c, a, face)
 }

 for (const [key, face] of pending) {
  if (face >= 0) output.push(Math.floor(key / vertexCount), key % vertexCount)
 }

 const outline = new BufferGeometry()
 outline.setAttribute('position', positions)
 outline.setIndex(output)
 return outline
}
