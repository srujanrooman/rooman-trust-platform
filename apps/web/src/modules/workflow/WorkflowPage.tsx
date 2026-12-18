/** Workflow & Approvals Management Page (A-01). */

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
  Pagination,
  StatCard,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'

const PAGE_SIZE = 25

interface WorkflowTask {
  id: string
  title: string
  description: string | null
  task_type: string
  status: string
  due_at: string | null
  assigned_to: string | null
  created_at: string | null
}

export function WorkflowPage() {
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [taskType, setTaskType] = useState('approval')
  const [dueAt, setDueAt] = useState('')
  const [showOverdueOnly, setShowOverdueOnly] = useState(false)
  const [offset, setOffset] = useState(0)
  const [feedback, setFeedback] = useState<string | null>(null)

  const tasksQuery = useQuery({
    queryKey: ['workflow-tasks', showOverdueOnly, offset],
    queryFn: () =>
      apiFetch<{ items: WorkflowTask[]; total?: number }>(
        `${
          showOverdueOnly ? '/api/v1/workflow/tasks/overdue' : '/api/v1/workflow/tasks'
        }?limit=${PAGE_SIZE}&offset=${offset}`,
      ),
  })

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch<WorkflowTask>('/api/v1/workflow/tasks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          task_type: taskType,
          due_at: dueAt ? new Date(dueAt).toISOString() : undefined,
        }),
      }),
    onSuccess: () => {
      setTitle('')
      setDueAt('')
      setFeedback('Workflow task created.')
      void qc.invalidateQueries({ queryKey: ['workflow-tasks'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to create task.')
    },
  })

  const actionMut = useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'complete' | 'reject' }) =>
      apiFetch<WorkflowTask>(`/api/v1/workflow/tasks/${id}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      }),
    onSuccess: () => {
      setFeedback('Task updated.')
      void qc.invalidateQueries({ queryKey: ['workflow-tasks'] })
    },
  })

  const tasks = tasksQuery.data?.items ?? []
  const pendingCount = tasks.filter(
    (t) => t.status === 'pending' || t.status === 'in_progress',
  ).length
  const completedCount = tasks.filter((t) => t.status === 'completed').length

  return (
    <div>
      <PageHeader
        title="Workflows & Approvals"
        description="Track approval tasks, deadlines, and escalations across your workspace."
      />

      <div className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard
          label="Total Tasks"
          value={tasksQuery.data?.total ?? tasks.length}
          accent="blue"
        />
        <StatCard label="Open / Pending (this page)" value={pendingCount} accent="warning" />
        <StatCard label="Completed (this page)" value={completedCount} accent="success" />
      </div>

      {feedback && (
        <Alert tone="info" className="mb-4">
          {feedback}
        </Alert>
      )}

      <Card padded className="mb-4">
        <h2 className="mb-3 text-sm font-semibold">Create Workflow Task</h2>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px] flex-1">
            <Input
              label="Title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Approve Vendor MSA"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium">Type</label>
            <select
              value={taskType}
              onChange={(e) => setTaskType(e.target.value)}
              className="rounded border px-3 py-2 text-sm"
            >
              <option value="approval">Approval</option>
              <option value="review">Review</option>
              <option value="signoff">Sign-off</option>
            </select>
          </div>
          <div>
            <Input
              label="Due Date"
              type="datetime-local"
              value={dueAt}
              onChange={(e) => setDueAt(e.target.value)}
            />
          </div>
          <Button
            onClick={() => createMut.mutate()}
            disabled={!title.trim() || createMut.isPending}
          >
            Create Task
          </Button>
        </div>
      </Card>

      <Card padded>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold">Tasks</h2>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setShowOverdueOnly((v) => !v)
              setOffset(0)
            }}
          >
            {showOverdueOnly ? 'Show All' : 'Show Overdue Only'}
          </Button>
        </div>

        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Title</Th>
                <Th>Type</Th>
                <Th>Status</Th>
                <Th>Due</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {tasks.length === 0 ? (
                <tr>
                  <Td colSpan={5} className="text-center text-sm opacity-70">
                    No workflow tasks found.
                  </Td>
                </tr>
              ) : (
                tasks.map((t) => (
                  <tr key={t.id}>
                    <Td className="font-medium">{t.title}</Td>
                    <Td>{t.task_type}</Td>
                    <Td>
                      <Badge
                        tone={
                          t.status === 'completed'
                            ? 'success'
                            : t.status === 'rejected'
                              ? 'danger'
                              : 'warning'
                        }
                      >
                        {t.status}
                      </Badge>
                    </Td>
                    <Td>{t.due_at ? new Date(t.due_at).toLocaleString() : '—'}</Td>
                    <Td>
                      {(t.status === 'pending' || t.status === 'in_progress') && (
                        <div className="flex gap-2">
                          <Button
                            size="sm"
                            onClick={() => actionMut.mutate({ id: t.id, action: 'complete' })}
                          >
                            Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() => actionMut.mutate({ id: t.id, action: 'reject' })}
                          >
                            Reject
                          </Button>
                        </div>
                      )}
                    </Td>
                  </tr>
                ))
              )}
            </tbody>
          </Table>
        </TableContainer>
        <Pagination
          className="mt-3"
          offset={offset}
          limit={PAGE_SIZE}
          total={tasksQuery.data?.total ?? 0}
          onChange={setOffset}
        />
      </Card>
    </div>
  )
}
