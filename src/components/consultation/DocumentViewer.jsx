import { useState, useRef, useCallback, useEffect } from 'react'
import { getStoredToken } from '@/context/AuthContext'
import { useLanguage } from '@/context/LanguageContext'
import styles from './DocumentViewer.module.css'

const API_BASE = '/api/rag-assistant/documents'

/**
 * Fetch a document from the backend with JWT auth and return a blob URL.
 * Caches by `${documentId}:raw|html` so re-renders don't refetch.
 */
async function fetchDocumentBlob(documentId, isHtml, cache, apiBase) {
  const cacheKey = `${documentId}:${isHtml ? 'html' : 'raw'}`
  if (cache[cacheKey]) return cache[cacheKey]

  const token = getStoredToken?.() || ''
  const base = apiBase || API_BASE
  const url = isHtml
    ? `${base}/serve/html?document_id=${encodeURIComponent(documentId)}`
    : `${base}/serve?document_id=${encodeURIComponent(documentId)}`

  const res = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })

  if (!res.ok) {
    // Surface the HTTP status on the error so the caller can distinguish a
    // 404 (document deleted / never existed) from a real server failure and
    // render a friendlier message rather than a raw "HTTP 404" string.
    const error = new Error(`HTTP ${res.status} — ${res.statusText}`)
    error.status = res.status
    throw error
  }

  const blob = await res.blob()
  const blobUrl = URL.createObjectURL(blob)
  cache[cacheKey] = blobUrl
  return blobUrl
}

/**
 * Accurate page count for an in-memory PDF blob URL via pdfjs-dist.
 *
 * Loaded lazily so the ~300KB parser only ships when a PDF is opened.
 * We use the legacy build (no worker) and disable the worker explicitly —
 * we only need `numPages`, so synchronous parsing on the main thread is fine
 * and avoids the worker-loader configuration cost in Vite.
 *
 * Returns 0 if parsing fails, in which case the caller falls back to
 * unbounded navigation.
 */
let _pdfjsLib = null
async function loadPdfjs() {
  if (_pdfjsLib) return _pdfjsLib
  const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs')
  // Vite resolves `?url` to a hashed asset URL at build time and to the dev
  // server path during `vite dev`. Without a real worker URL pdfjs falls back
  // to a fake worker that fails on some PDFs (returning 0 → Next stays
  // enabled past the last page).
  const workerUrl = (await import('pdfjs-dist/legacy/build/pdf.worker.mjs?url')).default
  pdfjs.GlobalWorkerOptions.workerSrc = workerUrl
  _pdfjsLib = pdfjs
  return pdfjs
}

async function countPdfPages(blobUrl) {
  try {
    const pdfjs = await loadPdfjs()
    const loadingTask = pdfjs.getDocument({ url: blobUrl, isEvalSupported: false })
    const pdf = await loadingTask.promise
    const n = pdf.numPages || 0
    try { await pdf.destroy() } catch { /* noop */ }
    return n
  } catch (err) {
    console.warn('[DocumentViewer] PDF page count failed:', err)
    return 0
  }
}

/**
 * DocumentViewer — split-pane document preview panel.
 *
 * Props:
 *   doc       {object}   { documentId, filename, pageNumber, mimeType }
 *   onClose   {function} Called when the X button is pressed
 *
 * Zoom / page navigation:
 *   - PDFs delegate to the browser's native PDF viewer via the URL fragment
 *     (`#page=N&zoom=ZZ` is honoured by Chromium, Edge and Firefox). Changing
 *     either value bumps the iframe's `key`, forcing the viewer to re-read
 *     the cached blob with the new params.
 *   - DOCX previews are rendered as HTML (mammoth → static markup) and zoomed
 *     via a CSS transform on a wrapper div. The iframe itself is fully
 *     sandboxed (no `allow-*` tokens) so the embedded HTML is strictly
 *     read-only — no scripts, forms, or top-level navigation can run.
 */
// Viewer zoom range, per US-10.
const ZOOM_MIN = 50
const ZOOM_MAX = 200
const ZOOM_STEP = 15
const ZOOM_DEFAULT = 100

