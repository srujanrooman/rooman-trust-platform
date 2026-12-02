import { expect, test } from '@playwright/test'

test('anonymous visitors are sent to sign-in and cannot see the application shell', async ({
  page,
}) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: /Sign in to Rooman Trust/ })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Primary' })).toHaveCount(0)
})
