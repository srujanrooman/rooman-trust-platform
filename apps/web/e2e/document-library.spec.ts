import { expect, test } from '@playwright/test'

test('live Document Library upload, search, versions, trash, restore, and extraction retry', async ({
  page,
}) => {
  test.setTimeout(120_000)
  const stamp = Date.now()
  const email = `document-e2e-${stamp}@example.com`
  const password = 'correct-horse-battery-42'

  await page.goto('/register')
  await page.getByLabel('Organization name').fill(`Document E2E ${stamp}`)
  await page.getByLabel('Your name').fill('Document Admin')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel(/Password/).fill(password)
  await page.getByRole('button', { name: 'Create organization' }).click()
  await expect(page.getByRole('link', { name: 'sign in' })).toBeVisible()

  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText(`Document E2E ${stamp}`)).toBeVisible()
  await page.goto('/documents')
  await expect(page.getByRole('heading', { name: 'Document Library' })).toBeVisible()

  await page.getByLabel('Upload file').setInputFiles({
    name: 'browser-live.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('browser verified first version'),
  })
  await expect(page.getByText('Upload complete.')).toBeVisible()
  await page.getByLabel('Search documents').fill('browser-live')
  await expect(page.getByRole('button', { name: 'browser-live.txt' })).toBeVisible()
  await page.getByRole('button', { name: 'browser-live.txt' }).click()
  await expect(page.getByText(/v1 ·/)).toBeVisible()
  await expect(page.getByText('Extraction:')).toBeVisible()

  await page.getByLabel('Upload new version').setInputFiles({
    name: 'browser-live.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('browser verified second version'),
  })
  await expect(page.getByText(/v2 ·/)).toBeVisible()
  await page.getByRole('button', { name: 'Restore version 1' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()

  await page.getByRole('button', { name: 'Move to trash' }).click()
  await expect(page.getByRole('button', { name: 'Restore from trash' })).toBeVisible()
  await page.getByLabel('Status').selectOption('trash')
  await page.getByRole('button', { name: 'browser-live.txt' }).click()
  await expect(page.getByRole('button', { name: 'Restore from trash' })).toBeVisible()
  await page.getByRole('button', { name: 'Restore from trash' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()

  await page.getByLabel('Status').selectOption('active')
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await page.getByLabel('Upload file').setInputFiles({
    name: 'image.png',
    mimeType: 'image/png',
    buffer: Buffer.from('89504e470d0a1a0a0000', 'hex'),
  })
  await expect(page.getByText('Upload complete.')).toBeVisible()
  await page.getByRole('button', { name: 'image.png' }).click()
  await expect(async () => {
    await page.getByRole('button', { name: 'Refresh extraction status' }).click()
    await expect(page.getByText('failed', { exact: true })).toBeVisible()
  }).toPass({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Retry extraction' }).click()
  await expect(page.getByText('Extraction retry requested.')).toBeVisible()
})
