const SUPPORTED_DOCUMENT_MIME_TYPES = new Set([
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
])

const SUPPORTED_DOCUMENT_EXTENSIONS = ['.pdf', '.docx']

// The `accept` filter for every <input type="file"> in the app. Derived from the
// list above so the picker can never offer a type the validator rejects — the
// composer used to advertise .txt/.doc/.md and then refuse them on selection.
export const SUPPORTED_DOCUMENT_ACCEPT = SUPPORTED_DOCUMENT_EXTENSIONS.join(',')

export function isSupportedDocumentFile(file) {
  if (!file || typeof file !== 'object') return false
  const fileName = String(file.name || '').toLowerCase()
  return (
    SUPPORTED_DOCUMENT_MIME_TYPES.has(file.type) ||
    SUPPORTED_DOCUMENT_EXTENSIONS.some((extension) => fileName.endsWith(extension))
  )
}

export function splitSupportedDocumentFiles(fileList) {
  const files = Array.from(fileList || [])
  const accepted = []
  const rejected = []

  for (const file of files) {
    if (isSupportedDocumentFile(file)) {
      accepted.push(file)
    } else {
      rejected.push(file)
    }
  }

  return { accepted, rejected }
}

// Chrome/Edge list "Files" in dataTransfer.types while an in-page <img> or
// link is being dragged, because they offer the element itself as a
// downloadable file. That made the types check alone report "the user is
// dropping a document" when someone merely dragged the logo across the page,
// popping the upload overlay. Tracking whether the drag started inside our own
// document closes that off for every draggable element, not only the ones we
// remember to mark draggable={false}.
let internalDragActive = false

if (typeof document !== 'undefined') {
  // Capture so the flag is set before any drop zone sees dragenter…
  document.addEventListener('dragstart', () => { internalDragActive = true }, true)
  // …and bubble on the way out, so the flag is still true while the page's own
  // drop/dragend handlers run and can still reject the internal drag.
  document.addEventListener('dragend', () => { internalDragActive = false }, false)
  document.addEventListener('drop', () => { internalDragActive = false }, false)
}

export function hasDraggedFiles(dataTransfer) {
  if (internalDragActive) return false
  return Array.from(dataTransfer?.types || []).includes('Files')
}
