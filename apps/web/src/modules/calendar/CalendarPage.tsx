/** Standalone Cross-Module Calendar Page (B-08). */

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

interface CalendarEvent {
  id: string
  title: string
  event_type: string
  start_at: string
  end_at: string | null
  recurrence_rule: string
  source_module: string | null
  status: string
}

export function CalendarPage() {
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [eventType, setEventType] = useState('reminder')
  const [startAt, setStartAt] = useState('')
  const [feedback, setFeedback] = useState<string | null>(null)

  const eventsQuery = useQuery({
    queryKey: ['calendar-events'],
    queryFn: () => apiFetch<{ items: CalendarEvent[] }>('/api/v1/calendar/events'),
  })

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch<CalendarEvent>('/api/v1/calendar/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          event_type: eventType,
          start_at: new Date(startAt).toISOString(),
        }),
      }),
    onSuccess: () => {
      setTitle('')
      setStartAt('')
      setFeedback('Calendar event scheduled.')
      void qc.invalidateQueries({ queryKey: ['calendar-events'] })
    },
    onError: (err: unknown) => {
      setFeedback(err instanceof ApiError ? err.message : 'Failed to create event.')
    },
  })

  const completeMut = useMutation({
    mutationFn: (id: string) =>
      apiFetch<CalendarEvent>(`/api/v1/calendar/events/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: 'completed' }),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['calendar-events'] }),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) =>
      apiFetch<{ deleted: boolean }>(`/api/v1/calendar/events/${id}`, { method: 'DELETE' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['calendar-events'] }),
  })

  const events = eventsQuery.data?.items ?? []

  return (
    <div>
      <PageHeader
        title="Calendar & Deadlines"
        description="Centralized schedule for contract renewals, compliance deadlines, and reminders."
      />

      <div className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard label="Scheduled Events" value={events.length} accent="blue" />
        <StatCard
          label="Upcoming"
          value={events.filter((e) => e.status === 'scheduled').length}
          accent="warning"
        />
        <StatCard
          label="Completed"
          value={events.filter((e) => e.status === 'completed').length}
          accent="success"
        />
      </div>

      {feedback && (
        <Alert tone="info" className="mb-4">
          {feedback}
        </Alert>
      )}

      <Card padded className="mb-4">
        <h2 className="mb-3 text-sm font-semibold">Schedule Event</h2>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px] flex-1">
            <Input
              label="Title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Q4 ISO 27001 Review"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium">Type</label>
            <select
              value={eventType}
              onChange={(e) => setEventType(e.target.value)}
              className="rounded border px-3 py-2 text-sm"
            >
              <option value="reminder">Reminder</option>
              <option value="deadline">Deadline</option>
              <option value="meeting">Meeting</option>
              <option value="renewal">Renewal</option>
              <option value="task">Task</option>
            </select>
          </div>
          <div>
            <Input
              label="Start"
              type="datetime-local"
              value={startAt}
              onChange={(e) => setStartAt(e.target.value)}
            />
          </div>
          <Button
            onClick={() => createMut.mutate()}
            disabled={!title.trim() || !startAt || createMut.isPending}
          >
            Add Event
          </Button>
        </div>
      </Card>

      <Card padded>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Title</Th>
                <Th>Type</Th>
                <Th>Start</Th>
                <Th>Source</Th>
                <Th>Status</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {events.length === 0 ? (
                <tr>
                  <Td colSpan={6} className="text-center text-sm opacity-70">
                    No calendar events scheduled.
                  </Td>
                </tr>
              ) : (
                events.map((ev) => (
                  <tr key={ev.id}>
                    <Td className="font-medium">{ev.title}</Td>
                    <Td>{ev.event_type}</Td>
                    <Td>{new Date(ev.start_at).toLocaleString()}</Td>
                    <Td>{ev.source_module ?? 'manual'}</Td>
                    <Td>
                      <Badge tone={ev.status === 'completed' ? 'success' : 'neutral'}>
                        {ev.status}
                      </Badge>
                    </Td>
                    <Td>
                      <div className="flex gap-2">
                        {ev.status === 'scheduled' && (
                          <Button size="sm" onClick={() => completeMut.mutate(ev.id)}>
                            Complete
                          </Button>
                        )}
                        <Button size="sm" variant="danger" onClick={() => deleteMut.mutate(ev.id)}>
                          Delete
                        </Button>
                      </div>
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
