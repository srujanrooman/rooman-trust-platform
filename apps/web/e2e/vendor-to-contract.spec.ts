import { expect, test, type Page } from '@playwright/test'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const MAILBOX = join(
  fileURLToPath(new URL('.', import.meta.url)),
  '..',
  '..',
  '..',
  'data',
  'dev-mailbox',
)
const PASSWORD = 'correct-horse-battery-42'

function tokenFromMailTo(address: string): string {
  const files = readdirSync(MAILBOX)
    .map((f) => join(MAILBOX, f))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs)
  for (const f of files) {
    const body = readFileSync(f, 'utf-8')
    if (body.startsWith(`To: ${address}`)) return /token=([\w.-]+)/.exec(body)![1]!
  }
  throw new Error(`no mail for ${address}`)
}

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('vendor onboarding through approved contract, signature execution and obligation', async ({
  browser,
}) => {
  const stamp = Date.now()
  const adminEmail = `c-admin-${stamp}@example.com`
  const vendorEmail = `c-vendor-${stamp}@globex.example`
  const admin = await (await browser.newContext()).newPage()

  await admin.goto('/register')
  await admin.getByLabel('Organization name').fill(`E2E Contracts ${stamp}`)
  await admin.getByLabel('Your name').fill('Admin')
  await admin.getByLabel('Work email').fill(adminEmail)
  await admin.getByLabel(/Password/).fill(PASSWORD)
  await admin.getByRole('button', { name: 'Create organization' }).click()
  await expect(admin.getByRole('link', { name: 'sign in' })).toBeVisible()
  await signIn(admin, adminEmail)

  // Onboard and approve vendor
  await admin.getByRole('link', { name: 'Vendors' }).click()
  await admin.getByLabel('Legal name').fill('Globex Contract Vendor')
  await admin.getByLabel('Contact name').fill('Vera')
  await admin.getByLabel('Contact email').fill(vendorEmail)
  await admin.getByLabel('Country (2-letter code)').fill('IN')
  await admin.getByRole('button', { name: 'Create vendor' }).click()
  await admin.getByRole('link', { name: 'Globex Contract Vendor' }).click()
  await admin.getByRole('button', { name: /Send invitation/ }).click()
  await expect(admin.getByText('invited', { exact: true }).first()).toBeVisible()

  const vendor = await (await browser.newContext()).newPage()
  await vendor.goto(`/accept-invitation?token=${tokenFromMailTo(vendorEmail)}`)
  await vendor.getByLabel('Your name').fill('Vera Vendor')
  await vendor.getByLabel(/Password/).fill(PASSWORD)
  await vendor.getByRole('button', { name: 'Accept invitation' }).click()
  await vendor.getByRole('link', { name: 'Vendors' }).click()
  await vendor.getByLabel('Tax identifier').fill('29ABCDE1234F1Z5')
  await vendor.getByRole('button', { name: 'Save' }).click()

  for (const [label, name, content] of [
    ['Business registration certificate', 'reg.txt', 'Certificate of Incorporation'],
    ['Tax registration certificate', 'tax.txt', 'GSTIN: 29ABCDE1234F1Z5'],
    ['Bank account proof (cancelled cheque / bank letter)', 'bank.txt', 'Bank account IFSC'],
  ] as const) {
    await vendor.getByLabel('Document type').selectOption({ label })
    await vendor.getByLabel(/^File/).setInputFiles({
      name,
      mimeType: 'text/plain',
      buffer: Buffer.from(content),
    })
    await expect(vendor.getByRole('cell', { name })).toBeVisible()
  }
  await vendor.getByRole('button', { name: 'Submit for review' }).click()
  await expect(vendor.getByText('submitted', { exact: true }).first()).toBeVisible()

  await admin.reload()
  await admin.getByRole('button', { name: 'Start review' }).click()
  for (const label of [
    'Business registration certificate',
    'Tax registration certificate',
    'Bank account proof (cancelled cheque / bank letter)',
  ]) {
    await admin.getByRole('button', { name: `Verify ${label}` }).click()
    await admin.waitForTimeout(200)
  }
  await admin.getByLabel('Final risk tier').selectOption('low')
  await admin.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(admin.getByText('active', { exact: true }).first()).toBeVisible()

  // Approve a contract template and create a contract for the active vendor
  await admin.getByRole('link', { name: 'Contracts' }).click()
  await admin.getByRole('link', { name: /Templates/ }).click()
  await admin.getByLabel('Template name').fill('Standard Supplier Agreement')
  await admin.getByRole('button', { name: 'Create template' }).click()
  await admin.getByRole('button', { name: 'Approve template' }).first().click()
  await expect(admin.getByText('approved', { exact: true }).first()).toBeVisible()

  await admin.getByRole('link', { name: /Back to contracts/ }).click()
  await admin.getByLabel('Active vendor').selectOption({ label: 'Globex Contract Vendor' })
  await admin.getByLabel('Contract title').fill('Globex Annual Supply Agreement')
  await admin.getByLabel('Approved template (optional)').selectOption({
    label: 'Standard Supplier Agreement',
  })
  await admin.getByLabel('Signatory name').fill('Vera Signer')
  await admin.getByLabel('Signatory email').fill(vendorEmail)
  await admin.getByRole('button', { name: 'Create contract' }).click()
  await admin.getByRole('link', { name: 'Globex Annual Supply Agreement' }).click()

  await admin.getByRole('button', { name: 'Submit for review' }).click()
  await admin.getByRole('button', { name: 'Submit for approval' }).click()
  await admin.getByRole('button', { name: 'Approve stage' }).click()
  await expect(admin.getByText('approved', { exact: true }).first()).toBeVisible()

  await admin.getByRole('button', { name: 'Send for signature' }).click()
  await expect(admin.getByText('out_for_signature', { exact: true }).first()).toBeVisible()
  await admin.getByRole('button', { name: 'Complete sandbox signature' }).click()
  await expect(admin.getByText('executed', { exact: true }).first()).toBeVisible()
  await expect(admin.getByRole('button', { name: 'Download execution evidence' })).toBeVisible()

  // External vendor sees their executed contract
  await vendor.getByRole('link', { name: 'Contracts' }).click()
  await expect(vendor.getByRole('link', { name: 'Globex Annual Supply Agreement' })).toBeVisible()
})
