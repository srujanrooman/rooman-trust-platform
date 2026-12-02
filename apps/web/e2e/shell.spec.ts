import { expect, test } from '@playwright/test'

test('application shell loads and reaches the API', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('navigation', { name: 'Primary' })).toBeVisible()
  await expect(page.getByText(/rooman-trust-api v/)).toBeVisible()
})
