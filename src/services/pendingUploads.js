// Pending uploads — persisted per-agent across navigation, tab switches, and reloads.
// Cleared only when the user sends a prompt or removes individual rows via X.

const KEY_PREFIX = 'pending_uploads:'

function storageKey(agentKey) {
  return `${KEY_PREFIX}${agentKey}`
}

export function readPendingUploads(agentKey) {
  try {
    const raw = localStorage.getItem(storageKey(agentKey))
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export function writePendingUploads(agentKey, entries) {
  try {
    if (!entries || entries.length === 0) {
      localStorage.removeItem(storageKey(agentKey))
      return
    }
    localStorage.setItem(storageKey(agentKey), JSON.stringify(entries))
  } catch {
    // Storage may be unavailable (private mode, quota); persistence is best-effort.
  }
}

export function subscribePendingUploads(agentKey, cb) {
  const key = storageKey(agentKey)
  const handler = (event) => {
    if (event.key !== key) return
    cb(readPendingUploads(agentKey))
  }
  window.addEventListener('storage', handler)
  return () => window.removeEventListener('storage', handler)
}
