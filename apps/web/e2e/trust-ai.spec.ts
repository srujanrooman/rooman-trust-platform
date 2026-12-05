import { expect, test, type Page, type Route } from '@playwright/test'

const jsonRoute = (route: Route, body: unknown, status = 200) =>
  route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })

async function installTrustAiMocks(
  page: Page,
  options?: { stale?: boolean; conflictOnReview?: boolean },
) {
  let routingPolicy: 'private_only' | 'cloud_allowed' = 'private_only'
  let jobStatus = 'queued'
  let reviewStatus = 'pending'
  let applyStatus = 'not_applicable'
  const reviews: Record<string, unknown>[] = []
  const counters = { resultGets: 0, queueGets: 0 }

  await page.route('**/api/v1/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const method = req.method()

    if (path === '/api/v1/auth/refresh') {
      return jsonRoute(route, {
        access_token: 'e2e-ai-tok',
        expires_in: 900,
        tenant_id: 't1',
        organizations: [{ tenant_id: 't1', name: 'Acme', slug: 'acme' }],
      })
    }
    if (path === '/api/v1/auth/me') {
      return jsonRoute(route, {
        user: {
          id: 'u1',
          email: 'ai.reviewer@acme.test',
          display_name: 'AI Reviewer',
          email_verified: true,
        },
        tenant: { id: 't1', name: 'Acme', slug: 'acme' },
        roles: ['tenant_admin'],
        permissions: ['ai.job.read', 'ai.job.create', 'ai.result.review', 'tenant.admin'],
        is_platform_admin: false,
      })
    }
    if (path === '/api/v1/meta') {
      return jsonRoute(route, {
        service: 'rooman-trust-api',
        version: '0.1.0',
        environment: 'test',
      })
    }
    if (path === '/api/v1/ai/usage') {
      return jsonRoute(route, {
        period_key: '2026-12',
        jobs_reserved: 4,
        tokens_reserved: 9500,
        jobs_limit: 500,
        tokens_limit: 2000000,
      })
    }
    if (path === '/api/v1/ai/jobs' && method === 'GET') {
      return jsonRoute(route, {
        items: [
          {
            id: 'job-1',
            task_key: 'contract_summary',
            task_version: 1,
            subject_module: 'contracts',
            subject_kind: 'contract',
            subject_id: 'c-1',
            source_document_ids: ['d-1'],
            requested_by: 'u1',
            routing_policy: routingPolicy,
            status: jobStatus,
            error_code: null,
            created_at: '2026-12-04T09:00:00Z',
            completed_at: null,
          },
        ],
      })
    }
    if (path === '/api/v1/ai/jobs/job-1/cancel' && method === 'POST') {
      jobStatus = 'cancelled'
      return jsonRoute(route, {
        id: 'job-1',
        task_key: 'contract_summary',
        task_version: 1,
        subject_module: 'contracts',
        subject_kind: 'contract',
        subject_id: 'c-1',
        source_document_ids: ['d-1'],
        requested_by: 'u1',
        routing_policy: routingPolicy,
        status: 'cancelled',
        error_code: null,
        created_at: '2026-12-04T09:00:00Z',
        completed_at: '2026-12-04T09:05:00Z',
      })
    }
    if (path === '/api/v1/ai/review-queue' && method === 'GET') {
      counters.queueGets += 1
      const items =
        reviewStatus === 'pending' || url.searchParams.get('human_review_status') === 'all'
          ? [
              {
                result_id: 'res-1',
                job_id: 'job-2',
                task_key: 'contract_clause_identification',
                subject_module: 'contracts',
                subject_kind: 'contract',
                subject_id: 'c-2',
                validation_status: 'valid',
                human_review_status: reviewStatus,
                apply_status: applyStatus,
                apply_supported: true,
                confidence: 0.91,
                finding_count: 2,
                citation_count: 1,
                source_document_ids: ['d-2'],
                created_at: '2026-12-04T08:00:00Z',
                applied_at: null,
              },
            ]
          : []
      return jsonRoute(route, {
        items,
        total: items.length,
        limit: 25,
        offset: 0,
        summary: { by_module: { contracts: items.length }, by_review_status: {} },
      })
    }
    if (path === '/api/v1/ai/results/res-1' && method === 'GET') {
      counters.resultGets += 1
      return jsonRoute(route, {
        result_id: 'res-1',
        job_id: 'job-2',
        task_key: 'contract_clause_identification',
        subject_module: 'contracts',
        subject_kind: 'contract',
        subject_id: 'c-2',
        validation_status: 'valid',
        human_review_status: reviewStatus,
        apply_status: applyStatus,
        apply_supported: true,
        confidence: 0.91,
        confidence_advisory_note:
          'Model confidence is an advisory signal only, not a calibrated probability.',
        summary: null,
        findings: [
          {
            kind: 'identified_clause',
            clause_type: 'indemnity',
            title: 'Mutual Indemnity',
            body: 'Indemnity body',
            detail: 'Mutual indemnity',
            evidence: 'Sec 9',
          },
          {
            kind: 'identified_clause',
            clause_type: 'termination',
            title: 'Termination Notice',
            body: '30 days notice',
            detail: 'Notice period',
            evidence: 'Sec 12',
          },
        ],
        citations: [{ source_document_id: 'd-2', page_no: 12, chunk_id: 'ch-12' }],
        provenance: {
          provider_id: 'private-runtime',
          model_id: 'private-default',
          model_version: 'private-v1',
          prompt_template_id: 'tpl-1',
          prompt_template_version: 1,
          prompt_body_hash: 'hash-1',
          routing_decision: 'tenant_private_only',
          redactions: {},
        },
        reviews,
        created_at: '2026-12-04T08:00:00Z',
        applied_at: null,
        is_stale: Boolean(options?.stale),
        stale_reason: options?.stale ? 'Contract version changed since analysis.' : null,
      })
    }
    if (path === '/api/v1/ai/results/res-1/review' && method === 'POST') {
      if (options?.conflictOnReview) {
        return jsonRoute(route, { title: 'Conflict', detail: 'ai result already reviewed' }, 409)
      }
      const body = req.postDataJSON() as {
        decision: string
        apply_to_record?: boolean
        finding_index?: number
      }
      reviewStatus = body.decision
      applyStatus = body.apply_to_record ? 'applied' : 'not_applicable'
      reviews.push({
        id: 'rev-1',
        reviewer_id: 'u1',
        decision: body.decision,
        edited_output: null,
        reason: null,
        reviewed_at: '2026-12-04T09:10:00Z',
      })
      return jsonRoute(route, {
        result_id: 'res-1',
        job_id: 'job-2',
        human_review_status: reviewStatus,
        apply_status: applyStatus,
        selected_finding_index: body.finding_index,
      })
    }
    if (path === '/api/v1/tenants/current' && method === 'GET') {
      return jsonRoute(route, {
        id: 't1',
        name: 'Acme',
        slug: 'acme',
        status: 'active',
        vendor_four_eyes: false,
        contract_four_eyes: false,
        contract_approval_threshold: 0,
        ai_routing_policy: routingPolicy,
      })
    }
    if (path === '/api/v1/tenants/current/settings' && method === 'PUT') {
      const body = req.postDataJSON() as { ai_routing_policy: 'private_only' | 'cloud_allowed' }
      routingPolicy = body.ai_routing_policy
      return jsonRoute(route, {
        id: 't1',
        name: 'Acme',
        slug: 'acme',
        status: 'active',
        vendor_four_eyes: false,
        contract_four_eyes: false,
        contract_approval_threshold: 0,
        ai_routing_policy: routingPolicy,
      })
    }
    return jsonRoute(route, { title: 'Unhandled' }, 404)
  })
  return counters
}

