import path from 'node:path'
import { test, expect } from '@playwright/test'

const base = process.env.STUL_TEST_URL
const password = process.env.STUL_TEST_PASSWORD
const token = process.env.STUL_TEST_TOKEN
const shots = path.resolve('reports', 'screenshots')
const example = (file: string) => path.resolve('tests/fixtures', file + '-ejemplo.geojson')
test.skip(!base || !password || !token, 'Ejecutar con un entorno local integrado de prueba con STUL_TEST_URL.')

test('tres capas independientes, publicación, horarios y GPS', async ({ page, context }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto(base + '/admin')
  await page.getByLabel('Contraseña').fill(password!)
  await page.getByRole('button', { name: 'Ingresar al panel' }).click()
  await expect(page.getByRole('button', { name: 'Nueva línea' })).toBeVisible()
  const initial = await (await page.request.get(base + '/api/lines')).json()
  if (initial.lines.length) {
    await expect(page.locator('.telemetry').getByText('En línea')).toBeVisible()
  }
  await page.screenshot({ path: path.join(shots, '21-administracion.png') })
  await page.getByRole('button', { name: 'Nueva línea' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('input[type=file]')).toHaveCount(3)
  await dialog.getByLabel('Código').fill('TEST')
  await dialog.getByLabel('Nombre público').fill('Servicio de prueba')
  await dialog.getByLabel('Recorrido', { exact: true }).setInputFiles(example('recorrido'))
  await dialog.getByLabel('Paradas', { exact: true }).setInputFiles(example('paradas'))
  await dialog.getByLabel('Horarios', { exact: true }).setInputFiles(example('horarios'))
  await page.screenshot({ path: path.join(shots, '22-crear-linea.png') })
  await dialog.getByRole('button', { name: 'Crear borrador' }).click()
  await expect(page.getByRole('heading', { name: 'Servicio de prueba' })).toBeVisible()
  await expect(page.getByText('2 paradas vinculadas')).toBeVisible()
  await expect(page.locator('.telemetry').getByText('Borrador')).toBeVisible()
  const published = async () =>
    (await (await page.request.get(base + '/api/lines')).json()).lines.find(
      (line: { id: string }) => line.id === 'TEST',
    )
  expect(await published()).toBeUndefined()
  await page.getByRole('button', { name: 'Cargar Horarios' }).click()
  await dialog.getByLabel('Horarios', { exact: true }).setInputFiles(example('paradas'))
  await dialog.getByRole('button', { name: 'Guardar cambios' }).click()
  await expect(dialog.getByRole('alert')).toContainText('dias')
  await dialog.getByRole('button', { name: 'Cancelar' }).click()
  // Replacing a single attachment must not reset either of the other two.
  await page.getByRole('button', { name: 'Cargar Paradas' }).click()
  await dialog.getByLabel('Paradas', { exact: true }).setInputFiles(example('paradas'))
  await dialog.getByRole('button', { name: 'Guardar cambios' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('TEST · paradas-ejemplo (2)', { exact: true })).toBeVisible()
  await expect(page.getByText('2 paradas vinculadas')).toBeVisible()
  await expect(page.getByText('horarios-ejemplo.geojson', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Editar línea' }).click()
  await dialog.getByLabel('Publicar en el visor de pasajeros').check()
  await dialog.getByRole('button', { name: 'Guardar cambios' }).click()
  await expect(dialog).toBeHidden()
  const testLine = await published()
  expect(testLine.schedules).toHaveLength(2)
  const visitor = await context.newPage()
  visitor.on('pageerror', (e) => errors.push(e.message))
  await visitor.goto(base + '/')
  await visitor.getByRole('button', { name: 'TEST Servicio de prueba' }).click()
  await expect(visitor.getByRole('list', { name: 'Paradas de TEST' }).getByRole('listitem')).toHaveCount(2)
  const schedules = visitor.getByRole('button', { name: 'Ver horarios' })
  await schedules.click()
  await expect(visitor.getByRole('dialog', { name: /Horarios de salida.*Servicio de prueba/ })).toBeVisible()
  await visitor.getByLabel('Día del servicio').selectOption('0')
  await expect(visitor.getByText('06:30*', { exact: true })).toBeVisible()
  await visitor.keyboard.press('Escape')
  await expect(schedules).toBeFocused()
  await visitor.getByRole('button', { name: 'Seguir recorrido del bus' }).click()
  await expect(visitor.getByRole('region', { name: 'Posición simulada del bus' })).toBeVisible()
  await page.getByRole('button', { name: 'Configurar GPS' }).click()
  await dialog.getByLabel('Fuente de posición').selectOption('webhook')
  await dialog.getByLabel('Identificador del dispositivo').fill('bus-test')
  await dialog.getByRole('button', { name: 'Guardar cambios' }).click()
  await expect(dialog).toBeHidden()
  await expect(visitor.getByText('Esperando la primera posición GPS')).toBeVisible({ timeout: 20000 })
  const res = await page.request.post(base + '/api/gps/positions', {
    headers: { Authorization: 'Bearer ' + token },
    data: {
      deviceId: 'bus-test',
      latitude: -34.35624,
      longitude: -55.246,
      speedKmh: 22,
      timestamp: new Date().toISOString(),
    },
  })
  expect(res.ok()).toBeTruthy()
  await expect(visitor.getByRole('region', { name: 'Posición GPS del bus' })).toContainText('22 km/h', {
    timeout: 14000,
  })
  await visitor.close()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  await expect(page.getByLabel('Línea seleccionada')).toHaveValue(String(testLine.key))
  await expect(page.getByRole('button', { name: 'Seguimiento GPS' })).toBeInViewport({ ratio: 1 })
  await page.screenshot({ path: path.join(shots, '23-admin-movil.png') })
  await page.getByRole('button', { name: 'Nueva línea' }).click()
  await expect(dialog.locator('input[type=file]')).toHaveCount(3)
  expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy()
  await dialog.getByRole('button', { name: 'Cancelar' }).click()
  await page.getByRole('button', { name: 'Cerrar sesión' }).click()
  await expect(page.getByLabel('Contraseña')).toBeVisible()
  expect(errors).toEqual([])
})

test('el botón de horarios refleja las salidas de cada línea y los cambios del panel', async ({ page }) => {
  const login = await page.request.post(base + '/api/session', {
    headers: { 'X-STUL': 'admin' },
    data: { username: 'admin', password },
  })
  expect(login.ok()).toBeTruthy()
  const { csrf } = await login.json()
  const catalog = await (await page.request.get(base + '/api/admin/catalog')).json()
  let revision = catalog.revision
  async function change(resource: string, data?: object) {
    const response = await page.request.fetch(base + '/api/admin/' + resource, {
      method: data ? 'POST' : 'DELETE',
      data,
      headers: { 'X-CSRF-Token': csrf, 'If-Match': String(revision) },
    })
    expect(response.ok()).toBeTruthy()
    const result = await response.json()
    revision = result.revision
    return result.id
  }
  const route_id = await change('routes', {
    name: 'Ruta de horarios',
    geojson: await (await page.request.get(base + '/admin/recorrido-ejemplo.geojson')).json(),
  })
  const common = { route_id, color: '#36dec0', published: true }
  const first = await change('lines', { ...common, code: 'H1', name: 'Servicio de lunes' })
  const second = await change('lines', { ...common, code: 'H2', name: 'Servicio adicional' })
  await change('schedules', { line_id: first, days: [0], times: ['07:20', '09:45'] })
  await page.goto(base + '/')
  const button = page.getByRole('button', { name: 'Ver horarios', exact: true })
  const timetable = page.getByRole('dialog', { name: /Horarios de salida/ })
  const day = timetable.getByLabel('Día del servicio')
  await page.getByRole('button', { name: 'H1 Servicio de lunes' }).click()
  await expect(page.getByRole('heading', { name: 'Servicio de lunes' })).toBeVisible()
  await button.press('Enter')
  await day.selectOption('0')
  await expect(timetable.locator('time')).toHaveText(['07:20', '09:45'])
  await day.selectOption('1')
  await expect(timetable.getByText('Sin horarios publicados para este día.')).toBeVisible()
  await timetable.getByRole('button', { name: 'Cerrar horarios' }).click()
  await expect(button).toBeEnabled()
  await page.getByRole('button', { name: 'H2 Servicio adicional' }).click()
  await expect(button).toBeDisabled()
  await expect(button).toHaveAccessibleDescription('No disponibles')
  await expect(button).toHaveCSS('background-color', 'rgb(41, 43, 46)')
  await page.screenshot({ path: path.join(shots, '24-sin-horarios.png') })
  await page.getByRole('button', { name: 'Día', exact: true }).click()
  await expect(button).toHaveCSS('background-color', 'rgb(229, 230, 231)')
  await page.setViewportSize({ width: 390, height: 844 })
  const group = await change('schedules', { line_id: second, days: [5], times: ['11:15'] })
  await expect(button).toBeEnabled({ timeout: 25000 })
  await button.click()
  await day.selectOption('5')
  await expect(timetable.locator('time')).toHaveText(['11:15'])
  await expect(timetable).toBeInViewport({ ratio: 1 })
  await page.screenshot({ path: path.join(shots, '25-horarios-movil.png') })
  await change('schedules/' + group)
  await expect(timetable).toBeHidden({ timeout: 25000 })
  await expect(button).toBeDisabled()
  await page.getByRole('button', { name: 'H1 Servicio de lunes' }).click()
  await expect(button).toBeEnabled()
})
