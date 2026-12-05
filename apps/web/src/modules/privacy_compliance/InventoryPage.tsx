import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { createProcessingRecord, listProcessingRecords, updateProcessingRecord } from './api'
import { ComplianceLayout } from './ComplianceLayout'
import type { DataClassification, LawfulBasis, ProcessingRecordStatus } from './types'

const PAGE_LIMIT = 50
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function InventoryPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canRead = can('privacy.read')
  const canManage = can('privacy.inventory.manage')

  const [statusFilter, setStatusFilter] = useState<'' | ProcessingRecordStatus>('')
  const [classFilter, setClassFilter] = useState<'' | DataClassification>('')
  const [offset, setOffset] = useState(0)

  const [recordKey, setRecordKey] = useState('')
  const [name, setName] = useState('')
  const [purpose, setPurpose] = useState('')
  const [lawfulBasis, setLawfulBasis] = useState<LawfulBasis>('contract')
  const [dataCategories, setDataCategories] = useState('contact_email')
  const [dataSubjects, setDataSubjects] = useState('vendor_contacts')
  const [dataClassification, setDataClassification] = useState<DataClassification>('confidential')
  const [ownerDepartment, setOwnerDepartment] = useState('')
  const [cloudAiEligible, setCloudAiEligible] = useState(false)
  const [crossBorderTransfer, setCrossBorderTransfer] = useState(false)
  const [transferSafeguards, setTransferSafeguards] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const queryKey = ['privacy-processing-records', { statusFilter, classFilter, offset }]
  const listQuery = useQuery({
    queryKey,
    queryFn: () =>
      listProcessingRecords({
        status: statusFilter || undefined,
        data_classification: classFilter || undefined,
        limit: PAGE_LIMIT,
        offset,
      }),
    enabled: canRead,
  })

  const createMut = useMutation({
    mutationFn: createProcessingRecord,
    onSuccess: (created) => {
      setRecordKey('')
      setName('')
      setPurpose('')
      setOwnerDepartment('')
      setTransferSafeguards('')
      setFormError(null)
      setFeedback(`Created processing record ${created.record_key}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-processing-records'] })
    },
  })

  const transitionMut = useMutation({
    mutationFn: ({ id, nextStatus }: { id: string; nextStatus: ProcessingRecordStatus }) =>
      updateProcessingRecord(id, { status: nextStatus }),
    onSuccess: (updated) => {
      setFeedback(`Updated ${updated.record_key} to ${updated.status}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-processing-records'] })
    },
  })

  const handleCreate = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)
    const cats = dataCategories
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    const subs = dataSubjects
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    if (
      !recordKey.trim() ||
      !name.trim() ||
      !purpose.trim() ||
      !ownerDepartment.trim() ||
      !cats.length ||
      !subs.length
    ) {
      setFormError('Record key, name, purpose, department, categories, and subjects are required.')
      return
    }
    createMut.mutate({
      record_key: recordKey.trim(),
      name: name.trim(),
      purpose: purpose.trim(),
      lawful_basis: lawfulBasis,
      data_categories: cats,
      data_subjects: subs,
      data_classification: dataClassification,
      owner_department: ownerDepartment.trim(),
      cloud_ai_eligible: cloudAiEligible,
      cross_border_transfer: crossBorderTransfer,
      transfer_safeguards: transferSafeguards.trim() || null,
    })
  }

  const items = listQuery.data?.items ?? []

  return (
    <ComplianceLayout title="Processing Inventory (RoPA)">
      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}
      {(listQuery.isError || createMut.isError || transitionMut.isError || formError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {formError ?? errText(listQuery.error ?? createMut.error ?? transitionMut.error)}
        </p>
      )}

      <div className="space-y-4 rounded border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm text-slate-600">Showing {items.length} loaded record(s)</div>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Filter by processing status"
              value={statusFilter}
              onChange={(e) => {
                setOffset(0)
                setStatusFilter(e.target.value as '' | ProcessingRecordStatus)
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All statuses</option>
              <option value="draft">draft</option>
              <option value="active">active</option>
              <option value="retired">retired</option>
            </select>
            <select
              aria-label="Filter by data classification"
              value={classFilter}
              onChange={(e) => {
                setOffset(0)
                setClassFilter(e.target.value as '' | DataClassification)
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All classifications</option>
              <option value="public">public</option>
              <option value="internal">internal</option>
              <option value="confidential">confidential</option>
              <option value="restricted">restricted</option>
            </select>
          </div>
        </div>

        {!canRead ? (
          <p className="text-sm text-slate-600">You do not have `privacy.read` permission.</p>
        ) : listQuery.isPending ? (
          <p aria-live="polite" className="text-sm text-slate-600">
            Loading processing records…
          </p>
        ) : items.length === 0 ? (
          <p className="text-sm text-slate-600">No processing records found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b text-slate-600">
                  <th className="py-2 pr-3">Key / Name</th>
                  <th className="py-2 pr-3">Purpose &amp; Basis</th>
                  <th className="py-2 pr-3">Categories / Subjects</th>
                  <th className="py-2 pr-3">Flags</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.id} className="border-b last:border-b-0">
                    <td className="py-2 pr-3">
                      <div className="font-medium">{r.record_key}</div>
                      <div className="text-xs text-slate-600">{r.name}</div>
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      <div>{r.purpose}</div>
                      <div className="text-slate-500">
                        {r.lawful_basis} · {r.data_classification} · {r.owner_department}
                      </div>
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      <div>{r.data_categories.join(', ')}</div>
                      <div className="text-slate-500">{r.data_subjects.join(', ')}</div>
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      <div>Cloud AI: {r.cloud_ai_eligible ? 'yes' : 'no'}</div>
                      <div>Cross-border: {r.cross_border_transfer ? 'yes' : 'no'}</div>
                    </td>
                    <td className="py-2 pr-3">{r.status}</td>
                    <td className="py-2">
                      {canManage && r.status === 'draft' && (
                        <button
                          type="button"
                          disabled={transitionMut.isPending}
                          onClick={() => transitionMut.mutate({ id: r.id, nextStatus: 'active' })}
                          className="mr-2 rounded bg-brand px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
                        >
                          Activate
                        </button>
                      )}
                      {canManage && r.status !== 'retired' && (
                        <button
                          type="button"
                          disabled={transitionMut.isPending}
                          onClick={() => transitionMut.mutate({ id: r.id, nextStatus: 'retired' })}
                          className="rounded border border-slate-700 px-2.5 py-1 text-xs font-medium text-slate-800 disabled:opacity-50"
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
        )}

        <div className="flex items-center justify-between pt-2 text-sm">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset((o) => Math.max(0, o - PAGE_LIMIT))}
            className="rounded border px-3 py-1 disabled:opacity-50"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={items.length < PAGE_LIMIT}
            onClick={() => setOffset((o) => o + PAGE_LIMIT)}
            className="rounded border px-3 py-1 disabled:opacity-50"
          >
            Next
          </button>
        </div>
      </div>

      {canManage && (
        <form onSubmit={handleCreate} className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Create Processing Record</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Record Key</span>
              <input
                type="text"
                value={recordKey}
                onChange={(e) => setRecordKey(e.target.value)}
                placeholder="ROPA-001"
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Name</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm sm:col-span-2">
              <span className="mb-1 block font-medium">Purpose</span>
              <input
                type="text"
                value={purpose}
                onChange={(e) => setPurpose(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Lawful Basis</span>
              <select
                value={lawfulBasis}
                onChange={(e) => setLawfulBasis(e.target.value as LawfulBasis)}
                className="w-full rounded border px-3 py-1.5"
              >
                <option value="contract">contract</option>
                <option value="consent">consent</option>
                <option value="legal_obligation">legal_obligation</option>
                <option value="vital_interests">vital_interests</option>
                <option value="public_task">public_task</option>
                <option value="legitimate_interests">legitimate_interests</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Data Classification</span>
              <select
                value={dataClassification}
                onChange={(e) => setDataClassification(e.target.value as DataClassification)}
                className="w-full rounded border px-3 py-1.5"
              >
                <option value="public">public</option>
                <option value="internal">internal</option>
                <option value="confidential">confidential</option>
                <option value="restricted">restricted</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Owner Department</span>
              <input
                type="text"
                value={ownerDepartment}
                onChange={(e) => setOwnerDepartment(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Data Categories (comma-separated)</span>
              <input
                type="text"
                value={dataCategories}
                onChange={(e) => setDataCategories(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Data Subjects (comma-separated)</span>
              <input
                type="text"
                value={dataSubjects}
                onChange={(e) => setDataSubjects(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Transfer Safeguards (optional)</span>
              <input
                type="text"
                value={transferSafeguards}
                onChange={(e) => setTransferSafeguards(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={cloudAiEligible}
                onChange={(e) => setCloudAiEligible(e.target.checked)}
              />
              <span>Cloud AI eligible</span>
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={crossBorderTransfer}
                onChange={(e) => setCrossBorderTransfer(e.target.checked)}
              />
              <span>Cross-border transfer</span>
            </label>
          </div>
          <button
            type="submit"
            disabled={createMut.isPending}
            className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            {createMut.isPending ? 'Creating…' : 'Create Processing Record'}
          </button>
        </form>
      )}
    </ComplianceLayout>
  )
}