export default function DocumentViewer({ doc, onClose }) {
  const { isArabic } = useLanguage()
  const [zoom, setZoom] = useState(ZOOM_DEFAULT)
  const [currentPage, setCurrentPage] = useState(doc?.pageNumber || 1)
  const [blobUrl, setBlobUrl] = useState(null)
  const [loadState, setLoadState] = useState('loading') // 'loading' | 'ready' | 'error' | 'gone'
  const [errorMsg, setErrorMsg] = useState('')
  const [downloadError, setDownloadError] = useState('')
  const [isDownloading, setIsDownloading] = useState(false)
  // 0 = unknown (count probe still running or non-PDF) → fall back to
  // unbounded navigation; the browser's native PDF viewer clamps anyway.
  const [pageCount, setPageCount] = useState(0)
  const blobCacheRef = useRef({})

  const isPdf = (doc?.mimeType || '').includes('pdf') ||
    (doc?.filename || '').toLowerCase().endsWith('.pdf')
  const isDocx = !isPdf

  // Load (or re-load) the document whenever the source changes.
  // Local-blob mode: if `doc.blobUrl` is provided, the caller already has the
  // file in memory (e.g. fresh upload kept in a local Map). Use it directly
  // and skip the server fetch — useful for immediate previews while the
  // server-backed copy is still processing.
  useEffect(() => {
    if (doc?.blobUrl) {
      setBlobUrl(doc.blobUrl)
      setLoadState('ready')
      return
    }
    if (!doc?.documentId) return

    setLoadState('loading')
    setBlobUrl(null)
    setPageCount(0) // Reset immediately so the clamp effect never fires against the old doc's count

    fetchDocumentBlob(doc.documentId, isDocx, blobCacheRef.current, doc?.apiBase)
      .then(url => {
        setBlobUrl(url)
        setLoadState('ready')
      })
      .catch(err => {
        // 404 ⇒ the document was deleted (or its access was revoked); show
        // the user a clear "no longer available" state instead of a raw HTTP
        // error. Everything else falls through to the generic error overlay.
        if (err?.status === 404) {
          setLoadState('gone')
          return
        }
        setErrorMsg(err.message || 'Failed to load document')
        setLoadState('error')
      })
  }, [doc?.documentId, doc?.blobUrl, doc?.apiBase, isDocx])

  // Sync currentPage when the caller passes a new pageNumber (e.g. user
  // clicks a different citation for the same document). jumpToken is in the
  // deps so re-clicking the *same* citation after the user has manually
  // paged elsewhere still snaps back to the cited page.
  useEffect(() => {
    if (doc?.pageNumber) setCurrentPage(doc.pageNumber)
  }, [doc?.pageNumber, doc?.documentId, doc?.jumpToken])

  // Reset zoom on document switch so each new doc opens at 100%.
  useEffect(() => {
    setZoom(100)
  }, [doc?.documentId])

  // Probe the PDF byte stream for its page count so the Next button can be
  // disabled at the last page. Skipped for DOCX (rendered as a single HTML
  // scroll), or when the blob URL isn't ready yet.
  // Clamping is done here — after we have the real count for *this* document —
  // instead of in a separate effect, which could fire with a stale count from
  // the previous document and snap the page to the wrong number.
  useEffect(() => {
    if (!isPdf || !blobUrl) {
      setPageCount(0)
      return
    }
    let cancelled = false
    countPdfPages(blobUrl).then((n) => {
      if (!cancelled) {
        setPageCount(n)
        if (n > 0) setCurrentPage(p => (p > n ? n : p))
      }
    })
    return () => { cancelled = true }
  }, [isPdf, blobUrl])

  // Revoke cached blob URLs when the viewer unmounts to avoid leaks.
  useEffect(() => {
    const cache = blobCacheRef.current
    return () => {
      Object.values(cache).forEach(url => {
        try { URL.revokeObjectURL(url) } catch { /* noop */ }
      })
    }
  }, [])

  // All toolbar handlers swallow propagation so a stray bubble-up can't reach
  // an ancestor click listener (e.g. modal overlay close, sidebar New Chat
  // hidden under the route viewport from App's optical-centering shift, etc.)
  // US-10 specifies a 50%–200% range; the floor was 40%, one step past spec
  // (BUG-C08). Named so the clamp and the button's disabled test cannot drift.
  const handleZoomIn  = useCallback((e) => { e?.stopPropagation?.(); setZoom(z => Math.min(ZOOM_MAX, z + ZOOM_STEP)) }, [])
  const handleZoomOut = useCallback((e) => { e?.stopPropagation?.(); setZoom(z => Math.max(ZOOM_MIN, z - ZOOM_STEP)) }, [])
  const handleZoomFit = useCallback((e) => { e?.stopPropagation?.(); setZoom(ZOOM_DEFAULT) }, [])

  const handlePrevPage = useCallback((e) => {
    e?.stopPropagation?.()
    setCurrentPage(p => Math.max(1, p - 1))
  }, [])

  const handleNextPage = useCallback((e) => {
    e?.stopPropagation?.()
    setCurrentPage(p => {
      // Clamp to the detected page count so the Next button can't run off
      // past the last page (TC fix — previously unbounded).
      if (pageCount > 0) return Math.min(pageCount, p + 1)
      return p + 1
    })
  }, [pageCount])

  // Editable page input — local string state so the user can clear the field
  // and type a multi-digit number without the value snapping back mid-edit.
  // Commit happens on Enter or blur; an out-of-range entry clamps silently.
  const [pageInputValue, setPageInputValue] = useState(String(currentPage))
  const [pageInputFocused, setPageInputFocused] = useState(false)

  // Keep the visible input in sync when the page changes from elsewhere
  // (citation click, Prev/Next button, clamp-to-end effect) — but only while
  // the user isn't actively typing into it.
  useEffect(() => {
    if (!pageInputFocused) setPageInputValue(String(currentPage))
  }, [currentPage, pageInputFocused])

  const commitPageInput = useCallback(() => {
    const parsed = parseInt(pageInputValue, 10)
    if (!Number.isFinite(parsed) || parsed < 1) {
      setPageInputValue(String(currentPage))
      return
    }
    const clamped = pageCount > 0 ? Math.min(parsed, pageCount) : parsed
    setCurrentPage(clamped)
    setPageInputValue(String(clamped))
  }, [pageInputValue, pageCount, currentPage])

  const handlePageInputChange = useCallback((e) => {
    // Strip everything except digits so the iframe key (which embeds the page)
    // can't get a stray character and break the page= fragment.
    const digits = e.target.value.replace(/\D/g, '')
    setPageInputValue(digits)
  }, [])

  const handlePageInputKeyDown = useCallback((e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      commitPageInput()
      e.currentTarget.blur()
    } else if (e.key === 'Escape') {
      e.preventDefault()
      setPageInputValue(String(currentPage))
      e.currentTarget.blur()
    }
  }, [commitPageInput, currentPage])

  const handleOpenNewTab = useCallback((e) => {
    e?.stopPropagation?.()
    if (!blobUrl) return
    const target = isPdf ? `${blobUrl}#page=${currentPage}&zoom=${zoom}` : blobUrl
    window.open(target, '_blank', 'noopener,noreferrer')
  }, [blobUrl, isPdf, currentPage, zoom])

  const handleDownload = useCallback(async (e) => {
    e?.stopPropagation?.()
    if (isDownloading) return
    if (!doc?.documentId && !doc?.blobUrl) return
    setDownloadError('')
    setIsDownloading(true)

    // The PDF blob in `blobUrl` is the original file, so we can reuse it
    // directly and skip a re-fetch. For DOCX, `blobUrl` points at the
    // mammoth-rendered HTML preview, so we have to refetch the raw file.
    // Local-blob mode (doc.blobUrl set): the caller owns the original file,
    // use it directly — there's no server copy to re-fetch anyway.
    let downloadUrl = null
    let createdLocalUrl = false

    try {
      if (doc?.blobUrl) {
        downloadUrl = doc.blobUrl
      } else if (isPdf && blobUrl) {
        downloadUrl = blobUrl
      } else {
        const token = getStoredToken?.() || ''
        const base = doc?.apiBase || API_BASE
        const apiUrl = `${base}/serve?document_id=${encodeURIComponent(doc.documentId)}&download=1`
        const res = await fetch(apiUrl, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
        if (!res.ok) {
          throw new Error(`Server returned ${res.status} ${res.statusText || ''}`.trim())
        }
        const blob = await res.blob()
        downloadUrl = URL.createObjectURL(blob)
        createdLocalUrl = true
      }

      // Append the anchor to the DOM before clicking — Firefox and Safari
      // ignore programmatic .click() on detached elements.
      const a = document.createElement('a')
      a.href = downloadUrl
      a.download = doc.filename || 'document'
      a.rel = 'noopener'
      a.style.display = 'none'
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)

      if (createdLocalUrl) {
        setTimeout(() => URL.revokeObjectURL(downloadUrl), 10000)
      }
    } catch (err) {
      console.warn('Download failed:', err)
      setDownloadError(err?.message || 'Download failed')
    } finally {
      setIsDownloading(false)
    }
  }, [doc?.documentId, doc?.filename, doc?.blobUrl, doc?.apiBase, blobUrl, isPdf, isDownloading])

  // Auto-clear the inline error after a few seconds.
  useEffect(() => {
    if (!downloadError) return
    const t = setTimeout(() => setDownloadError(''), 4500)
    return () => clearTimeout(t)
  }, [downloadError])

  if (!doc) return null

  const displayName = doc.filename || 'Document'
  // toolbar=0 + navpanes=0 hides Chrome/Edge's built-in PDF chrome so our
  // custom toolbar isn't doubled up. Firefox ignores these params (it always
  // shows its native toolbar); switch to <embed type="application/pdf"> if
  // Firefox parity becomes a requirement.
  const pdfFragment = isPdf
    ? `#toolbar=0&navpanes=0&page=${currentPage}&zoom=${zoom}`
    : ''
  const iframeSrc = blobUrl ? `${blobUrl}${pdfFragment}` : ''
  const docxScale = zoom / 100

  return (
    <div className={styles.viewer} role="complementary" aria-label="Document Viewer">
      <div className={styles.toolbar}>
        <div className={styles.toolbarLeft}>
          <span className={styles.fileIcon}>
            <i className={`fas ${isPdf ? 'fa-file-pdf' : 'fa-file-word'}`} />
          </span>
          <span className={styles.fileName} title={displayName}>{displayName}</span>
        </div>

        <div className={styles.toolbarCenter}>
          {isPdf && loadState === 'ready' && (
            <>
              <button
                type="button"
                className={`${styles.toolBtn} ${styles.toolBtnTier3}`}
                onClick={handlePrevPage}
                title="Previous page"
                aria-label="Previous page"
                disabled={currentPage <= 1}
              >
                <i className={`fas ${isArabic ? 'fa-chevron-right' : 'fa-chevron-left'}`} />
              </button>
              <span className={styles.pageInfo} aria-live="polite">
                <span className={styles.pageInfoLabel}>Page</span>
                <input
                  className={styles.pageInput}
                  type="text"
                  inputMode="numeric"
                  pattern="[0-9]*"
                  value={pageInputValue}
                  onChange={handlePageInputChange}
                  onKeyDown={handlePageInputKeyDown}
                  onFocus={(e) => {
                    setPageInputFocused(true)
                    e.target.select()
                  }}
                  onBlur={() => {
                    setPageInputFocused(false)
                    commitPageInput()
                  }}
                  aria-label="Page number — type and press Enter to jump"
                />
                {pageCount > 0 && <span className={styles.pageInfoTotal}>/ {pageCount}</span>}
              </span>
              <button
                type="button"
                className={`${styles.toolBtn} ${styles.toolBtnTier3}`}
                onClick={handleNextPage}
                title="Next page"
                aria-label="Next page"
                disabled={pageCount > 0 && currentPage >= pageCount}
              >
                <i className={`fas ${isArabic ? 'fa-chevron-left' : 'fa-chevron-right'}`} />
              </button>
            </>
          )}
        </div>

        <div className={styles.toolbarRight}>
          <button
            type="button"
            className={styles.toolBtn}
            onClick={handleZoomOut}
            title="Zoom out"
            aria-label="Zoom out"
            disabled={loadState !== 'ready' || zoom <= ZOOM_MIN}
          >
            <i className="fas fa-magnifying-glass-minus" aria-hidden="true" />
          </button>
          <span className={styles.zoomLabel}>{zoom}%</span>
          <button
            type="button"
            className={styles.toolBtn}
            onClick={handleZoomIn}
            title="Zoom in"
            aria-label="Zoom in"
            disabled={loadState !== 'ready' || zoom >= ZOOM_MAX}
          >
            <i className="fas fa-magnifying-glass-plus" aria-hidden="true" />
          </button>
          <button
            type="button"
            className={`${styles.toolBtn} ${styles.toolBtnTier1} ${zoom === 100 ? styles.toolBtnActive : ''}`}
            onClick={handleZoomFit}
            title="Reset zoom"
            aria-label="Reset zoom"
            disabled={loadState !== 'ready'}
          >
            <i className="fas fa-expand" aria-hidden="true" />
          </button>

          <div className={styles.toolbarDivider} />

          <button
            type="button"
            className={`${styles.toolBtn} ${styles.toolBtnTier2}`}
            onClick={handleDownload}
            title={downloadError || (isDownloading ? 'Downloading…' : 'Download')}
            aria-label="Download document"
            disabled={!doc?.documentId || isDownloading || loadState !== 'ready'}
          >
            <i className={`fas ${isDownloading ? 'fa-spinner fa-spin' : 'fa-download'}`} />
          </button>

          <button
            type="button"
            className={`${styles.toolBtn} ${styles.toolBtnTier1}`}
            onClick={handleOpenNewTab}
            title="Open in new tab"
            aria-label="Open document in new tab"
            disabled={loadState !== 'ready'}
          >
            <i className="fas fa-external-link-alt" aria-hidden="true" />
          </button>

          <div className={styles.toolbarDivider} />

          <button
            type="button"
            className={`${styles.toolBtn} ${styles.closeBtnTool}`}
            onClick={(e) => { e.stopPropagation(); onClose?.() }}
            title="Close viewer"
            aria-label="Close document viewer"
          >
            <i className="fas fa-xmark" aria-hidden="true" />
          </button>
        </div>
      </div>

      {downloadError && (
        <div className={styles.downloadError} role="alert">
          <i className="fas fa-circle-exclamation" aria-hidden="true" />
          <span>Download failed — {downloadError}</span>
        </div>
      )}

      <div className={styles.frameWrap}>
        {loadState === 'loading' && (
          <div className={styles.loadingOverlay}>
            <div className={styles.loadingSpinner} />
            <span>{isDocx ? 'Converting document…' : 'Loading document…'}</span>
          </div>
        )}

        {loadState === 'error' && (
          <div className={styles.errorOverlay}>
            <i className="fas fa-circle-exclamation" aria-hidden="true" />
            <p>{isArabic ? 'تعذّر تحميل المستند' : 'Failed to load document'}</p>
            <p className={styles.errorDetail}>{errorMsg}</p>
          </div>
        )}

        {loadState === 'gone' && (
          <div className={styles.errorOverlay}>
            <i className="fas fa-circle-info" aria-hidden="true" />
            <p>{isArabic ? 'هذا المستند لم يعد متاحاً' : 'This document is no longer available'}</p>
            <p className={styles.errorDetail}>
              {isArabic
                ? 'تمّ حذف المستند من قاعدة المعارف. يُحتفظ بسجل المحادثة، لكن لا يمكن فتح الملف.'
                : 'The document was deleted from the knowledge base. The chat history is preserved, but the file can no longer be opened.'}
            </p>
          </div>
        )}

        {loadState === 'ready' && blobUrl && (
          isPdf ? (
            // Native PDF viewer: page + zoom flow through the URL fragment.
            // Bumping the key on every change forces a re-read so the
            // built-in viewer applies the new params.
            <iframe
              key={`${blobUrl}|p=${currentPage}|z=${zoom}`}
              src={iframeSrc}
              title={displayName}
              className={styles.iframe}
              aria-label={`PDF viewer: ${displayName}`}
            />
          ) : (
            // DOCX → mammoth-converted HTML. Fully sandboxed iframe = no
            // scripts, no forms, no top-level navigation. Zoom via the CSS
            // `zoom` property so the scroll container sees the scaled
            // footprint (transform: scale only repaints, leaving overflow
            // unreachable).
            <div
              className={styles.docxScaler}
              style={{ zoom: docxScale }}
            >
              <iframe
                key={blobUrl}
                src={blobUrl}
                title={displayName}
                className={styles.iframe}
                sandbox=""
                aria-label={`Document viewer: ${displayName}`}
              />
            </div>
          )
        )}
      </div>
    </div>
  )
}
