// k6 smoke test (load testing tool decision k6 vs Locust remains open in Step 10).
// Run: k6 run tests/performance/smoke.k6.js   (thresholds are placeholders, not SLAs)
import http from 'k6/http'
import { check } from 'k6'

export const options = {
  vus: 5,
  duration: '15s',
  thresholds: { http_req_failed: ['rate<0.01'], http_req_duration: ['p(95)<500'] },
}

export default function () {
  const res = http.get(`${__ENV.BASE_URL || 'http://127.0.0.1:8000'}/health/live`)
  check(res, { 'status is 200': (r) => r.status === 200 })
}
