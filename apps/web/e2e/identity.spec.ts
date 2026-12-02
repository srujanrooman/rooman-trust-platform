import { expect, test } from '@playwright/test'

// Needs the full stack (`make up`, `make migrate`). Uses a unique account per run.
test('register an organization, sign in, see the team and sign out', async ({ page }) => {
  const stamp = Date.now()
  const email = `e2e-${stamp}@example.com`
  const password = 'correct-horse-battery-42'

  await page.goto('/register')
  await page.getByLabel('Organization name').fill(`E2E Org ${stamp}`)
  await page.getByLabel('Your name').fill('E2E Admin')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel(/Password/).fill(password)
  await page.getByRole('button', { name: 'Create organization' }).click()
  await expect(page.getByRole('link', { name: 'sign in' })).toBeVisible()

  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText(`E2E Org ${stamp}`)).toBeVisible()

  await page.getByRole('link', { name: 'Team' }).click()
  await expect(page.getByRole('cell', { name: email })).toBeVisible()

  // A page reload restores the session from the httpOnly refresh cookie (no token in storage).
  await page.reload()
  await expect(page.getByText(`E2E Org ${stamp}`)).toBeVisible()
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))
  expect(stored).not.toMatch(/eyJ/)

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: /Sign in to Rooman Trust/ })).toBeVisible()
})
