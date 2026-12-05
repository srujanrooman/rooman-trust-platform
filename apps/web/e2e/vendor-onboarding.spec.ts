import { expect, test, type Page } from '@playwright/test'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// Needs the stack (`make up`); dev mails land in ./data/dev-mailbox (never sent anywhere).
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

const doc = (name: string, content: string) => ({
  name,
  mimeType: 'text/plain',
  buffer: Buffer.from(content),
})

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('SME onboards a vendor end to end with human review and approval', async ({ browser }) => {
  const stamp = Date.now()
  const adminEmail = `admin-${stamp}@example.com`
  const vendorEmail = `vendor-${stamp}@globex.example`
  const admin = await (await browser.newContext()).newPage()

  // SME admin registers an organization and signs in
  await admin.goto('/register')
  await admin.getByLabel('Organization name').fill(`E2E Procurement ${stamp}`)
  await admin.getByLabel('Your name').fill('Admin')
  await admin.getByLabel('Work email').fill(adminEmail)
  await admin.getByLabel(/Password/).fill(PASSWORD)
  await admin.getByRole('button', { name: 'Create organization' }).click()
  await expect(admin.getByRole('link', { name: 'sign in' })).toBeVisible()
  await signIn(admin, adminEmail)

  // Create the vendor and send the invitation
  await admin.getByRole('link', { name: 'Vendors' }).click()
  await admin.getByLabel('Legal name').fill('Globex Supplies Pvt Ltd')
  await admin.getByLabel('Contact name').fill('Vera')
  await admin.getByLabel('Contact email').fill(vendorEmail)
  await admin.getByLabel('Country (2-letter code)').fill('IN')
  await admin.getByRole('button', { name: 'Create vendor' }).click()
  await admin.getByRole('link', { name: 'Globex Supplies Pvt Ltd' }).click()
  await admin.getByRole('button', { name: /Send invitation/ }).click()
  await expect(admin.getByText('invited', { exact: true }).first()).toBeVisible()

  // Vendor accepts the invitation, completes the profile, uploads documents and submits
  const vendor = await (await browser.newContext()).newPage()
  await vendor.goto(`/accept-invitation?token=${tokenFromMailTo(vendorEmail)}`)
  await vendor.getByLabel('Your name').fill('Vera Vendor')
  await vendor.getByLabel(/Password/).fill(PASSWORD)
  await vendor.getByRole('button', { name: 'Accept invitation' }).click()
  await vendor.getByRole('link', { name: 'Vendors' }).click()
  await expect(vendor.getByRole('heading', { name: 'Globex Supplies Pvt Ltd' })).toBeVisible()
  await expect(vendor.getByRole('button', { name: 'Approve' })).toHaveCount(0)
  await vendor.getByLabel('Tax identifier').fill('29ABCDE1234F1Z5')
  await vendor.getByRole('button', { name: 'Save' }).click()

  const files: [string, string, string][] = [
    [
      'Business registration certificate',
      'reg.txt',
      'Certificate of Incorporation\nLegal name: Globex Supplies Pvt Ltd\nRegistrar of Companies',
    ],
    [
      'Tax registration certificate',
      'tax.txt',
      'Tax Registration Certificate\nGSTIN: 29ABCDE1234F1Z5\nLegal name: Globex Supplies Pvt Ltd\nValid until: 2099-12-31',
    ],
    [
      'Bank account proof (cancelled cheque / bank letter)',
      'bank.txt',
      'Bank letter\nAccount number 1234567890 IFSC HDFC0001234',
    ],
  ]
  for (const [label, name, content] of files) {
    await vendor.getByLabel('Document type').selectOption({ label })
    await vendor.getByLabel(/^File/).setInputFiles(doc(name, content))
    await expect(vendor.getByRole('cell', { name })).toBeVisible()
  }
  await vendor.getByRole('button', { name: 'Submit for review' }).click()
  await expect(vendor.getByText('submitted', { exact: true }).first()).toBeVisible()

  // Reviewer: start review, accept analysis suggestions, verify items, approve with a risk tier
  await admin.reload()
  await admin.getByRole('button', { name: 'Start review' }).click()
  await expect(admin.getByText('in_review', { exact: true }).first()).toBeVisible()
  await expect(admin.getByText(/not a language model/)).toBeVisible()
  const accepts = admin.getByRole('button', { name: 'Accept', exact: true })
  for (let count = await accepts.count(); count > 0; count = await accepts.count()) {
    await accepts.first().click()
    await expect(accepts).toHaveCount(count - 1)
  }
  for (const [label] of files) {
    const verifyBtn = admin.getByRole('button', { name: `Verify ${label}` })
    await verifyBtn.click()
    await expect(verifyBtn).toHaveCount(0)
  }
  await admin.getByLabel('Final risk tier').selectOption('low')
  await admin.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(admin.getByText('active', { exact: true }).first()).toBeVisible()
  await expect(admin.getByText(/Tax ID ending F1Z5/)).toBeVisible()
})
