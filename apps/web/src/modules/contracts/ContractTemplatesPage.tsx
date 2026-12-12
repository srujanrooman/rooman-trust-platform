import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  Alert,
  Badge,
  Button,
  Card,
  Input,
  Select,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'
import type { ClauseLibraryItem, ContractTemplate } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function ContractTemplatesPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const templates = useQuery({
    queryKey: ['contract-templates'],
    queryFn: () => apiFetch<{ items: ContractTemplate[] }>('/api/v1/contract-templates'),
    enabled: can('contract.read'),
  })
  const clauses = useQuery({
    queryKey: ['clause-library'],
    queryFn: () => apiFetch<{ items: ClauseLibraryItem[] }>('/api/v1/clause-library'),
    enabled: can('contract.read'),
  })

  const [tForm, setTForm] = useState({
    name: '',
    contract_type: 'supplier_agreement',
    description: '',
    body_template:
      'Supplier Agreement: {{title}}\nEffective {{start_on}} to {{end_on}}.\nConfidentiality, termination, limitation of liability, payment terms and governing law apply.',
  })
  const [cForm, setCForm] = useState({
    key: '',
    title: '',
    category: 'confidentiality',
    body: '',
  })

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['contract-templates'] })
    void qc.invalidateQueries({ queryKey: ['clause-library'] })
  }

  const createTemplate = useMutation({
    mutationFn: () =>
      postJson('/api/v1/contract-templates', {
        ...tForm,
        description: tForm.description || undefined,
      }),
    onSuccess: () => {
      setTForm((f) => ({ ...f, name: '', description: '' }))
      refresh()
    },
  })

  const actTemplate = useMutation({
    mutationFn: (v: { id: string; action: 'approve' | 'retire' }) =>
      postJson(`/api/v1/contract-templates/${v.id}/${v.action}`, {}),
    onSuccess: refresh,
  })
  const seedPredefined = useMutation({
    mutationFn: () => postJson('/api/v1/contract-templates/seed-predefined', {}),
    onSuccess: refresh,
  })

  const createClause = useMutation({
    mutationFn: () => postJson('/api/v1/clause-library', cForm),
    onSuccess: () => {
      setCForm({ key: '', title: '', category: 'confidentiality', body: '' })
      refresh()
    },
  })

  const actClause = useMutation({
    mutationFn: (v: { id: string; action: 'approve' | 'retire' }) =>
      postJson(`/api/v1/clause-library/${v.id}/${v.action}`, {}),
    onSuccess: refresh,
  })

  if (!can('contract.read'))
    return <Alert tone="danger">You do not have access to templates.</Alert>

  const err =
    templates.error ??
    clauses.error ??
    createTemplate.error ??
    actTemplate.error ??
    createClause.error ??
    actClause.error

  const submitTemplate = (e: FormEvent) => {
    e.preventDefault()
    createTemplate.mutate()
  }
  const submitClause = (e: FormEvent) => {
    e.preventDefault()
    createClause.mutate()
  }

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <div>
        <p className="mb-2 text-sm">
          <Link className="text-[var(--color-link)] underline" to="/contracts">
            ← Back to contracts
          </Link>
        </p>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">
          Templates &amp; Clause Library
        </h1>
      </div>

      {err ? <Alert tone="danger">{errText(err)}</Alert> : null}

      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-[var(--color-ink)]">Contract templates</h2>
          {can('contract.edit') ? (
            <Button
              size="sm"
              variant="secondary"
              disabled={seedPredefined.isPending}
              onClick={() => seedPredefined.mutate()}
            >
              Seed Predefined Templates
            </Button>
          ) : null}
        </div>
        {can('contract.edit') ? (
          <Card className="max-w-3xl">
            <form onSubmit={submitTemplate} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="Template name"
                required
                value={tForm.name}
                onChange={(e) => setTForm((f) => ({ ...f, name: e.target.value }))}
              />
              <Select
                label="Contract type"
                value={tForm.contract_type}
                onChange={(e) => setTForm((f) => ({ ...f, contract_type: e.target.value }))}
              >
                <option value="supplier_agreement">Supplier Agreement</option>
                <option value="msa">MSA</option>
                <option value="nda">NDA</option>
                <option value="sow">SOW</option>
                <option value="dpa">DPA</option>
              </Select>
              <label className="space-y-1.5 text-sm sm:col-span-2">
                <span className="block font-medium text-[var(--color-ink)]">Body template</span>
                <textarea
                  rows={4}
                  className="w-full rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-2 text-sm text-[var(--color-ink)]"
                  required
                  value={tForm.body_template}
                  onChange={(e) => setTForm((f) => ({ ...f, body_template: e.target.value }))}
                />
              </label>
              <div className="sm:col-span-2">
                <Button type="submit">Create template</Button>
              </div>
            </form>
          </Card>
        ) : null}

        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Name</Th>
                <Th>Type</Th>
                <Th>Status</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {templates.data?.items.map((t) => (
                <tr key={t.id} className="hover:bg-[var(--color-surface)]">
                  <Td className="font-medium">{t.name}</Td>
                  <Td>{t.contract_type}</Td>
                  <Td>
                    <Badge
                      tone={
                        t.status === 'approved'
                          ? 'success'
                          : t.status === 'retired'
                            ? 'neutral'
                            : 'info'
                      }
                    >
                      {t.status}
                    </Badge>
                  </Td>
                  <Td>
                    <div className="flex gap-3">
                      {t.status === 'draft' && can('contract.approve') ? (
                        <button
                          type="button"
                          className="text-sm font-medium text-[var(--color-link)] underline"
                          onClick={() => actTemplate.mutate({ id: t.id, action: 'approve' })}
                        >
                          Approve template
                        </button>
                      ) : null}
                      {t.status !== 'retired' && can('contract.edit') ? (
                        <button
                          type="button"
                          className="text-sm font-medium text-[var(--color-ink-muted)] underline"
                          onClick={() => actTemplate.mutate({ id: t.id, action: 'retire' })}
                        >
                          Retire
                        </button>
                      ) : null}
                    </div>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </TableContainer>
      </div>

      <div className="space-y-4">
        <h2 className="text-lg font-semibold text-[var(--color-ink)]">Clause library</h2>
        {can('contract.edit') ? (
          <Card className="max-w-3xl">
            <form onSubmit={submitClause} className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <Input
                label="Clause key"
                required
                value={cForm.key}
                onChange={(e) => setCForm((f) => ({ ...f, key: e.target.value }))}
              />
              <Input
                label="Clause title"
                required
                value={cForm.title}
                onChange={(e) => setCForm((f) => ({ ...f, title: e.target.value }))}
              />
              <Input
                label="Category"
                required
                value={cForm.category}
                onChange={(e) => setCForm((f) => ({ ...f, category: e.target.value }))}
              />
              <label className="space-y-1.5 text-sm sm:col-span-3">
                <span className="block font-medium text-[var(--color-ink)]">Clause text</span>
                <textarea
                  rows={3}
                  className="w-full rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-2 text-sm text-[var(--color-ink)]"
                  required
                  value={cForm.body}
                  onChange={(e) => setCForm((f) => ({ ...f, body: e.target.value }))}
                />
              </label>
              <div className="sm:col-span-3">
                <Button type="submit">Add library clause</Button>
              </div>
            </form>
          </Card>
        ) : null}

        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Key</Th>
                <Th>Title</Th>
                <Th>Category</Th>
                <Th>Status</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {clauses.data?.items.map((c) => (
                <tr key={c.id} className="hover:bg-[var(--color-surface)]">
                  <Td className="font-mono text-xs">{c.key}</Td>
                  <Td className="font-medium">{c.title}</Td>
                  <Td>{c.category}</Td>
                  <Td>
                    <Badge
                      tone={
                        c.status === 'approved'
                          ? 'success'
                          : c.status === 'retired'
                            ? 'neutral'
                            : 'info'
                      }
                    >
                      {c.status}
                    </Badge>
                  </Td>
                  <Td>
                    <div className="flex gap-3">
                      {c.status === 'draft' && can('contract.approve') ? (
                        <button
                          type="button"
                          className="text-sm font-medium text-[var(--color-link)] underline"
                          onClick={() => actClause.mutate({ id: c.id, action: 'approve' })}
                        >
                          Approve clause
                        </button>
                      ) : null}
                      {c.status !== 'retired' && can('contract.edit') ? (
                        <button
                          type="button"
                          className="text-sm font-medium text-[var(--color-ink-muted)] underline"
                          onClick={() => actClause.mutate({ id: c.id, action: 'retire' })}
                        >
                          Retire
                        </button>
                      ) : null}
                    </div>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </TableContainer>
      </div>
    </section>
  )
}
