export function encodeDocumentId(rawDocumentId) {
  if (!rawDocumentId) return null
  return btoa(unescape(encodeURIComponent(String(rawDocumentId))))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
}

// Inverse of encodeDocumentId. Used to recover the raw storage_path from an
// already-encoded document_id (e.g. the ids returned by listMyDocuments) so it
// can re-enter pipelines that encode at the boundary — without double-encoding.
export function decodeDocumentId(encodedDocumentId) {
  if (!encodedDocumentId) return null
  try {
    let b64 = String(encodedDocumentId).replace(/-/g, '+').replace(/_/g, '/')
    b64 += '='.repeat((4 - (b64.length % 4)) % 4)
    return decodeURIComponent(escape(atob(b64)))
  } catch {
    return null
  }
}
