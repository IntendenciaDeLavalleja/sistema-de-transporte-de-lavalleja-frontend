import { Float32BufferAttribute, ShaderMaterial, UniformsLib, UniformsUtils } from 'three'
import type { BufferGeometry } from 'three'

// The detailed GLBs have a separate vertex at every triangle corner. Both
// triangles of a wall share its two horizontal endpoints and its full height.
// Give both triangles matching grid coordinates along the wall and its floors.
export function addFacadeCoordinates(geometry: BufferGeometry) {
 const positions = geometry.getAttribute('position')
 const index = geometry.getIndex()
 if (positions.count % 3 || (index && index.count !== positions.count)) return false
 if (index) {
  for (let corner = 0; corner < index.count; corner++) {
   if (index.getX(corner) !== corner) return false
  }
 }

 const coordinates = new Float32Array(positions.count * 2)
 for (let a = 0; a < positions.count; a += 3) {
  const b = a + 1, c = a + 2
  const bottom = Math.min(positions.getY(a), positions.getY(b), positions.getY(c))
  const top = Math.max(positions.getY(a), positions.getY(b), positions.getY(c))
  const height = top - bottom
  if (height < .05) continue

  let x = positions.getX(a), z = positions.getZ(a)
  let dx = positions.getX(b) - x, dz = positions.getZ(b) - z
  if (dx * dx + dz * dz < 1e-8) {
   dx = positions.getX(c) - x
   dz = positions.getZ(c) - z
  }
  const lengthSquared = dx * dx + dz * dz
  if (lengthSquared < 1e-8) continue
  if (dx < 0 || (dx === 0 && dz < 0)) {
   x += dx
   z += dz
   dx = -dx
   dz = -dz
  }
  const verticalDivisions = Math.max(1, Math.round(Math.sqrt(lengthSquared) / 3.8))
  const floors = Math.max(1, Math.round(height / 2.95))
  for (let corner = a; corner <= c; corner++) {
   const along = (positions.getX(corner) - x) * dx + (positions.getZ(corner) - z) * dz
   coordinates[corner * 2] = along * verticalDivisions / lengthSquared
   coordinates[corner * 2 + 1] = (positions.getY(corner) - bottom) * floors / height
  }
 }
 geometry.setAttribute('facadeCoord', new Float32BufferAttribute(coordinates, 2))
 return true
}

const vertexShader = /* glsl */`
 varying vec3 vBuildingPosition;
 varying vec3 vBuildingNormal;
 #ifdef FACADE_COORDINATES
  attribute vec2 facadeCoord;
  varying vec2 vFacadeCoord;
 #endif
 #include <fog_pars_vertex>

 void main() {
  vec4 worldPosition = modelMatrix * vec4(position, 1.0);
  vec4 mvPosition = viewMatrix * worldPosition;
  vBuildingPosition = worldPosition.xyz;
  vBuildingNormal = mat3(modelMatrix) * normal;
  #ifdef FACADE_COORDINATES
   vFacadeCoord = facadeCoord;
  #endif
  gl_Position = projectionMatrix * mvPosition;
  #include <fog_vertex>
 }
`

const fragmentShader = /* glsl */`
 uniform float architectureDetail;
 varying vec3 vBuildingPosition;
 varying vec3 vBuildingNormal;
 #ifdef FACADE_COORDINATES
  varying vec2 vFacadeCoord;
 #endif
 #include <fog_pars_fragment>

 vec2 gridStroke(vec2 coordinates, vec2 pixel, vec2 width) {
  vec2 distanceToLine = abs(fract(coordinates + 0.5) - 0.5) / pixel;
  return 1.0 - smoothstep(width, width + 0.68, distanceToLine);
 }

 void main() {
  vec3 normal = normalize(vBuildingNormal);
  vec3 ink = vec3(0.0038, 0.0058, 0.0095);
  vec3 silver = vec3(0.38, 0.46, 0.52);
  vec2 roofCoord = mat2(0.743, -0.669, 0.669, 0.743) * vBuildingPosition.xz;
  roofCoord /= 3.8;

  #ifdef FACADE_COORDINATES
   vec2 facade = vFacadeCoord;
  #else
   vec2 wallAxis = vec2(normal.z, -normal.x);
   vec2 facade = vec2(dot(vBuildingPosition.xz, wallAxis) / 3.8, vBuildingPosition.y / 3.0);
  #endif

  // Compute derivatives outside the roof/wall branch. Antialias strokes and
  // suppress subdivisions which are too small to resolve at map scale.
  vec2 facadePixel = max(fwidth(facade), vec2(0.0001));
  vec2 roofPixel = max(fwidth(roofCoord), vec2(0.0001));
  float facadeFootprint = max(facadePixel.x, facadePixel.y);
  float wallDetail = 1.0 - smoothstep(0.20, 0.63, facadeFootprint);

  vec3 surface;
  if (abs(normal.y) > 0.55) {
   float roofDetail = 1.0 - smoothstep(0.16, 0.52, max(roofPixel.x, roofPixel.y));
   vec2 roofLines = gridStroke(roofCoord, roofPixel, vec2(0.13));
   surface = ink * 1.48 + silver * max(roofLines.x, roofLines.y) * roofDetail * 0.23;
  } else {
   vec2 wallLines = gridStroke(facade, facadePixel, vec2(0.18, 0.27));
   float lightDirection = 0.76 + 0.24 * abs(dot(normal.xz, vec2(0.83, 0.56)));
   surface = ink * lightDirection + silver * max(wallLines.x * 0.46, wallLines.y * 0.86) * wallDetail;
  }
  gl_FragColor = vec4(mix(ink, surface, architectureDetail), 1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
  #include <fog_fragment>
 }
`

export function nightBuildingMaterial(hasFacadeCoordinates: boolean) {
 return new ShaderMaterial({
  name: 'Arquitectura nocturna',
  defines: hasFacadeCoordinates ? { FACADE_COORDINATES: 1 } : {},
  uniforms: { ...UniformsUtils.clone(UniformsLib.fog), architectureDetail: { value: 1 } },
  vertexShader,
  fragmentShader,
  fog: true,
  polygonOffset: true,
  polygonOffsetFactor: 1,
  polygonOffsetUnits: 1,
 })
}
