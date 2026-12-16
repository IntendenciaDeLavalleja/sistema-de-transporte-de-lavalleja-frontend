import { randomUUID } from 'node:crypto'
import path from 'node:path'
import { test, expect } from '@playwright/test'

const base = 'https://localhost:18480'
const api = 'https://localhost:18482'
const mailbox = 'http://127.0.0.1:18483/api/v1'
const password = process.env.STUL_IDL_TEST_PASSWORD
test.skip(!password, 'Solo con el entorno IDL de prueba y el buzón efímero local.')
test.use({ ignoreHTTPSErrors: true })

test('dos orígenes, 2FA por SMTP, cuentas y publicación en MariaDB', async ({ page, request }) => {
  test.setTimeout(180000)
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('console', m => { if (/Content Security Policy/i.test(m.text())) errors.push(m.text()) })
  for (const route of ['/admin', '/admin/login', '/api/lines', '/auth/login', '/health/ready']) {
    expect((await request.get(base + route)).status()).toBe(404)
  }
  for (const path of ['/health', '/reports/summary.json', '/assets/city/manifest.json']) {
    expect((await request.get(base + path)).status()).toBe(200)
  }
  for (const path of ['/health/live', '/health/ready']) {
    expect((await request.get(api + path)).status()).toBe(200)
  }
  const headers = { Origin: base }
  const lines = await request.get(api + '/api/lines', { headers })
  expect(lines.status()).toBe(200)
  expect(lines.headers()['access-control-allow-origin']).toBe(base)
  expect(lines.headers()['access-control-allow-credentials']).toBeUndefined()
  expect((await request.get(api + '/api/session', { headers })).status()).toBe(403)
  expect((await request.get(api + '/api/lines', { headers: { Origin: 'https://another.example.org' } })).status()).toBe(403)
  const catalog = page.waitForResponse(api + '/api/lines')
  await page.goto(base)
  expect((await catalog).status()).toBe(200)
  const link = page.getByRole('link', { name: 'Administración' })
  await expect(link).toHaveAttribute('href', api + '/admin')
  await link.click()
  await expect(page).toHaveURL(api + '/admin/login')
  await page.getByLabel('Correo electrónico').fill('prueba@example.org')
  await page.getByLabel('Contraseña').fill(password!)
  const prompt = await page.locator('label[for=captcha]').innerText()
  const result = prompt.match(/\d+/g)!.reduce((sum, value) => sum + Number(value), 0)
  await page.getByLabel('¿Cuánto es').fill(String(result))
  await page.getByRole('button', { name: 'Ingresar al panel' }).click()
  await expect(page).toHaveURL(api + '/admin/2fa')
  expect((await page.request.get(api + '/api/admin/catalog')).status()).toBe(401)
  const inbox = (await (await request.get(mailbox + '/messages')).json()).messages
  const mail = await (await request.get(mailbox + '/message/' + inbox[0].ID)).json()
  const code = mail.Text.match(/\b\d{6}\b/)[0]
  await page.getByLabel('Código de verificación').fill(code)
  await page.getByRole('button', { name: 'Verificar código' }).click()
  await expect(page).toHaveURL(api + '/admin/dashboard')
  await page.getByRole('link', { name: 'Cuentas y permisos' }).click()
  await expect(page.getByRole('heading', { name: 'Cuentas y permisos' })).toBeVisible()
  const key = randomUUID().slice(0, 7)
  await page.getByLabel('Nombre', { exact: true }).fill('Operador ' + key)
  await page.getByLabel('Correo electrónico').fill('operador' + key + '@example.org')
  await page.getByLabel('Contraseña inicial').fill(randomUUID() + 'a1')
  await page.getByRole('button', { name: 'Crear cuenta' }).click()
  await expect(page.getByRole('status')).toHaveText('Cuenta creada.')
  const form = page.getByRole('form', { name: 'Operador ' + key })
  await form.getByLabel('Activa').uncheck()
  await form.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('status')).toContainText('Permisos actualizados')
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  await page.getByRole('link', { name: 'Actividad' }).click()
  await expect(page.getByText(/desactivada/).first()).toBeVisible()
  await page.setViewportSize({ width: 1366, height: 820 })
  await page.getByRole('link', { name: 'Volver al panel' }).click()
  await page.getByRole('button', { name: 'Nueva línea' }).click()
  for (const name of ['recorrido', 'paradas', 'horarios']) {
    const sample = await page.request.get(api + '/admin/' + name + '-ejemplo.geojson')
    expect(sample.status()).toBe(200)
    expect((await sample.json()).type).toBe('FeatureCollection')
  }
  const modal = page.getByRole('dialog')
  await modal.getByLabel('Código').fill(key)
  await modal.getByLabel('Nombre público').fill('Línea IDL ' + key)
  for (const item of ['Recorrido', 'Paradas', 'Horarios']) {
    await modal.getByLabel(item, { exact: true }).setInputFiles(path.resolve('tests/fixtures', item.toLowerCase() + '-ejemplo.geojson'))
  }
  const created = page.waitForResponse(api + '/api/admin/lines')
  await modal.getByRole('button', { name: 'Crear borrador' }).click()
  const saved = await created
  expect(saved.status(), (await saved.text()).slice(0, 140)).toBe(200)
  const { id, revision } = await saved.json()
  expect(id).toBeGreaterThan(0)
  const session = await (await page.request.get(api + '/api/session')).json()
  const all = await (await page.request.get(api + '/api/admin/catalog')).json()
  const item = all.lines.find((line: { id: number }) => line.id === id)
  expect(item.matches).toHaveLength(2)
  const publish = await page.request.put(api + '/api/admin/lines/' + id, {
    data: { ...item, published: true }, headers: { 'X-CSRF-Token': session.csrf, 'If-Match': String(revision) },
  })
  expect(publish.status()).toBe(200)
  for (const part of ['route', 'position']) {
    expect((await request.get(api + '/api/lines/' + id + '/' + part, { headers })).status()).toBe(200)
  }
  await page.getByRole('button', { name: 'Cerrar sesión' }).click()
  await expect(page).toHaveURL(api + '/admin/login')
  await page.getByRole('link', { name: 'Volver al mapa' }).click()
  await expect(page).toHaveURL(base + '/')
  await expect(page.getByRole('button', { name: new RegExp('Línea IDL ' + key) })).toBeVisible()
  await page.getByRole('button', { name: new RegExp('Línea IDL ' + key) }).click()
  await expect(page.locator('.map-stop-marker')).toHaveCount(2)
  await page.getByRole('button', { name: 'Ver horarios' }).click()
  await expect(page.getByRole('dialog', { name: /Horarios de salida/ })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Vista a nivel de calle' }).click()
  await expect(page.locator('main.viewer')).toHaveAttribute('data-camera', 'street')
  await expect(page.getByRole('region', { name: 'Posición simulada del bus' })).toBeVisible()
  expect(errors).toEqual([])
})
