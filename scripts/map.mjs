// Guardamos una sola copia, comprimida, por modelo. Al armar la web se
// verifica el manifiesto y se generan también los GLB para clientes sin gzip.
import { copyFile, mkdir, readFile, stat, writeFile } from 'node:fs/promises'
import { basename, dirname, join } from 'node:path'
import { gunzipSync } from 'node:zlib'

const destination = process.argv[2] || 'public'
if (!['dist', 'public'].includes(destination)) throw new Error('Destino inválido')
const source = 'map/city'
const target = join(destination, 'assets', 'city')
const manifest = JSON.parse(await readFile(join(source, 'manifest.json'), 'utf8'))

if (manifest.area !== 'minas' || !manifest.coverage_complete || !manifest.tiles?.length) {
  throw new Error('El manifiesto debe contener la cobertura completa de Minas.')
}

async function asset(url) {
  if (typeof url !== 'string' || url.includes('..') ||
      !/^(manifest\.json|(models|tiles|metadata|labels)\/[a-z0-9_.\/-]+\.(glb|jpg|json))$/i.test(url)) {
    throw new Error('Ruta de recurso inválida en el manifiesto')
  }
  const output = join(target, url)
  await mkdir(dirname(output), { recursive: true })
  if (url.endsWith('.glb')) {
    const gz = await readFile(join(source, url + '.gz'))
    const glb = gunzipSync(gz)
    if (glb.toString('ascii', 0, 4) !== 'glTF' || glb.readUInt32LE(8) !== glb.length) {
      throw new Error('Modelo inválido: ' + basename(url))
    }
    await writeFile(output, glb)
    await writeFile(output + '.gz', gz)
  } else {
    const input = join(source, url)
    if (!(await stat(input)).size) throw new Error('Recurso vacío: ' + url)
    if (url.endsWith('.json')) JSON.parse(await readFile(input, 'utf8'))
    await copyFile(input, output)
  }
}

for (const tile of manifest.tiles) {
  await asset(tile.url)
  await asset(tile.lod_url)
  await asset(tile.metadata_url)
}
await asset(manifest.overview.url)
await asset(manifest.street_names.url)
for (const image of manifest.orthophotos) {
  await asset(image.url)
  if (image.model_url) await asset(image.model_url)
}
await mkdir(join(destination, 'reports'), { recursive: true })
for (const file of ['summary.json', 'progress.json']) {
  await copyFile(join('map', 'reports', file), join(destination, 'reports', file))
}
await asset('manifest.json')
console.log('Minas · ' + manifest.tiles.length + ' sectores y ' + manifest.building_count + ' edificios.')