test('Trust AI overview, queue, result review/apply, and routing settings workflow', async ({
  page,
}) => {
  await installTrustAiMocks(page)
  await page.goto('/')

  await page.getByRole('link', { name: 'Trust AI' }).click()
  await expect(page.getByRole('heading', { name: 'Trust AI' })).toBeVisible()
  await expect(page.getByText('4 / 500')).toBeVisible()

  // Cancel queued job
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByRole('status')).toContainText('cancelled')

  // Open Review Queue and inspect result
  await page.getByRole('link', { name: 'Review Queue', exact: true }).click()
  await expect(page.getByText('Total matching: 1')).toBeVisible()
  await page.getByRole('link', { name: 'Inspect' }).click()

  await expect(page.getByText('Mutual Indemnity', { exact: true })).toBeVisible()
  await page.getByLabel('Selected Clause Finding').selectOption('1')
  await page.getByLabel(/Apply accepted output to owning record/i).check()
  await page.getByRole('button', { name: 'Submit review' }).click()
  await expect(page.getByRole('status')).toContainText('Apply status: applied')

  // Update AI routing settings
  await page.getByRole('link', { name: 'AI Settings' }).click()
  await expect(page.getByTestId('current-routing-policy')).toHaveText('private_only')
  await page.getByRole('radio', { name: /cloud_allowed/i }).check()
  await page.getByRole('button', { name: 'Save routing policy' }).click()
  await expect(page.getByRole('status')).toContainText('cloud_allowed')
  await expect(page.getByTestId('current-routing-policy')).toHaveText('cloud_allowed')
})

test('Stale result displays warning, hides review controls, and preserves read-only details', async ({
  page,
}) => {
  await installTrustAiMocks(page, { stale: true })
  await page.goto('/ai-review/results/res-1')

  await expect(page.getByRole('alert')).toContainText(
    'Contract version changed since analysis. Review and apply actions are disabled for stale results.',
  )
  await expect(page.getByText('Mutual Indemnity', { exact: true })).toBeVisible()
  await expect(page.getByText('hash-1')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Submit review' })).toHaveCount(0)
  await expect(page.getByLabel(/Apply accepted output to owning record/i)).toHaveCount(0)
})

test('Concurrent review HTTP 409 displays conflict message and refreshes result and queue', async ({
  page,
}) => {
  const counters = await installTrustAiMocks(page, { conflictOnReview: true })
  await page.goto('/ai-review/queue')
  await expect(page.getByText('Total matching: 1')).toBeVisible()
  const initialQueueGets = counters.queueGets

  await page.getByRole('link', { name: 'Inspect' }).click()
  await expect(page.getByText('Mutual Indemnity', { exact: true })).toBeVisible()
  const initialResultGets = counters.resultGets

  await page.getByRole('button', { name: 'Submit review' }).click()
  await expect(page.getByRole('alert')).toContainText(
    'This result may have changed or been reviewed concurrently. Its latest state is being refreshed.',
  )
  await expect(page.getByRole('status')).toHaveCount(0)
  await expect.poll(() => counters.resultGets).toBeGreaterThan(initialResultGets)

  await page.getByRole('link', { name: '← Back to Review Queue' }).click()
  await expect.poll(() => counters.queueGets).toBeGreaterThan(initialQueueGets)
})
