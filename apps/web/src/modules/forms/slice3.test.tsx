import { describe, expect, it, beforeEach } from 'vitest'
import {
  clearLocalDraft,
  hasDraftConflict,
  listOfflineQueue,
  loadLocalDraft,
  newClientSubmissionId,
  queueOfflineSubmission,
  removeQueuedSubmission,
  saveLocalDraft,
} from './offline'

describe('Forms Slice 3 offline draft & queue foundations', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('persists local drafts, detects server conflicts, and deduplicates offline queue entries', () => {
    const csid = newClientSubmissionId()
    const draft = saveLocalDraft('sub:1', { summary: 'Offline text' }, '2026-12-07T10:00:00Z', csid)
    expect(loadLocalDraft('sub:1')?.answers.summary).toBe('Offline text')
    expect(hasDraftConflict(draft, '2026-12-07T10:00:00Z')).toBe(false)
    expect(hasDraftConflict(draft, '2026-12-07T10:05:00Z')).toBe(true)

    queueOfflineSubmission({ formId: 'f-1', answers: { summary: 'A' }, clientSubmissionId: csid })
    queueOfflineSubmission({ formId: 'f-1', answers: { summary: 'A' }, clientSubmissionId: csid })
    expect(listOfflineQueue()).toHaveLength(1)

    removeQueuedSubmission(csid)
    expect(listOfflineQueue()).toHaveLength(0)

    clearLocalDraft('sub:1')
    expect(loadLocalDraft('sub:1')).toBeNull()
  })
})
