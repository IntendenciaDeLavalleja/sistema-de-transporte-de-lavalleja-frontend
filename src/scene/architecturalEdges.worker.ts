import { BufferAttribute, BufferGeometry } from 'three'
import { architecturalEdges } from './architecturalEdges'

interface OutlineRequest {
 positions: Float32Array
 index: Uint16Array | Uint32Array | null
}

globalThis.addEventListener('message', (event: MessageEvent<OutlineRequest>) => {
 const source = new BufferGeometry().setAttribute('position', new BufferAttribute(event.data.positions, 3))
 if (event.data.index) source.setIndex(new BufferAttribute(event.data.index, 1))
 const indices = architecturalEdges(source).getIndex()!.array
 globalThis.postMessage(indices, { transfer: [indices.buffer] })
})
