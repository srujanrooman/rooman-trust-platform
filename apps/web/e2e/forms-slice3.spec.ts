import { expect, test } from '@playwright/test'

test('Forms Slice 3: RTL language toggle preserves answers, timer, quiz result & portal admin UI', async ({
  page,
}) => {
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname

    if (path === '/api/v1/auth/refresh') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          access_token: 'e2e-token',
          expires_in: 900,
          tenant_id: 't1',
          organizations: [],
        }),
      })
    }
    if (path === '/api/v1/auth/me') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          user: { id: 'u1', email: 'admin@acme.test', display_name: 'Admin', email_verified: true },
          tenant: { id: 't1', name: 'Acme', slug: 'acme' },
          roles: ['tenant_admin'],
          permissions: ['form.build', 'form.read', 'form.submit', 'form.review'],
          is_platform_admin: false,
        }),
      })
    }
    if (path === '/api/v1/public/forms/t1.pubtok' && req.method() === 'GET') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          form_id: 'f-quiz-1',
          title: 'Security Quiz',
          description: 'Timed assessment',
          version_id: 'v1',
          version_no: 1,
          embed_enabled: true,
          thank_you_message: 'Completed!',
          i18n: {
            default_language: 'en',
            supported_languages: ['en', 'ar'],
            rtl_languages: ['ar'],
            translations: {
              ar: { title: 'اختبار الأمان', description: 'تقييم موقوت' },
            },
          },
          timer: { enabled: true, time_limit_minutes: 10 },
          quiz: { enabled: true, show_results_to_respondent: true },
          schema: {
            sections: [
              {
                key: 'sec_1',
                title: 'Questions',
                fields: [
                  { key: 'answer1', label: 'Primary Control', type: 'text', required: true },
                ],
              },
            ],
          },
        }),
      })
    }
    if (path === '/api/v1/public/forms/t1.pubtok/submissions' && req.method() === 'POST') {
      return route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({
          submission_id: 'sub-quiz-1',
          status: 'submitted',
          thank_you_message: 'Completed!',
          quiz_result: { score: 10, max_score: 10, percentage: 100, passed: true },
        }),
      })
    }
    if (path === '/api/v1/forms-portal' && req.method() === 'GET') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          portal: {
            id: 'p1',
            tenant_id: 't1',
            portal_slug: 'acme-portal',
            brand_name: 'Acme Portal',
            logo_url: null,
            primary_color: '#2D7A3E',
            accent_color: '#1E3A5F',
            custom_domain: 'forms.acme.example',
            verification_token: 'tok123',
            verification_record_name: '_rooman-verify.forms.acme.example',
            verification_record_value: 'rooman-verify=tok123',
            dns_verified: false,
            tls_status: 'pending_dns',
            verified_at: null,
            published: true,
            updated_at: '2026-12-07T00:00:00Z',
          },
        }),
      })
    }
    if (path === '/api/v1/integrations/api-keys') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ items: [] }),
      })
    }
    if (path === '/api/v1/integrations/webhooks') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ items: [] }),
      })
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  })

  await page.goto('/f/t1.pubtok')
  await expect(page.getByText(/Time left:/)).toBeVisible()
  await page.locator('input[type="text"]').first().fill('TLS 1.3')

  // Switch to Arabic (RTL) and verify answer is preserved
  await page.getByLabel('Form language').selectOption('ar')
  await expect(page.getByRole('heading', { name: 'اختبار الأمان' })).toBeVisible()
  await expect(page.locator('div[dir="rtl"]')).toBeVisible()
  await expect(page.locator('input[type="text"]').first()).toHaveValue('TLS 1.3')

  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByText(/Quiz Score: 10 \/ 10 \(100%\) — Passed/)).toBeVisible()

  // Visit Portal & API Keys admin UI
  await page.goto('/forms/portal')
  await expect(
    page.getByRole('heading', { name: 'Forms Portal, Integrations & API Keys' }),
  ).toBeVisible()
  await expect(page.getByText('pending_dns')).toBeVisible()
  await expect(page.getByText('rooman-verify=tok123')).toBeVisible()
})
