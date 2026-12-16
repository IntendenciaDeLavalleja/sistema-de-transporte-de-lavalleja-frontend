export type Layer = 'buildings' | 'roads' | 'streetNames' | 'terrain' | 'green' | 'borders' | 'shadows' | 'ortho' | 'ao'
export type Layers = Record<Layer, boolean>
export type Command = { id: number; type: 'zoomIn' | 'zoomOut' | 'left' | 'right' | 'tilt' | 'top' | 'iso' | 'reset' | 'center' | 'overview' | 'route' | 'stop' | 'street' }
export interface Tile {
 id: string; position: [number, number, number]; bounds: [number, number, number, number]
 url: string; lod_url: string; metadata_url: string; buildings: number; triangles: number; bytes: number
}
export interface Building {
 id: string; height_m: number; ground_elevation_m: number; height_source: string
 geometry_source: string; height_class: string; confidence: number; footprint: [number, number][]; holes: [number, number][][]
}
export interface Manifest {
 area: string; generated_at: string; coverage_complete: boolean; building_count: number; sheet_count: number
 initial_target?: [number, number, number]
 street_names?: { url: string; street_count: number; label_count: number; generated_at: string }
 coverage_km2: number; height_sources: Record<string, number>; tiles: Tile[]; bounds: [number, number, number, number]
 origin: { east: number; north: number; lon: number; lat: number; base_elevation_m: number }
 overview: { url: string; bytes: number; triangles: number }
 orthophotos: { sheet: string; url: string; bounds_metric: [number, number, number, number] }[]
 attributions: { label: string; url: string }[]; limitations: string[]
}
export interface ViewState {
 x: number; z: number; zoom: number; azimuth: number; width: number; height: number
 projection?: 'street' | 'map'
 polar?: number
 fps: number; drawCalls: number; triangles: number; geometries: number
}
export const CITY = '/assets/city/'
