// In-memory store for files the user uploaded in the current session, keyed
// by an opaque local id (e.g. 'local:abc123'). Used for immediate previews
// while the server-backed copy is processing or when offline.
//
// Lifecycle: entries live until the tab closes. URL.createObjectURL is called
// lazily on first read and the URL is cached on the entry. The map is NOT
// persisted — after a reload, file-card chips with `local:*` ids will be
// non-clickable, which is the documented same-session-only behaviour.

const store = new Map()

const PREFIX = 'local:'

let counter = 0

export function createLocalDocId() {
  counter += 1
  return `${PREFIX}${Date.now().toString(36)}-${counter.toString(36)}`
}

export function isLocalDocId(id) {
  return typeof id === 'string' && id.startsWith(PREFIX)
}

export function registerLocalBlob(id, file) {
  if (!id || !file) return
  store.set(id, { file, blobUrl: null, filename: file.name, mimeType: file.type })
}

export function getLocalBlobUrl(id) {
  const entry = store.get(id)
  if (!entry) return null
  if (!entry.blobUrl) {
    try {
      entry.blobUrl = URL.createObjectURL(entry.file)
    } catch {
      return null
    }
  }
  return entry.blobUrl
}

export function getLocalBlobMeta(id) {
  return store.get(id) || null
}

export function revokeLocalBlob(id) {
  const entry = store.get(id)
  if (!entry) return
  if (entry.blobUrl) {
    try { URL.revokeObjectURL(entry.blobUrl) } catch { /* noop */ }
  }
  store.delete(id)
}
