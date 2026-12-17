/** UEBA Security Anomaly Detection Page (B-06). */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch, ApiError } from '../../services/api'
import {
  Alert,
  Badge,
  Button,
  Card,
  PageHeader,
  StatCard,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'

interface UebaSummary {
  total_baselines: number
  total_anomalies: number
  unresolved_anomalies: number
  critical_anomalies: number
  high_anomalies: number
}

interface UebaAnomaly {
  id: string
  anomaly_type: string
  severity: string
  score: number
  confidence: number
  description: string | null
  detected_at: string
  resolved_at: string | null
}

export function UebaPage() {
  const qc = useQueryClient()
  const [feedback, setFeedback] = useState<string | null>(null)

  const summaryQuery = useQuery({
    queryKey: ['ueba-summary'],
    queryFn: () => apiFetch<UebaSummary>('/api/v1/ueba/summary'),
  })

  const anomaliesQuery = useQuery({
    queryKey: ['ueba-anomalies'],
    queryFn: () => apiFetch<{ items: UebaAnomaly[] }>('/api/v1/ueba/anomalies'),
  })

  const baselineMut = useMutation({
    mutationFn: () =>
      apiFetch('/api/v1/ueba/baselines/compute', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lookback_days: 30 }),
      }),
    onSuccess: () => {
      setFeedback('Behavior baselines recomputed.')
      void qc.invalidateQueries({ queryKey: ['ueba-summary'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to compute baselines.')
    },
  })

  const detectMut = useMutation({
    mutationFn: () =>
      apiFetch('/api/v1/ueba/anomalies/detect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lookback_days: 7, z_score_threshold: 3.0 }),
      }),
    onSuccess: () => {
      setFeedback('Anomaly detection scan completed.')
      void qc.invalidateQueries({ queryKey: ['ueba-summary'] })
      void qc.invalidateQueries({ queryKey: ['ueba-anomalies'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Anomaly scan failed.')
    },
  })

  const s = summaryQuery.data
  const anomalies = anomaliesQuery.data?.items ?? []

  return (
    <div>
      <PageHeader
        title="Security Anomaly Detection (UEBA)"
        description="Behavioral baselines and statistical anomaly scoring across tenant activity."
      />

      <div className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-4">
        <StatCard label="Baselines" value={s?.total_baselines ?? 0} accent="blue" />
        <StatCard label="Total Anomalies" value={s?.total_anomalies ?? 0} accent="brand" />
        <StatCard label="Unresolved" value={s?.unresolved_anomalies ?? 0} accent="warning" />
        <StatCard label="Critical" value={s?.critical_anomalies ?? 0} accent="danger" />
      </div>

      {feedback && (
        <Alert tone="info" className="mb-4">
          {feedback}
        </Alert>
      )}

      <Card padded className="mb-4">
        <div className="flex flex-wrap gap-3">
          <Button onClick={() => baselineMut.mutate()} disabled={baselineMut.isPending}>
            Recompute Baselines (30d)
          </Button>
          <Button
            variant="secondary"
            onClick={() => detectMut.mutate()}
            disabled={detectMut.isPending}
          >
            Run Anomaly Scan (7d)
          </Button>
        </div>
      </Card>

      <Card padded>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Type</Th>
                <Th>Severity</Th>
                <Th>Score</Th>
                <Th>Description</Th>
                <Th>Detected</Th>
                <Th>Status</Th>
              </tr>
            </thead>
            <tbody>
              {anomalies.length === 0 ? (
                <tr>
                  <Td colSpan={6} className="text-center text-sm opacity-70">
                    No behavioral anomalies detected.
                  </Td>
                </tr>
              ) : (
                anomalies.map((a) => (
                  <tr key={a.id}>
                    <Td className="font-medium">{a.anomaly_type}</Td>
                    <Td>
                      <Badge
                        tone={
                          a.severity === 'critical' || a.severity === 'high' ? 'danger' : 'warning'
                        }
                      >
                        {a.severity}
                      </Badge>
                    </Td>
                    <Td>{a.score.toFixed(2)}</Td>
                    <Td>{a.description ?? '—'}</Td>
                    <Td>{new Date(a.detected_at).toLocaleString()}</Td>
                    <Td>
                      <Badge tone={a.resolved_at ? 'success' : 'warning'}>
                        {a.resolved_at ? 'Resolved' : 'Open'}
                      </Badge>
                    </Td>
                  </tr>
                ))
              )}
            </tbody>
          </Table>
        </TableContainer>
      </Card>
    </div>
  )
}
