import { test, expect } from '@playwright/test'
import path from 'node:path'
import fs from 'node:fs'
import { OrthographicCamera, Spherical, Vector3 } from 'three'
const screenshots = path.resolve('reports', 'screenshots')
fs.mkdirSync(screenshots, { recursive: true })

test('maqueta real: carga, cámaras, capas y tamaños de pantalla', async ({ page }) => {
 // La navegación completa incluye ocho capturas y la carga del modelo general en WebGL.
 test.setTimeout(300000)
 const errors: string[] = []
 page.on('pageerror', error => errors.push(error.message))
 page.on('console', message => { if (message.type() === 'error') errors.push(message.location().url + ' ' + message.text()) })
 const modelResponses: string[] = []
 page.on('response', response => { if (response.url().endsWith('.glb') && response.ok()) modelResponses.push(response.url()) })
 await page.goto('/')
 await expect(page.getByRole('heading', { name: 'Sistema de Transporte Urbano de Lavalleja' })).toBeVisible()
 await expect(page.getByRole('status')).toContainText('Modelo listo')
 await expect.poll(() => modelResponses.length).toBeGreaterThan(0)
 await expect(page.getByRole('status')).toContainText('Modelo listo')
 await expect(page.locator('canvas')).toBeVisible()
 await page.waitForTimeout(4000)
 const metrics: Record<string, unknown> = {}
 metrics.renderer = await page.evaluate(() => { const gl = document.querySelector('canvas')?.getContext('webgl2'); if (!gl) return 'unavailable'; const extension = gl.getExtension('WEBGL_debug_renderer_info'); return gl.getParameter(extension ? extension.UNMASKED_RENDERER_WEBGL : gl.RENDERER) })
 const snapshot = async () => page.locator('main.viewer').evaluate(element => ({ fps: element.getAttribute('data-fps'), drawCalls: element.getAttribute('data-draw-calls'), geometries: element.getAttribute('data-geometries') }))
 metrics.near = await snapshot()
 await page.screenshot({ path: path.join(screenshots, '01-isometrica.png') })
 const root = page.locator('main.viewer')
 const originalZoom = Number(await root.getAttribute('data-zoom'))
 await page.getByRole('button', { name: 'Acercar', exact: true }).click()
 await expect.poll(async () => Number(await root.getAttribute('data-zoom'))).toBeGreaterThan(originalZoom * 1.2)
 await page.getByRole('button', { name: 'Alejar', exact: true }).click()
 await expect.poll(async () => Number(await root.getAttribute('data-zoom'))).toBeLessThan(originalZoom * 1.05)
 await page.getByRole('button', { name: 'Vista superior', exact: true }).click()
 await page.waitForTimeout(1200)
 await page.screenshot({ path: path.join(screenshots, '02-superior.png') })
 await page.getByRole('button', { name: 'Capas', exact: true }).click()
 const buildings = page.getByLabel('Edificios', { exact: true })
 await buildings.uncheck(); await expect(buildings).not.toBeChecked()
 await buildings.check()
 const ortho = page.getByLabel('Ortofoto · sector central', { exact: true })
 if (await ortho.isEnabled()) {
  await ortho.check()
  await expect.poll(() => modelResponses.some(url => url.includes('/models/ortho-'))).toBe(true)
  await buildings.uncheck(); await page.waitForTimeout(1800)
  await page.screenshot({ path: path.join(screenshots, '03-ortofoto-comparacion.png') })
  await ortho.uncheck(); await buildings.check()
 }
 await page.getByRole('button', { name: 'Cerrar panel', exact: true }).click()
 await page.getByRole('button', { name: 'Vista isométrica', exact: true }).click()
 await page.getByRole('button', { name: 'Rotar a la izquierda', exact: true }).click()
 await page.getByRole('button', { name: 'Rotar a la derecha', exact: true }).click()
 await page.getByRole('button', { name: 'Inclinar cámara', exact: true }).click()
 await page.getByRole('button', { name: 'Centrar Minas', exact: true }).click()
 const canvas = page.locator('canvas'); const bounds = (await canvas.boundingBox())!
 await expect.poll(async () => canvas.evaluate(element => (element as HTMLCanvasElement).width)).toBe(bounds.width)
 await page.mouse.move(bounds.width * .55, bounds.height * .5)
 const beforePan = Number(await root.getAttribute('data-target-x'))
 const restingWidth = await canvas.evaluate(element => (element as HTMLCanvasElement).width)
 await page.mouse.down(); await page.mouse.move(bounds.width * .65, bounds.height * .5, { steps: 15 })
 await expect.poll(async () => canvas.evaluate(element => (element as HTMLCanvasElement).width)).toBeLessThan(restingWidth)
 await page.mouse.up()
 await expect.poll(async () => Math.abs(Number(await root.getAttribute('data-target-x')) - beforePan)).toBeGreaterThan(20)
 await expect.poll(async () => canvas.evaluate(element => (element as HTMLCanvasElement).width)).toBe(restingWidth)
 await page.getByRole('button', { name: 'Restablecer vista', exact: true }).click()
 await page.waitForTimeout(1300)
 const city = await (await page.request.get('/assets/city/manifest.json')).json()
 const target = new Vector3(...(city.initial_target || [0, 10, 0]) as [number, number, number])
 const nearestTile = [...city.tiles].sort((a, b) => Math.hypot(a.position[0] + 250 - target.x, a.position[2] + 250 - target.z) - Math.hypot(b.position[0] + 250 - target.x, b.position[2] + 250 - target.z))[0]
 const metadata = await (await page.request.get('/assets/city/' + nearestTile.metadata_url)).json()
 const camera = new OrthographicCamera(-bounds.width / 2, bounds.width / 2, bounds.height / 2, -bounds.height / 2, .5, 25000)
 camera.position.copy(target).add(new Vector3().setFromSpherical(new Spherical(1600, .78, .55))); camera.lookAt(target)
 camera.zoom = Math.min(bounds.width / 1400, bounds.height / 900); camera.updateProjectionMatrix(); camera.updateMatrixWorld()
 let inspected = false
 for (const building of metadata.buildings.filter(item => item.footprint.length === 5 && !item.holes.length).slice(0, 80)) {
  const ring = building.footprint.slice(0, -1)
  const point = new Vector3(ring.reduce((sum, p) => sum + p[0], 0) / ring.length, building.ground_elevation_m - city.origin.base_elevation_m + building.height_m, ring.reduce((sum, p) => sum + p[1], 0) / ring.length).project(camera)
  const x = (point.x + 1) * bounds.width / 2, y = (1 - point.y) * bounds.height / 2
  if (x < 360 || x > bounds.width - 360 || y < 250 || y > bounds.height - 200) continue
  await page.mouse.click(x, y)
  try { await expect(page.getByRole('complementary', { name: 'Datos del edificio' })).toBeVisible({ timeout: 1200 }); inspected = true; break } catch { /* Try the next actual footprint if another object occludes this roof. */ }
 }
 expect(inspected).toBe(true)
 await page.screenshot({ path: path.join(screenshots, '08-edificio.png') })
 await page.getByRole('button', { name: 'Cerrar edificio', exact: true }).click()
 await page.getByRole('button', { name: 'Acercar', exact: true }).click()
 await page.getByRole('button', { name: 'Acercar', exact: true }).click()
 await page.waitForTimeout(1600)
 await page.screenshot({ path: path.join(screenshots, '04-detalle-barrio.png') })
 await page.getByRole('button', { name: 'Vista general de la ciudad', exact: true }).click()
 await expect(page.getByRole('status')).toContainText('Modelo listo')
 const manifest = await (await page.request.get('/assets/city/manifest.json')).json()
 if (manifest.area === 'minas') await expect.poll(() => modelResponses.some(url => url.endsWith('overview.glb'))).toBe(true)
 await page.waitForTimeout(1600)
 await page.screenshot({ path: path.join(screenshots, '05-ciudad-completa.png') })
 metrics.overview = await snapshot()
 await page.getByRole('button', { name: 'Restablecer vista', exact: true }).click()
 await page.getByRole('button', { name: 'Información y fuentes', exact: true }).click()
 await expect(page.getByText('Una ciudad, datos reales')).toBeVisible()
 await page.waitForTimeout(1700)
 await page.screenshot({ path: path.join(screenshots, '06-interfaz-completa.png') })
 await page.getByRole('button', { name: 'Cerrar panel', exact: true }).click()
 await page.setViewportSize({ width: 390, height: 844 })
 await page.waitForTimeout(1400)
 await page.screenshot({ path: path.join(screenshots, '07-movil.png') })
 metrics.mobile = await snapshot()
 fs.writeFileSync(path.join(screenshots, '..', 'browser-metrics.json'), JSON.stringify({ environment: 'Microsoft Edge headless on Windows, automated real-model navigation; observed frame and resource counters, no guaranteed desktop FPS.', ...metrics }, null, 2))
 await expect(page.getByRole('button', { name: 'Acercar', exact: true })).toBeVisible()
 await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
 expect(errors).toEqual([])
})

test('sector faltante se informa y puede recuperarse', async ({ page }) => {
 await page.route('**/models/**/*.glb', route => route.request().url().endsWith('overview.glb') ? route.continue() : route.fulfill({ status: 404, body: 'Missing sector for resilience test' }))
 await page.goto('/')
 // The network opens at full-route scale, where the overview model is sufficient.
 // Reset to neighborhood scale so the test actually exercises the missing sectors.
 await expect(page.getByRole('button', { name: 'Ver recorrido', exact: true })).toBeVisible()
 await page.getByRole('button', { name: 'Restablecer vista', exact: true }).click()
 await expect(page.getByRole('status')).toContainText('sin cargar')
 await page.unroute('**/models/**/*.glb')
 await page.getByRole('button', { name: 'Reintentar', exact: true }).click()
 await expect(page.getByRole('status')).toContainText('Modelo listo')
})
