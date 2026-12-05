import { expect, test, type Page } from '@playwright/test'

const PASSWORD = 'correct-horse-battery-42'

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('navigation', { name: 'Primary' })).toBeVisible()
}

test.describe('Privacy & Compliance live E2E', () => {
  test('tenant_admin navigates all 7 routes and completes full DSAR lifecycle against live backend', async ({
    page,
  }) => {
    const stamp = Date.now()
    const email = `e2e-privacy-adm-${stamp}@example.com`

    page.on('dialog', (dialog) => void dialog.accept())

    // Register & sign in as tenant_admin
    await page.goto('/register')
    await page.getByLabel('Organization name').fill(`Privacy E2E Org ${stamp}`)
    await page.getByLabel('Your name').fill('Privacy Admin')
    await page.getByLabel('Work email').fill(email)
    await page.getByLabel(/Password/).fill(PASSWORD)
    await page.getByRole('button', { name: 'Create organization' }).click()
    await expect(page.getByRole('link', { name: 'sign in' })).toBeVisible()

    await signIn(page, email)

    // 1. Compliance nav & all primary sub-routes
    await page.getByRole('link', { name: 'Compliance' }).click()
    await expect(page).toHaveURL(/\/compliance$/)
    await expect(page.getByRole('note')).toHaveText(/Governance tracking only/i)

    for (const [linkName, urlPattern] of [
      ['Controls & Evidence', /\/compliance\/controls$/],
      ['Legal Holds', /\/compliance\/holds$/],
      ['Retention & Assessments', /\/compliance\/retention$/],
      ['Processing Inventory', /\/compliance\/inventory$/],
      ['DSARs', /\/compliance$/],
    ] as const) {
      await page
        .getByRole('navigation', { name: 'Compliance sections' })
        .getByRole('link', { name: linkName })
        .click()
      await expect(page).toHaveURL(urlPattern)
    }

    // 2. DSAR creation + lifecycle (verify-identity -> start -> upload attestation -> complete -> close)
    const reqNum = `DSAR-E2E-${stamp}`
    await page.getByLabel('Request Number').fill(reqNum)
    await page.getByLabel('Subject Reference').fill(`subject:e2e-${stamp}`)
    await page.getByRole('button', { name: 'Create DSAR' }).click()
    await expect(page.getByRole('status')).toContainText(`Created DSAR ${reqNum}.`)

    await page.getByRole('link', { name: 'Open' }).first().click()
    await expect(page).toHaveURL(/\/compliance\/requests\/.+/)

    await page.getByRole('button', { name: 'Verify Identity' }).click()
    await expect(page.getByRole('status')).toContainText('Identity verified.')

    await page.getByRole('button', { name: 'Start Processing' }).click()
    await expect(page.getByRole('status')).toContainText('DSAR moved to in_progress.')

    // Register DSAR evidence (system_attestation)
    await page.getByLabel('Evidence Title').fill('E2E DSAR Export Attestation')
    await page.getByLabel('Evidence Type').selectOption('system_attestation')
    await page.getByRole('button', { name: 'Register Evidence' }).click()
    await expect(page.getByText(/Registered evidence "E2E DSAR Export Attestation"/)).toBeVisible()

    const evRefText = await page
      .locator('div.font-mono', { hasText: /^evidence:/ })
      .first()
      .innerText()
    await page.getByLabel('Fulfilment Evidence Ref').fill(evRefText.trim())
    await page.getByRole('button', { name: 'Complete DSAR' }).click()
    await expect(page.getByText('DSAR marked fulfilled.')).toBeVisible()

    await page.getByRole('button', { name: 'Close DSAR' }).click()
    await expect(page.getByText('DSAR closed (fulfilled).')).toBeVisible()
  })

  test('compliance_officer, auditor, external_vendor, and cross-tenant isolation against live backend', async ({
    page,
  }) => {
    const coEmail = process.env.E2E_CO_EMAIL
    const auditorEmail = process.env.E2E_AUDITOR_EMAIL
    const extEmail = process.env.E2E_EXT_EMAIL
    const coBEmail = process.env.E2E_CO_B_EMAIL
    test.skip(
      !coEmail || !auditorEmail || !extEmail || !coBEmail,
      'Multi-role E2E env vars (E2E_CO_EMAIL, E2E_AUDITOR_EMAIL, E2E_EXT_EMAIL, E2E_CO_B_EMAIL) not provided',
    )

    page.on('dialog', (dialog) => void dialog.accept())
    const stamp = Date.now()

    // 1. compliance_officer (Tenant A): Controls + multipart PDF upload + verify + Legal Hold + Retention + RoPA
    await signIn(page, coEmail!)
    await page.goto('/compliance/controls')
    await page.getByLabel('Control Code').fill(`CTRL-E2E-${stamp}`)
    await page.getByLabel('Title').fill('E2E Access Control')
    await page.getByLabel('Description').fill('E2E RBAC verification')
    await page.getByRole('button', { name: 'Create Control' }).click()
    await expect(page.getByRole('status')).toContainText(`Created control CTRL-E2E-${stamp}.`)

    await page.getByRole('link', { name: 'Open & Evidence' }).first().click()
    await expect(page).toHaveURL(/\/compliance\/controls\/.+/)
    const controlUrl = page.url()

    // Clean multipart PDF upload + human-only verify
    await page.getByLabel('Evidence Title').fill('E2E Clean PDF')
    await page.getByLabel('Evidence File').setInputFiles({
      name: 'policy.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF'),
    })
    await page.getByRole('button', { name: 'Register Evidence' }).click()
    await expect(page.getByRole('status')).toContainText(
      'Registered evidence "E2E Clean PDF" (clean).',
    )

    await page.getByRole('button', { name: 'Verify' }).first().click()
    await expect(page.getByRole('status')).toContainText('Verified evidence "E2E Clean PDF".')

    // Legal hold place & release
    await page.goto('/compliance/holds')
    await page.getByLabel('Hold Code').fill(`LH-E2E-${stamp}`)
    await page.getByLabel('Reason', { exact: true }).fill('E2E litigation hold')
    await page.getByRole('button', { name: 'Place Legal Hold' }).click()
    await expect(page.getByRole('status')).toContainText(`Placed legal hold LH-E2E-${stamp}.`)

    await page.getByLabel(`Release reason for LH-E2E-${stamp}`).fill('E2E settled')
    await page.getByRole('button', { name: 'Release' }).first().click()
    await expect(page.getByRole('status')).toContainText(`Released legal hold LH-E2E-${stamp}.`)

    // Retention rule create, activate & dry-run deletion assessment
    await page.goto('/compliance/retention')
    await page.getByLabel('Rule Key').fill(`RET-E2E-${stamp}`)
    await page.getByRole('button', { name: 'Create Retention Rule' }).click()
    await expect(page.getByRole('status')).toContainText(
      `Created draft retention rule RET-E2E-${stamp} v1.`,
    )
    await page.getByRole('button', { name: 'Activate' }).first().click()
    await expect(page.getByRole('status')).toContainText(`Activated rule RET-E2E-${stamp} v1.`)

    await page.getByRole('button', { name: 'Run Dry-Run Assessment' }).click()
    await expect(page.getByRole('status')).toContainText('Created dry-run deletion assessment')

    // Processing inventory create & activate
    await page.goto('/compliance/inventory')
    await page.getByLabel('Record Key').fill(`ROPA-E2E-${stamp}`)
    await page.getByLabel('Name').fill('E2E Vendor Processing')
    await page.getByLabel('Purpose').fill('Onboarding')
    await page.getByLabel('Owner Department').fill('Security')
    await page.getByRole('button', { name: 'Create Processing Record' }).click()
    await expect(page.getByRole('status')).toContainText(
      `Created processing record ROPA-E2E-${stamp}.`,
    )
    await page.getByRole('button', { name: 'Activate' }).first().click()
    await expect(page.getByRole('status')).toContainText(`Updated ROPA-E2E-${stamp} to active.`)

    await page.getByRole('button', { name: 'Sign out' }).click()

    // 2. auditor (Tenant A): read-only across all compliance routes
    await signIn(page, auditorEmail!)
    for (const [route, absentBtn] of [
      ['/compliance', 'Create DSAR'],
      ['/compliance/controls', 'Create Control'],
      ['/compliance/holds', 'Place Legal Hold'],
      ['/compliance/retention', 'Create Retention Rule'],
      ['/compliance/inventory', 'Create Processing Record'],
    ] as const) {
      await page.goto(route)
      await expect(page.getByRole('note')).toHaveText(/Governance tracking only/i)
      await expect(page.getByRole('button', { name: absentBtn })).toHaveCount(0)
    }
    await page.getByRole('button', { name: 'Sign out' }).click()

    // 3. external_vendor (Tenant A): hidden nav & denied direct access
    await signIn(page, extEmail!)
    await expect(page.getByRole('link', { name: 'Compliance' })).toHaveCount(0)
    await page.goto('/compliance')
    await expect(page.getByRole('alert')).toContainText(
      /do not have permission to access Privacy & Compliance/i,
    )
    await page.getByRole('button', { name: 'Sign out' }).click()

    // 4. Cross-tenant isolation: Tenant B compliance_officer gets 404 / not found on Tenant A control
    await signIn(page, coBEmail!)
    await page.goto(controlUrl)
    await expect(page.getByRole('alert')).toBeVisible()
  })
})
