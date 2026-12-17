/** AI Fine-tuning & Model Training Pipeline Page (B-09). */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch, ApiError } from '../../services/api'
import {
  Alert,
  Badge,
  Button,
  Card,
  Input,
  PageHeader,
  StatCard,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'

interface Dataset {
  id: string
  name: string
  source_type: string
  sample_count: number
  status: string
}

interface TrainingJob {
  id: string
  base_model: string
  target_model_name: string
  framework: string
  status: string
}

interface ModelVersion {
  id: string
  model_name: string
  version: string
  eval_score: number | null
  status: string
}

export function AiTrainingPage() {
  const qc = useQueryClient()
  const [dsName, setDsName] = useState('')
  const [samples, setSamples] = useState('100')
  const [feedback, setFeedback] = useState<string | null>(null)

  const dsQuery = useQuery({
    queryKey: ['ai-datasets'],
    queryFn: () => apiFetch<{ items: Dataset[] }>('/api/v1/ai/training/datasets'),
  })
  const jobsQuery = useQuery({
    queryKey: ['ai-training-jobs'],
    queryFn: () => apiFetch<{ items: TrainingJob[] }>('/api/v1/ai/training/jobs'),
  })
  const modelsQuery = useQuery({
    queryKey: ['ai-models'],
    queryFn: () => apiFetch<{ items: ModelVersion[] }>('/api/v1/ai/training/models'),
  })

  const registerDsMut = useMutation({
    mutationFn: () =>
      apiFetch<Dataset>('/api/v1/ai/training/datasets', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: dsName,
          sample_count: Number(samples) || 0,
        }),
      }),
    onSuccess: () => {
      setDsName('')
      setFeedback('Dataset registered.')
      void qc.invalidateQueries({ queryKey: ['ai-datasets'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to register dataset.')
    },
  })

  const deployMut = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/ai/training/models/${id}/deploy`, { method: 'POST' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ai-models'] }),
  })

  const datasets = dsQuery.data?.items ?? []
  const jobs = jobsQuery.data?.items ?? []
  const models = modelsQuery.data?.items ?? []

  return (
    <div>
      <PageHeader
        title="AI Model Training & Registry"
        description="Curate datasets, launch fine-tuning jobs, and manage evaluated model deployments."
      />

      <div className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard label="Datasets" value={datasets.length} accent="blue" />
        <StatCard label="Training Jobs" value={jobs.length} accent="warning" />
        <StatCard label="Model Versions" value={models.length} accent="success" />
      </div>

      {feedback && (
        <Alert tone="info" className="mb-4">
          {feedback}
        </Alert>
      )}

      <Card padded className="mb-4">
        <h2 className="mb-3 text-sm font-semibold">Register Curated Dataset</h2>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px] flex-1">
            <Input
              label="Dataset Name"
              value={dsName}
              onChange={(e) => setDsName(e.target.value)}
              placeholder="contracts-clause-qa-v1"
            />
          </div>
          <div className="w-36">
            <Input
              label="Sample Count"
              type="number"
              value={samples}
              onChange={(e) => setSamples(e.target.value)}
            />
          </div>
          <Button
            onClick={() => registerDsMut.mutate()}
            disabled={!dsName.trim() || registerDsMut.isPending}
          >
            Register Dataset
          </Button>
        </div>
      </Card>

      <Card padded>
        <h2 className="mb-3 text-sm font-semibold">Model Registry</h2>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Model</Th>
                <Th>Version</Th>
                <Th>Eval Score</Th>
                <Th>Status</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {models.length === 0 ? (
                <tr>
                  <Td colSpan={5} className="text-center text-sm opacity-70">
                    No model versions registered yet.
                  </Td>
                </tr>
              ) : (
                models.map((m) => (
                  <tr key={m.id}>
                    <Td className="font-medium">{m.model_name}</Td>
                    <Td>{m.version}</Td>
                    <Td>{m.eval_score !== null ? m.eval_score.toFixed(2) : '—'}</Td>
                    <Td>
                      <Badge tone={m.status === 'deployed' ? 'success' : 'neutral'}>
                        {m.status}
                      </Badge>
                    </Td>
                    <Td>
                      {m.status !== 'deployed' && (
                        <Button size="sm" onClick={() => deployMut.mutate(m.id)}>
                          Deploy
                        </Button>
                      )}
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
