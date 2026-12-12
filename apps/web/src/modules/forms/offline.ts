export interface LocalFormDraft {
  key: string
  answers: Record<string, unknown>
  savedAt: string
  serverUpdatedAt?: string | null
  clientSubmissionId: string
}

export interface QueuedOfflineSubmission {
  id: string
  formId: string
  publicToken?: string
  answers: Record<string, unknown>
  clientSubmissionId: string
  queuedAt: string
  attempts: number
  lastError?: string | null
}

const DRAFT_PREFIX = 'rooman_form_draft:'
const QUEUE_KEY = 'rooman_form_offline_queue'

export function newClientSubmissionId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `csid_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`
}

export function saveLocalDraft(
  key: string,
  answers: Record<string, unknown>,
  serverUpdatedAt?: string | null,
  clientSubmissionId?: string,
): LocalFormDraft {
  const existing = loadLocalDraft(key)
  const record: LocalFormDraft = {
    key,
    answers,
    savedAt: new Date().toISOString(),
    serverUpdatedAt: serverUpdatedAt ?? existing?.serverUpdatedAt ?? null,
    clientSubmissionId:
      clientSubmissionId ?? existing?.clientSubmissionId ?? newClientSubmissionId(),
  }
  try {
    window.localStorage.setItem(`${DRAFT_PREFIX}${key}`, JSON.stringify(record))
  } catch {
    // Ignore quota/storage errors in restricted environments
  }
  return record
}

export function loadLocalDraft(key: string): LocalFormDraft | null {
  try {
    const raw = window.localStorage.getItem(`${DRAFT_PREFIX}${key}`)
    return raw ? (JSON.parse(raw) as LocalFormDraft) : null
  } catch {
    return null
  }
}

export function clearLocalDraft(key: string): void {
  try {
    window.localStorage.removeItem(`${DRAFT_PREFIX}${key}`)
  } catch {
    // Ignore storage errors
  }
}

export function hasDraftConflict(
  localDraft: LocalFormDraft | null,
  serverUpdatedAt?: string | null,
): boolean {
  if (!localDraft || !serverUpdatedAt || !localDraft.serverUpdatedAt) return false
  return new Date(serverUpdatedAt).getTime() > new Date(localDraft.serverUpdatedAt).getTime()
}

export function listOfflineQueue(): QueuedOfflineSubmission[] {
  try {
    const raw = window.localStorage.getItem(QUEUE_KEY)
    return raw ? (JSON.parse(raw) as QueuedOfflineSubmission[]) : []
  } catch {
    return []
  }
}

export function queueOfflineSubmission(
  entry: Omit<QueuedOfflineSubmission, 'id' | 'queuedAt' | 'attempts'>,
): QueuedOfflineSubmission {
  const queue = listOfflineQueue()
  const existing = queue.find((q) => q.clientSubmissionId === entry.clientSubmissionId)
  if (existing) return existing
  const item: QueuedOfflineSubmission = {
    ...entry,
    id: `q_${Date.now()}`,
    queuedAt: new Date().toISOString(),
    attempts: 0,
  }
  try {
    window.localStorage.setItem(QUEUE_KEY, JSON.stringify([...queue, item]))
  } catch {
    // Ignore storage errors
  }
  return item
}

export function removeQueuedSubmission(clientSubmissionId: string): void {
  const next = listOfflineQueue().filter((q) => q.clientSubmissionId !== clientSubmissionId)
  try {
    window.localStorage.setItem(QUEUE_KEY, JSON.stringify(next))
  } catch {
    // Ignore storage errors
  }
}
