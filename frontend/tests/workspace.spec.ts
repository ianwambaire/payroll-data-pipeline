import { expect, test } from '@playwright/test'

test('live search narrows 5,000 rows while typing and clears on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page.getByText('5000 records', { exact: true })).toBeVisible()
  const search = page.getByRole('textbox', { name: 'Search payroll records' })
  await search.pressSequentially('Employee 5000')
  await expect(page.getByText('Showing 1–1 of 1 records')).toBeVisible()
  await expect(page.getByText('Employee 5000', { exact: true })).toBeVisible()
  await expect(search).toBeFocused()
  await page.getByRole('button', { name: 'Clear search' }).click()
  await expect(page.getByText('Showing 1–12 of 5000 records')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})

for (const section of ['totals', 'records']) {
  test(`Suspense and independent retry for ${section}`, async ({ page }) => {
    let release!: () => void
    const gate = new Promise<void>(resolve => { release = resolve })
    await page.route('**/api/payroll-' + section, async route => {
      await gate
      await route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    }, { times: 1 })
    await page.goto('/')
    await expect(page.getByLabel(section === 'totals' ? 'Loading totals' : 'Loading payroll records')).toBeVisible()
    const healthy = page.getByText(section === 'totals' ? '5000 records' : 'Total PAYE', { exact: true })
    await expect(healthy).toBeVisible()
    release()
    const retry = page.getByRole('button', { name: 'Retry ' + section })
    await expect(retry).toBeVisible()
    if (section === 'totals') {
      await page.getByRole('textbox', { name: 'Search payroll records' }).fill('Employee 5000')
      await expect(page.getByText('Employee 5000', { exact: true })).toBeVisible()
    }
    await retry.click()
    await expect(page.getByText('Total PAYE', { exact: true })).toBeVisible()
    await expect(page.getByText('5000 records', { exact: true })).toBeVisible()
  })
}

test('keyboard palette opens through a portal and runs a command', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('5000 records', { exact: true })).toBeVisible()
  await page.keyboard.press('Control+k')
  const input = page.getByRole('combobox', { name: 'Search commands' })
  await expect(input).toBeFocused()
  await expect(page.locator('body > dialog')).toBeVisible()
  await input.fill('show')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: 'Needs review', exact: true, pressed: true })).toBeVisible()
  await page.keyboard.press('Meta+k')
  await input.fill('create')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog', { name: 'Add payroll record' })).toBeVisible()
})

test('optimistic duplicate appears before the API rejects it, then rolls back', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Add record' }).click()
  for (const [field, value] of Object.entries({
    'Full name': 'Duplicate payroll', 'Employee ID': 'E1', Department: 'IT',
    'KRA PIN': 'A000000001B', 'Gross salary (KES)': '30000', 'Pay period': '2026-01',
  })) await page.getByRole('dialog').getByLabel(field).fill(value)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/payroll-records', async route => {
    await gate
    await route.continue()
  }, { times: 1 })
  await page.getByRole('button', { name: 'Create record' }).click()
  await expect(page.getByText('Duplicate payroll', { exact: true })).toBeVisible()
  release()
  await expect(page.getByRole('alert')).toContainText('rolled back')
  await expect(page.getByText('Duplicate payroll', { exact: true })).toHaveCount(0)
})

test('five edits can be undone and redone, including a recoverable deletion', async ({ page }) => {
  await page.goto('/')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const view = button('View Employee 0001, 2026-01')
  const undo = button('Undo last change')
  const redo = button('Redo last change')
  const url = '/api/payroll-records/1'
  async function checkSalary(salary: number) {
    await expect(page.getByRole('row').filter({ hasText: 'Employee 0001' })).toContainText(salary.toLocaleString('en-US') + '.00')
    expect((await (await page.request.get(url)).json()).gross_salary).toBe(String(salary))
  }
  for (let i = 1; i <= 6; i++) {
    await view.click()
    await button('Edit record').click()
    await page.getByLabel('Gross salary (KES)').fill(String(40000 + i))
    await button('Save changes').click()
    await expect(page.getByText('Payroll record updated.')).toBeVisible()
    await checkSalary(40000 + i)
  }
  for (let i = 5; i >= 1; i--) {
    await undo.click()
    await checkSalary(40000 + i)
  }
  await expect(undo).toBeDisabled()
  for (let i = 2; i <= 6; i++) {
    await redo.click()
    await checkSalary(40000 + i)
  }
  await view.click()
  await button('Delete').click()
  await button('Delete record').click()
  await expect(page.getByText('Payroll record deleted.')).toBeVisible()
  expect((await page.request.get(url)).status()).toBe(404)
  await page.route('**/restore', route => route.fulfill({ status: 503 }), { times: 1 })
  await undo.click()
  await expect(page.getByRole('alert')).toContainText('rolled back')
  await expect(undo).toBeEnabled()
  await undo.click()
  await checkSalary(40006)
  await redo.click()
  await expect(page.getByText('Change redone.')).toBeVisible()
  expect((await page.request.get(url)).status()).toBe(404)
})
