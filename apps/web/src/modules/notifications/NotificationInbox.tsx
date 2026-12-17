/** Notification Center inbox page. */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import {
  Alert,
  Badge,
  Button,
  Card,
  StatCard,
  Table,
  Td,
  Th,
  TableContainer,
} from '../../shared/theme'
import {
  listNotifications,
  getUnreadCount,
  markRead,
  markAllRead,
  deleteNotification,
  type Notification,
} from './api'

const PAGE_LIMIT = 50

export function NotificationInbox() {
  const qc = useQueryClient()

  const [statusFilter] = useState<string>('')
  const [kindFilter, setKindFilter] = useState<string>('')
  const [offset, setOffset] = useState(0)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [feedbackTone, setFeedbackTone] = useState<'success' | 'danger'>('success')

  const countQuery = useQuery({
    queryKey: ['notification-unread-count'],
    queryFn: getUnreadCount,
  })

  const query = useQuery({
    queryKey: ['notifications', { statusFilter, kindFilter, offset }],
    queryFn: () =>
      listNotifications({
        status: statusFilter || undefined,
        kind: kindFilter || undefined,
        limit: PAGE_LIMIT,
        offset,
        include_read: true,
      }),
  })

  const notifications: Notification[] = query.data?.items ?? []
  const isLoading = query.isFetching
  const isError = query.isError
  const error = query.error as ApiError | null
  const unreadCount = countQuery.data?.unread_count ?? 0

  const markReadMut = useMutation({
    mutationFn: (id: string) => markRead(id),
    onSuccess: () => {
      setFeedback('Marked as read.')
      setFeedbackTone('success')
      void qc.invalidateQueries({ queryKey: ['notifications'] })
      void qc.invalidateQueries({ queryKey: ['notification-unread-count'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to mark as read.')
      setFeedbackTone('danger')
    },
  })

  const markAllReadMut = useMutation({
    mutationFn: markAllRead,
    onSuccess: (result: { marked_read: number }) => {
      setFeedback(`Marked ${result.marked_read} notification(s) as read.`)
      setFeedbackTone('success')
      void qc.invalidateQueries({ queryKey: ['notifications'] })
      void qc.invalidateQueries({ queryKey: ['notification-unread-count'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to mark all as read.')
      setFeedbackTone('danger')
    },
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteNotification(id),
    onSuccess: () => {
      setFeedback('Notification deleted.')
      setFeedbackTone('success')
      void qc.invalidateQueries({ queryKey: ['notifications'] })
      void qc.invalidateQueries({ queryKey: ['notification-unread-count'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to delete notification.')
      setFeedbackTone('danger')
    },
  })

  const handleMarkRead = (id: string) => {
    markReadMut.mutate(id)
  }

  const handleDelete = (id: string) => {
    if (!window.confirm('Delete this notification?')) return
    deleteMut.mutate(id)
  }

  if (isError) {
    return (
      <Card padded>
        <Alert tone="danger">
          {error instanceof ApiError ? error.message : 'Failed to load notifications.'}
        </Alert>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      <Card padded>
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[var(--color-ink)]">Notifications</h2>
            <p className="text-xs text-[var(--color-ink-muted)]">
              Stay informed about activity across your Rooman Trust workspace.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone={unreadCount > 0 ? 'warning' : 'neutral'}>{unreadCount} unread</Badge>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => markAllReadMut.mutate()}
              disabled={unreadCount === 0 || markAllReadMut.isPending}
            >
              {markAllReadMut.isPending ? 'Marking…' : 'Mark all read'}
            </Button>
          </div>
        </div>
        <div className="mt-4 flex gap-6 text-xs">
          <StatCard
            label="Unread"
            value={unreadCount}
            hint="requires attention"
            accent={unreadCount > 0 ? 'warning' : 'success'}
          />
          <StatCard
            label="Total"
            value={notifications.length}
            hint="all notifications"
            accent="blue"
          />
        </div>
      </Card>

      {feedback && (
        <Alert tone={feedbackTone} className="mb-3">
          {feedback}
        </Alert>
      )}

      <Card padded>
        <div className="flex items-center gap-3 mb-3">
          <input
            type="text"
            placeholder="Filter by action (e.g. library.document.created)"
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value)}
            className="border border-[var(--color-border)] rounded-[var(--radius-field)] px-3 py-1.5 text-sm text-[var(--color-ink)] focus:outline-none focus:ring-1 focus:ring-[#2D7A3E]"
          />
          <Button variant="secondary" size="sm" onClick={() => setOffset(0)} disabled={isLoading}>
            Refresh
          </Button>
        </div>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Occurred at</Th>
                <Th>Kind</Th>
                <Th>Title</Th>
                <Th>Body</Th>
                <Th>Status</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {notifications.map((n) => (
                <tr key={n.id}>
                  <Td>{new Date(n.created_at).toLocaleString()}</Td>
                  <Td>
                    <Badge
                      tone={
                        n.kind === 'error' ? 'danger' : n.kind === 'warning' ? 'warning' : 'info'
                      }
                    >
                      {n.kind}
                    </Badge>
                  </Td>
                  <Td className="font-medium">{n.title}</Td>
                  <Td className="text-[var(--color-ink-muted)] text-xs max-w-[300px] truncate">
                    {n.body}
                  </Td>
                  <Td>
                    <Badge tone={n.is_read ? 'success' : 'neutral'}>
                      {n.is_read ? 'Read' : 'Unread'}
                    </Badge>
                  </Td>
                  <Td className="flex items-center gap-2">
                    {!n.is_read && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleMarkRead(n.id)}
                        disabled={markReadMut.isPending}
                      >
                        Mark read
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => handleDelete(n.id)}
                      disabled={deleteMut.isPending}
                    >
                      Delete
                    </Button>
                    {n.action_url && (
                      <Link
                        to={n.action_url}
                        className="text-xs text-[#2D7A3E] hover:underline ml-2"
                        title={n.action_label || 'Open'}
                      >
                        ↗
                      </Link>
                    )}
                  </Td>
                </tr>
              ))}
              {notifications.length === 0 && (
                <tr>
                  <Td colSpan={6} className="text-[var(--color-ink-muted)] text-xs">
                    No notifications found.
                  </Td>
                </tr>
              )}
            </tbody>
          </Table>
        </TableContainer>
        {notifications.length === PAGE_LIMIT && (
          <p className="mt-2 text-xs text-[var(--color-ink-muted)]">
            Showing first {PAGE_LIMIT} notifications. Use filters to narrow results.
          </p>
        )}
      </Card>
    </div>
  )
}
