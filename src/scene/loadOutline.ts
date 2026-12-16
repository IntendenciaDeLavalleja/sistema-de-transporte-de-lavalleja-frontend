import { BufferAttribute, BufferGeometry } from 'three'
import { architecturalEdges } from './architecturalEdges'

interface OutlineJob {
 source: BufferGeometry
 signal: AbortSignal
 resolve: (outline: BufferGeometry | null) => void
}

const queue: OutlineJob[] = []
let worker: Worker | null = null
let active: OutlineJob | undefined
let workerFailed = false

function runNext() {
 if (active) return
 while (queue.length) {
  const job = queue.shift()!
  if (job.signal.aborted) {
   job.resolve(null)
   continue
  }
  if (!worker && !workerFailed) {
   try {
    worker = new Worker(new URL('./architecturalEdges.worker.ts', import.meta.url), { type: 'module' })
    worker.onmessage = ({ data }: MessageEvent<Uint16Array | Uint32Array>) => {
     const completed = active
     active = undefined
     if (completed && !completed.signal.aborted) {
      const geometry = new BufferGeometry().setAttribute('position', completed.source.getAttribute('position'))
      geometry.setIndex(new BufferAttribute(data, 1))
      completed.resolve(geometry)
     } else completed?.resolve(null)
     runNext()
    }
    worker.onerror = () => {
     worker?.terminate()
     worker = null
     workerFailed = true
     if (active) queue.unshift(active)
     active = undefined
     runNext()
    }
   } catch {
    workerFailed = true
   }
  }
  if (!worker) {
   job.resolve(architecturalEdges(job.source))
   continue
  }

  // Send copies so the renderer keeps ownership of the model's vertex buffers.
  const attribute = job.source.getAttribute('position')
  const positions = new Float32Array(attribute.count * 3)
  for (let vertex = 0; vertex < attribute.count; vertex++) {
   const offset = vertex * 3
   positions[offset] = attribute.getX(vertex)
   positions[offset + 1] = attribute.getY(vertex)
   positions[offset + 2] = attribute.getZ(vertex)
  }
  const sourceIndex = job.source.getIndex()
  const index = sourceIndex ? new Uint32Array(sourceIndex.array) : null
  active = job
  worker.postMessage({ positions, index }, index ? [positions.buffer, index.buffer] : [positions.buffer])
  return
 }
}

export function loadOutline(source: BufferGeometry, signal: AbortSignal) {
 return new Promise<BufferGeometry | null>(resolve => {
  queue.push({ source, signal, resolve })
  runNext()
 })
}
