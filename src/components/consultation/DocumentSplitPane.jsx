import { useCallback, useEffect, useRef, useState, lazy, Suspense } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import styles from './DocumentSplitPane.module.css'

const DocumentViewer = lazy(() => import('./DocumentViewer'))

/**
 * DocumentSplitPane — wraps chat content on the left and a lazy-loaded
 * DocumentViewer on the right when `doc` is set. Provides a draggable
 * splitter (LTR + RTL aware), keyboard resize, and persists the ratio.
 *
 * Tells the App shell about its open/closed state via the `doc-viewer-state`
 * window event so optical-centering can be disabled while split. The split
 * key namespaces the persisted ratio per agent.
 *
 * Props:
 *   children {ReactNode}           Chat content (rendered on the left in LTR)
 *   doc      {object | null}       { documentId?, blobUrl?, filename, mimeType?, pageNumber? }
 *   onClose  {function}            Called by the viewer's X button
 *   splitKey {string}              localStorage key suffix (e.g. 'assistant')
 */
export default function DocumentSplitPane({ children, doc, onClose, splitKey = 'default' }) {
  const { isArabic } = useLanguage()
  const hasOpenDoc = !!doc

  const storageKey = `docViewerSplit:${splitKey}`

  const [splitRatio, setSplitRatio] = useState(() => {
    const v = parseFloat(localStorage.getItem(storageKey))
    return v >= 0.25 && v <= 0.75 ? v : 0.5
  })
  const containerRef = useRef(null)
  // Active pointerId while the splitter is being dragged. Tracked by id so a
  // second pointer landing on the splitter mid-drag can't hijack the gesture.
  const draggingPointerRef = useRef(null)

  useEffect(() => {
    localStorage.setItem(storageKey, String(splitRatio))
  }, [splitRatio, storageKey])

  useEffect(() => {
    window.dispatchEvent(new CustomEvent('doc-viewer-state', { detail: hasOpenDoc }))
    return () => {
      if (hasOpenDoc) {
        window.dispatchEvent(new CustomEvent('doc-viewer-state', { detail: false }))
      }
    }
  }, [hasOpenDoc])

  const handlePointerDown = useCallback((event) => {
    if (!containerRef.current) return
    event.preventDefault()

    // Two layers of defense against the PDF iframe (separate browsing context)
    // hijacking the gesture:
    //
    //   1. CSS — adding the .dragging class makes both panes pointer-events:
    //      none for the duration of the drag. The iframe stops being a hit
    //      target, so events propagate to the parent document instead of
    //      being trapped inside the iframe's window.
    //
    //   2. Window listeners — element-level onPointerMove on the splitter
    //      can't fire when the cursor isn't over the splitter. Listening at
    //      the window level catches every move regardless of cursor location,
    //      since events have already escaped the iframe thanks to layer 1.
    //
    // setPointerCapture was tried first but is unreliable across iframe
    // boundaries in some Chromium versions — every split-pane library
    // (react-split-pane, allotment, react-resizable-panels) uses this CSS +
    // window-listener combination instead.
    draggingPointerRef.current = event.pointerId
    containerRef.current.classList.add(styles.dragging)
    document.body.style.userSelect = 'none'
    document.body.style.cursor = 'col-resize'

    const onMove = (ev) => {
      if (draggingPointerRef.current !== ev.pointerId || !containerRef.current) return
      const rect = containerRef.current.getBoundingClientRect()
      const x = ev.clientX - rect.left
      const raw = rect.width > 0 ? x / rect.width : 0.5
      const ratio = isArabic ? 1 - raw : raw
      setSplitRatio(Math.max(0.25, Math.min(0.75, ratio)))
    }
    const onUp = (ev) => {
      if (draggingPointerRef.current !== ev.pointerId) return
      draggingPointerRef.current = null
      containerRef.current?.classList.remove(styles.dragging)
      document.body.style.userSelect = ''
      document.body.style.cursor = ''
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
  }, [isArabic])

  const handleKeyDown = useCallback((event) => {
    const step = 0.04
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      setSplitRatio((r) => Math.max(0.25, Math.min(0.75, r + (isArabic ? step : -step))))
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      setSplitRatio((r) => Math.max(0.25, Math.min(0.75, r + (isArabic ? -step : step))))
    } else if (event.key === 'Home') {
      event.preventDefault()
      setSplitRatio(0.5)
    }
  }, [isArabic])

  return (
    <div
      ref={containerRef}
      className={`${styles.container} ${hasOpenDoc ? styles.split : ''}`}
      style={hasOpenDoc ? {
        '--split-chat': `${(splitRatio * 100).toFixed(2)}%`,
        '--split-viewer': `${((1 - splitRatio) * 100).toFixed(2)}%`,
      } : undefined}
    >
      <div className={styles.chatPane}>
        {children}
      </div>

      {hasOpenDoc && (
        // Outer .splitter just holds the visual full-height divider line.
        // The inner .splitterHandle is the only interactive hit-zone — sized
        // to match the document toolbar height — so the drag gesture can't
        // start over the iframe area where missed pointerup events were
        // leaving the col-resize cursor stuck.
        <div className={styles.splitter} aria-hidden="true">
          <div
            className={styles.splitterHandle}
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize document preview"
            aria-valuemin={25}
            aria-valuemax={75}
            aria-valuenow={Math.round(splitRatio * 100)}
            tabIndex={0}
            onPointerDown={handlePointerDown}
            onKeyDown={handleKeyDown}
          />
        </div>
      )}

      {hasOpenDoc && (
        <div className={styles.viewerPane}>
          <Suspense fallback={
            <div className={styles.viewerLoading}>
              <div className={styles.viewerLoadingSpinner} />
              <span>Loading viewer…</span>
            </div>
          }>
            <DocumentViewer doc={doc} onClose={onClose} />
          </Suspense>
        </div>
      )}

      {/* Full-container transparent overlay shown only while dragging. Buries
          the PDF iframe beneath an empty div so the iframe can't intercept
          pointer events as a separate browsing context — events hit the
          overlay (no handler) and bubble to the window-level move listener.
          Without this, pointer-events:none on the iframe's parent is
          unreliable across browsers because iframes don't always inherit it. */}
      {hasOpenDoc && (
        <div className={styles.dragOverlay} aria-hidden="true" />
      )}
    </div>
  )
}
