// Task descriptions are written by the block-editor in TaskPage.jsx, which
// serialises an array of `{ id, type, content, checked }` blocks as JSON.
// Older tasks still hold plain text, and a few rows hold HTML left over
// from the previous editor. Read-only views (board, day, modal, chat) need
// a single function that turns any of those into a plain string the user
// can read — otherwise the raw JSON leaks into the UI as
// `[{"id":"b...","type":"paragraph","content":"","checked":false}]`.

const BLOCK_PREFIXES = {
  h1: '',
  h2: '',
  h3: '',
  bullet: '• ',
  todo: '☐ ',
  todoChecked: '☑ ',
  paragraph: '',
}

function blockPrefix(block) {
  if (block?.type === 'todo') return block.checked ? BLOCK_PREFIXES.todoChecked : BLOCK_PREFIXES.todo
  return BLOCK_PREFIXES[block?.type] ?? ''
}

function looksLikeBlockJson(raw) {
  if (typeof raw !== 'string') return false
  const trimmed = raw.trimStart()
  if (!trimmed.startsWith('[')) return false
  return /"type"\s*:/.test(trimmed)
}

function stripHtml(raw) {
  if (!raw) return ''
  if (typeof DOMParser === 'undefined') return raw
  try {
    const doc = new DOMParser().parseFromString(raw, 'text/html')
    return doc.body.textContent?.trim() ?? ''
  } catch {
    return raw
  }
}

/**
 * Convert a stored task description to plain text for display.
 *
 * Accepts:
 *   - Block-editor JSON (the TaskPage format): "[{...}, ...]"
 *   - HTML fragments: "<p>...</p>"
 *   - Plain text: "..."
 *   - null / undefined / empty
 */
export function taskDescriptionToText(raw) {
  if (raw == null) return ''
  if (typeof raw !== 'string') return ''
  if (!raw.trim()) return ''

  if (looksLikeBlockJson(raw)) {
    try {
      const blocks = JSON.parse(raw)
      if (Array.isArray(blocks)) {
        return blocks
          .map((b) => `${blockPrefix(b)}${(b?.content ?? '').toString().trim()}`)
          .map((line) => line.trim())
          .filter(Boolean)
          .join('\n')
      }
    } catch {
      // fall through to HTML / plain handling
    }
  }

  if (raw.includes('<') && raw.includes('>')) {
    return stripHtml(raw)
  }

  return raw
}

/**
 * Truncate a task description to a single-line preview suitable for cards.
 */
export function taskDescriptionPreview(raw, maxLength = 80) {
  const text = taskDescriptionToText(raw).replace(/\s+/g, ' ').trim()
  if (!text) return ''
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text
}
