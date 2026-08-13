const key = (agentId) => `dvt_feedback_${agentId}`

function read(agentId) {
  try {
    const raw = localStorage.getItem(key(agentId))
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function write(agentId, data) {
  localStorage.setItem(key(agentId), JSON.stringify(data))
}

export function getFeedback(agentId) {
  return read(agentId)
}

export function saveRating(agentId, rating) {
  const prev = read(agentId) || {}
  write(agentId, { ...prev, rating })
}

export function savePendingSuggestion(agentId, suggestion) {
  const prev = read(agentId) || {}
  write(agentId, { ...prev, pendingSuggestion: suggestion })
}

export function clearPendingSuggestion(agentId) {
  const prev = read(agentId) || {}
  const { pendingSuggestion: _, ...rest } = prev
  write(agentId, rest)
}
