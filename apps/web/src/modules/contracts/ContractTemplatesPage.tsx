import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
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

  if (!can('contract.read')) return <p role="alert">You do not have access to templates.</p>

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
    <section>
      <p className="mb-2 text-sm">
        <Link className="underline" to="/contracts">
          ← Back to contracts
        </Link>
      </p>
      <h1 className="mb-4 text-2xl font-semibold">Templates &amp; Clause Library</h1>
      {err && (
        <p role="alert" className="mb-3 text-sm text-red-700">
          {errText(err)}
        </p>
      )}

      <div className="mb-8">
        <h2 className="mb-2 text-lg font-medium">Contract templates</h2>
        {can('contract.edit') && (
          <form
            onSubmit={submitTemplate}
            className="mb-4 grid max-w-2xl grid-cols-2 gap-3 rounded border bg-white p-4 text-sm"
          >
            <label>
              <span className="mb-1 block">Template name</span>
              <input
                className="w-full rounded border px-2 py-1"
                required
                value={tForm.name}
                onChange={(e) => setTForm((f) => ({ ...f, name: e.target.value }))}
              />
            </label>
            <label>
              <span className="mb-1 block">Contract type</span>
              <select
                className="w-full rounded border px-2 py-1"
                value={tForm.contract_type}
                onChange={(e) => setTForm((f) => ({ ...f, contract_type: e.target.value }))}
              >
                <option value="supplier_agreement">Supplier Agreement</option>
                <option value="msa">MSA</option>
                <option value="nda">NDA</option>
                <option value="sow">SOW</option>
                <option value="dpa">DPA</option>
              </select>
            </label>
            <label className="col-span-2">
              <span className="mb-1 block">Body template</span>
              <textarea
                rows={4}
                className="w-full rounded border px-2 py-1"
                required
                value={tForm.body_template}
                onChange={(e) => setTForm((f) => ({ ...f, body_template: e.target.value }))}
              />
            </label>
            <div className="col-span-2">
              <button type="submit" className="rounded bg-brand px-4 py-2 text-white">
                Create template
              </button>
            </div>
          </form>
        )}

        <table className="w-full bg-white text-left text-sm">
          <thead>
            <tr>
              <th className="p-2">Name</th>
              <th className="p-2">Type</th>
              <th className="p-2">Status</th>
              <th className="p-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {templates.data?.items.map((t) => (
              <tr key={t.id} className="border-t">
                <td className="p-2 font-medium">{t.name}</td>
                <td className="p-2">{t.contract_type}</td>
                <td className="p-2">{t.status}</td>
                <td className="space-x-2 p-2">
                  {t.status === 'draft' && can('contract.approve') && (
                    <button
                      type="button"
                      className="underline"
                      onClick={() => actTemplate.mutate({ id: t.id, action: 'approve' })}
                    >
                      Approve template
                    </button>
                  )}
                  {t.status !== 'retired' && can('contract.edit') && (
                    <button
                      type="button"
                      className="underline"
                      onClick={() => actTemplate.mutate({ id: t.id, action: 'retire' })}
                    >
                      Retire
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div>
        <h2 className="mb-2 text-lg font-medium">Clause library</h2>
        {can('contract.edit') && (
          <form
            onSubmit={submitClause}
            className="mb-4 grid max-w-2xl grid-cols-3 gap-3 rounded border bg-white p-4 text-sm"
          >
            <label>
              <span className="mb-1 block">Clause key</span>
              <input
                className="w-full rounded border px-2 py-1"
                required
                value={cForm.key}
                onChange={(e) => setCForm((f) => ({ ...f, key: e.target.value }))}
              />
            </label>
            <label>
              <span className="mb-1 block">Clause title</span>
              <input
                className="w-full rounded border px-2 py-1"
                required
                value={cForm.title}
                onChange={(e) => setCForm((f) => ({ ...f, title: e.target.value }))}
              />
            </label>
            <label>
              <span className="mb-1 block">Category</span>
              <input
                className="w-full rounded border px-2 py-1"
                required
                value={cForm.category}
                onChange={(e) => setCForm((f) => ({ ...f, category: e.target.value }))}
              />
            </label>
            <label className="col-span-3">
              <span className="mb-1 block">Clause text</span>
              <textarea
                rows={3}
                className="w-full rounded border px-2 py-1"
                required
                value={cForm.body}
                onChange={(e) => setCForm((f) => ({ ...f, body: e.target.value }))}
              />
            </label>
            <div className="col-span-3">
              <button type="submit" className="rounded bg-brand px-4 py-2 text-white">
                Add library clause
              </button>
            </div>
          </form>
        )}

        <table className="w-full bg-white text-left text-sm">
          <thead>
            <tr>
              <th className="p-2">Key</th>
              <th className="p-2">Title</th>
              <th className="p-2">Category</th>
              <th className="p-2">Status</th>
              <th className="p-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {clauses.data?.items.map((c) => (
              <tr key={c.id} className="border-t">
                <td className="p-2">{c.key}</td>
                <td className="p-2 font-medium">{c.title}</td>
                <td className="p-2">{c.category}</td>
                <td className="p-2">{c.status}</td>
                <td className="space-x-2 p-2">
                  {c.status === 'draft' && can('contract.approve') && (
                    <button
                      type="button"
                      className="underline"
                      onClick={() => actClause.mutate({ id: c.id, action: 'approve' })}
                    >
                      Approve clause
                    </button>
                  )}
                  {c.status !== 'retired' && can('contract.edit') && (
                    <button
                      type="button"
                      className="underline"
                      onClick={() => actClause.mutate({ id: c.id, action: 'retire' })}
                    >
                      Retire
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
