import { test, expect } from '@playwright/test'
import path from 'node:path'

test('nombres reales: carga, capas, cámara y móvil sin superposiciones', async ({ page }) => {
 const errors: string[] = []
 page.on('pageerror', error => errors.push(error.message))
 page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
 const city = await (await page.request.get('/assets/city/manifest.json')).json()
 const streets = await (await page.request.get('/assets/city/' + city.street_names.url)).json()
 const actualNames = new Set(streets.labels.map((item: { name: string }) => item.name))
 expect(streets.street_count).toBeGreaterThan(200)
 expect(actualNames.has('18 de Julio')).toBe(true)
 await page.goto('/')
 const layer = page.getByRole('group', { name: 'Nombres de calles', exact: true })
 const visibleNames = layer.locator('.street-label:visible')
 await expect(layer).toHaveAttribute('data-state', 'ready')
 await expect.poll(() => visibleNames.count()).toBeGreaterThan(5)
 const verify = async () => {
  const labels = await visibleNames.evaluateAll(nodes => nodes.map(node => {
   const rect = node.getBoundingClientRect()
   return { name: (node as HTMLElement).dataset.streetName, text: node.textContent,
    left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom }
  }))
  for (let i = 0; i < labels.length; i++) {
   expect(actualNames.has(labels[i].name)).toBe(true)
   expect(labels[i].text?.length).toBeGreaterThan(0)
   for (let j = i + 1; j < labels.length; j++) {
    const a = labels[i], b = labels[j]
    expect(a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top).toBe(false)
   }
  }
 }
 await expect(page.getByRole('status')).toContainText('Modelo listo')
 await page.waitForTimeout(1000)
 await verify()
 await page.screenshot({ path: path.resolve('reports/screenshots/09-nombres-calles.png') })
 await page.getByRole('button', { name: 'Capas', exact: true }).click()
 const toggle = page.getByRole('checkbox', { name: 'Nombres de calles', exact: true })
 await toggle.uncheck(); await expect(layer).toBeHidden()
 await toggle.check(); await expect(layer).toBeVisible()
 await expect.poll(() => visibleNames.count()).toBeGreaterThan(5)
 await page.getByRole('button', { name: 'Cerrar panel', exact: true }).click()
 await page.getByRole('button', { name: 'Vista superior', exact: true }).click()
 await page.waitForTimeout(1500); await verify()
 await page.screenshot({ path: path.resolve('reports/screenshots/10-calles-superior.png') })
 await page.getByRole('button', { name: 'Rotar a la derecha', exact: true }).click()
 await page.waitForTimeout(1500); await verify()
 await page.setViewportSize({ width: 390, height: 844 })
 await page.getByRole('button', { name: 'Acercar', exact: true }).click()
 await page.getByRole('button', { name: 'Acercar', exact: true }).click()
 await expect.poll(() => visibleNames.count()).toBeGreaterThan(0)
 await page.waitForTimeout(1500); await verify()
 await page.screenshot({ path: path.resolve('reports/screenshots/11-calles-movil.png') })
 expect(errors).toEqual([])
})
