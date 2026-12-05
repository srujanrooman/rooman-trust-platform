import type { ConditionNode, FormSchema } from './types'

export function isEmptyAnswer(val: unknown): boolean {
  if (val === undefined || val === null) return true
  if (typeof val === 'string') return val.trim().length === 0
  if (Array.isArray(val)) return val.length === 0
  if (typeof val === 'object') return Object.keys(val).length === 0
  return false
}

export function evaluateCondition(node: ConditionNode, answers: Record<string, unknown>): boolean {
  if ('all' in node) return node.all.every((child) => evaluateCondition(child, answers))
  if ('any' in node) return node.any.some((child) => evaluateCondition(child, answers))

  const actual = answers[node.field]
  const expected = node.value

  switch (node.op) {
    case 'is_set':
      return !isEmptyAnswer(actual)
    case 'is_empty':
      return isEmptyAnswer(actual)
    case 'eq':
      return actual === expected
    case 'neq':
      return actual !== expected
    case 'in':
      if (!Array.isArray(expected)) return false
      if (Array.isArray(actual)) return actual.some((item) => expected.includes(String(item)))
      return expected.includes(String(actual ?? ''))
    case 'not_in':
      if (!Array.isArray(expected)) return false
      if (Array.isArray(actual)) return actual.every((item) => !expected.includes(String(item)))
      return !expected.includes(String(actual ?? ''))
    case 'contains':
      if (typeof actual === 'string' && typeof expected === 'string') {
        return actual.toLowerCase().includes(expected.toLowerCase())
      }
      if (Array.isArray(actual)) return actual.includes(expected)
      return false
    default:
      return false
  }
}

export function validateClientAnswers(
  schema: FormSchema,
  answers: Record<string, unknown>,
  releasedFileFields: Set<string>,
): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const sec of schema.sections) {
    for (const fld of sec.fields) {
      const visible = fld.visible_when ? evaluateCondition(fld.visible_when, answers) : true
      if (!visible) continue
      const required =
        Boolean(fld.required) ||
        (fld.required_when ? evaluateCondition(fld.required_when, answers) : false)
      const val = answers[fld.key]
      const hasFile = fld.type === 'file' && releasedFileFields.has(fld.key)
      if (isEmptyAnswer(val) && !hasFile) {
        if (required) {
          errors[fld.key] =
            fld.type === 'file'
              ? 'A released file attachment is required.'
              : 'This field is required.'
        }
        continue
      }
      const c = fld.constraints ?? {}
      if ((fld.type === 'text' || fld.type === 'textarea') && typeof val === 'string') {
        const s = val.trim()
        if (c.min_length != null && s.length < c.min_length) {
          errors[fld.key] = `Must be at least ${c.min_length} characters.`
        } else if (c.max_length != null && s.length > c.max_length) {
          errors[fld.key] = `Must be at most ${c.max_length} characters.`
        }
      } else if (fld.type === 'number' && typeof val === 'number') {
        if (c.min_value != null && val < c.min_value) {
          errors[fld.key] = `Must be at least ${c.min_value}.`
        } else if (c.max_value != null && val > c.max_value) {
          errors[fld.key] = `Must be at most ${c.max_value}.`
        }
      }
    }
  }
  return errors
}
