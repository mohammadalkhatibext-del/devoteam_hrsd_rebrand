import { useEffect, useState, useCallback, useRef, lazy, Suspense } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useRagChat } from '@/hooks/useRagChat'
import { useSpeech } from '@/hooks/useSpeech'
import ChatMessages from '@/components/chat/ChatMessages'
import ChatInput from '@/components/chat/ChatInput'
import AttachmentBar from '@/components/chat/AttachmentBar'
import SpeechErrorBanner from '@/components/chat/SpeechErrorBanner'
import { readAllChatThreads, subscribeChatHistory } from '@/services/chatHistory'
import { useLanguage } from '@/context/LanguageContext'
import { useAuth } from '@/context/AuthContext'
import ConsultationUploadModal from '@/components/consultation/ConsultationUploadModal'
import MyDocumentsPanel from '@/components/consultation/MyDocumentsPanel'
import { hasDraggedFiles } from '@/utils/documentFiles'
import { notifyRagUpload } from '@/services/api'
import { readPendingUploads, writePendingUploads } from '@/services/pendingUploads'
import styles from '@/app/consultation-agent/page.module.css'

// Lazy-load the DocumentViewer so its bundle doesn't inflate the initial chat load.
const DocumentViewer = lazy(() => import('@/components/consultation/DocumentViewer'))

/* -- RAG processing step definitions -------------------------------- */

const RAG_STEPS = [
  { key: 'ragStepUploading', pct: 20 },
  { key: 'ragStepChunking', pct: 50 },
  { key: 'ragStepEmbedding', pct: 75 },
  { key: 'ragStepIndexing', pct: 90 },
  { key: 'ragStepReady', pct: 100 },
]

// Mirror of Home's guard — demo accounts named "User" shouldn't surface as
// "Good afternoon, User". Keep the two heroes' greeting treatment identical.
const GENERIC_FIRST_NAMES = new Set(['user', 'admin', 'guest', 'test', 'demo'])

/* -- Component ------------------------------------------------------ */

export default function ConsultationAgentPage() {
  const { language, isArabic, strings } = useLanguage()
  const { username } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const [chatThreads, setChatThreads] = useState(() => readAllChatThreads())
  const [inputResetKey, setInputResetKey] = useState(0)
  const newChatToken = searchParams.get('new')
  // ?thread=<id> restores a specific past conversation; absent = fresh session.
  // Restoration of the last-active thread is handled below via a one-shot
  // mount effect that issues a single setSearchParams. Reading localStorage
  // here would feed the hook a stale thread id during any same-pathname
  // navigation, causing visible A↔B flashes when switching between two
  // chats in the same agent.
  const routeThreadId = newChatToken ? null : (searchParams.get('thread') || null)
  const { messages, sendMessage, isLoading, clearMessages, addFileCard, threadId: activeThreadId, stop, regenerate } = useRagChat({ threadId: routeThreadId })
  const {
    sttSupported, isListening, transcript, audioLevel,
    startListening, stopListening,
    speakingMessageId, speak, stopSpeaking,
    ttsError, clearTtsError,
  } = useSpeech()

  const [showUpload, setShowUpload] = useState(false)
  const [prefillUploadFiles, setPrefillUploadFiles] = useState([])
  const [isFileDragActive, setIsFileDragActive] = useState(false)
  const pageDragDepthRef = useRef(0)

  // Sources panel (the third bubble). Collapse state persists across sessions;
  // the refresh token forces the panel to refetch the library after an upload.
  const [sourcesCollapsed, setSourcesCollapsed] = useState(() => {
    try { return localStorage.getItem('consultSourcesCollapsed') === '1' } catch { return false }
  })
  const [docsRefreshToken, setDocsRefreshToken] = useState(0)

  useEffect(() => {
    try { localStorage.setItem('consultSourcesCollapsed', sourcesCollapsed ? '1' : '0') } catch { /* non-critical */ }
  }, [sourcesCollapsed])

  // Help-tooltip trigger (top-right of the page). Hover opens it on pointer
  // devices; clicking pins it open so keyboard / touch users get the same UI.
  // Click-outside and Escape both dismiss.
  const [tipOpen, setTipOpen] = useState(false)
  const [tipPinned, setTipPinned] = useState(false)
  const tipRef = useRef(null)
  useEffect(() => {
    if (!tipOpen) return
    const onDocClick = (e) => {
      if (tipRef.current && !tipRef.current.contains(e.target)) {
        setTipOpen(false)
        setTipPinned(false)
      }
    }
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setTipOpen(false)
        setTipPinned(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [tipOpen])

  // Scope selection (persisted between uploads)
  const [scope, setScope] = useState('public')

  // Uploaded documents tracking — hydrated from localStorage so a pending
  // upload survives chat-thread switches and tab reloads. Cleared on send / X.
  const [trackedDocs, setTrackedDocs] = useState(() => readPendingUploads('consultation'))

  // Document viewer split-pane state
  const [openDoc, setOpenDoc] = useState(null) // { documentId, filename, pageNumber, mimeType }
  const hasOpenDoc = !!openDoc

  // User-resizable split. Ratio = chat-pane share of the page width (0.25–0.75).
  // Persisted so it sticks across page reloads.
  const [splitRatio, setSplitRatio] = useState(() => {
    const v = parseFloat(localStorage.getItem('docViewerSplit'))
    return v >= 0.25 && v <= 0.75 ? v : 0.5
  })
  const pageRef = useRef(null)
  const isDraggingSplitterRef = useRef(false)

  useEffect(() => {
    localStorage.setItem('docViewerSplit', String(splitRatio))
  }, [splitRatio])

  // The page is always multi-pane now (chat + sources, or chat + document
  // viewer), so optical-centering must stay off for the whole route — applying
  // it would shove the chat pane's leading edge under the collapsed sidebar and
  // clip text / capture clicks. Signal the App shell once on mount.
  useEffect(() => {
    window.dispatchEvent(new CustomEvent('doc-viewer-state', { detail: true }))
    return () => window.dispatchEvent(new CustomEvent('doc-viewer-state', { detail: false }))
  }, [])

  const handleSplitterPointerDown = useCallback((event) => {
    if (!pageRef.current) return
    event.preventDefault()
    isDraggingSplitterRef.current = true
    document.body.style.userSelect = 'none'
    document.body.style.cursor = 'col-resize'

    const onMove = (ev) => {
      if (!isDraggingSplitterRef.current || !pageRef.current) return
      const rect = pageRef.current.getBoundingClientRect()
      const x = ev.clientX - rect.left
      const raw = rect.width > 0 ? x / rect.width : 0.5
      // In RTL the chat pane is on the right, so the gesture is mirrored.
      const ratio = isArabic ? 1 - raw : raw
      setSplitRatio(Math.max(0.25, Math.min(0.75, ratio)))
    }
    const onUp = () => {
      isDraggingSplitterRef.current = false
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

  const handleSplitterKeyDown = useCallback((event) => {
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

  const openUploadedDoc = useCallback((doc) => {
    const encoded = encodeDocumentId(doc?.documentId)
    if (!encoded) return
    setOpenDoc({
      documentId: encoded,
      filename: doc?.name || 'Document',
      pageNumber: 1,
      mimeType: null,
    })
  }, [])

  const handleCitationClick = useCallback((source) => {
    setOpenDoc({
      documentId: source.documentId,
      filename: source.filename || source.source,
      pageNumber: source.pageNumber || 1,
      mimeType: source.mimeType || null,
      // Unique per click so re-clicking the same citation after the user has
      // paged elsewhere still snaps the viewer back to the cited page.
      jumpToken: Date.now(),
    })
  }, [])

  const handleCloseViewer = useCallback(() => {
    setOpenDoc(null)
  }, [])

  const isWelcomeOnly = messages.length === 0 || (messages.length === 1 && messages[0].id === 'welcome')

  const greeting = getTimeGreeting(language)
  const rawFirstName = String(username || '').trim().split(/\s+/)[0] || ''
  const firstName = rawFirstName && !GENERIC_FIRST_NAMES.has(rawFirstName.toLowerCase()) ? rawFirstName : ''
  const greetingLine = firstName
    ? `${greeting}${language === 'ar' ? '،' : ','} ${firstName}`
    : greeting
  const titleThreadId = activeThreadId || routeThreadId
  const storedTitle = resolveStoredTitle(chatThreads, titleThreadId)
  const conversationTitle = storedTitle || deriveConversationTitle(messages, strings.consultationConversationTitle)

  useEffect(() => {
    return subscribeChatHistory(() => {
      setChatThreads(readAllChatThreads())
    })
  }, [])

  const openUploadModal = useCallback((files = []) => {
    setPrefillUploadFiles(Array.from(files || []))
    setShowUpload(true)
  }, [])

  const closeUploadModal = useCallback(() => {
    setShowUpload(false)
    setPrefillUploadFiles([])
  }, [])

  // -- New chat reset --
  // The startDoc param (set by My Documents → Start chat) seeds the new
  // thread with an existing, already-indexed document so the user can chat
  // about it without re-uploading.
  useEffect(() => {
    if (!newChatToken) return
    localStorage.removeItem('draft:consultation')
    setInputResetKey(k => k + 1)
    clearMessages()
    setTrackedDocs([])

    const startDoc = searchParams.get('startDoc')
    const startDocScope = searchParams.get('startDocScope')

    const nextParams = new URLSearchParams(searchParams)
    nextParams.delete('new')
    nextParams.delete('thread')
    nextParams.delete('startDoc')
    nextParams.delete('startDocScope')
    setSearchParams(nextParams, { replace: true })

    if (startDoc) {
      // Seed the chat with the existing document. addFileCard generates a
      // thread id and adds the file_card to messages; notifyRagUpload
      // persists it so a refresh keeps the context anchored. We tag the
      // tracked-docs row as already-complete (no fake progress simulation
      // for an already-indexed file).
      if (startDocScope) {
        setScope(startDocScope)
      }
      const threadId = addFileCard(startDoc)
      if (threadId) {
        notifyRagUpload(threadId, startDoc).catch(() => {/* non-critical */})
      }
      setTrackedDocs([{
        id: `seeded-${Date.now()}`,
        name: startDoc,
        ok: true,
        chunks: 0,
        scope: startDocScope || 'public',
        stepIndex: RAG_STEPS.length - 1,
      }])
    }
  }, [newChatToken, clearMessages, searchParams, setSearchParams, addFileCard])

  // ── Active-thread → URL (only when a brand-new thread is born) ─────
  // The hook creates a thread id the instant the user fires the first
  // prompt; mirror that into the URL once so the user can refresh / share
  // / browser-back to the same chat. Skipped when the URL already has a
  // thread — re-pushing would fight sidebar clicks that change the URL
  // mid-flight.
  //
  // The URL is the SOLE source of restoration. Visiting bare /consultation-
  // agent (no ?thread=) always yields a fresh welcome — we don't read from
  // localStorage to silently reopen a stale chat from a previous session.
  const lastPushedThreadRef = useRef(null)
  useEffect(() => {
    if (!activeThreadId) return
    if (newChatToken) return
    if (lastPushedThreadRef.current === activeThreadId) return
    const urlThread = searchParams.get('thread')
    if (urlThread === activeThreadId) {
      lastPushedThreadRef.current = activeThreadId
      return
    }
    if (urlThread) return
    const nextParams = new URLSearchParams(searchParams)
    nextParams.set('thread', activeThreadId)
    setSearchParams(nextParams, { replace: true })
    lastPushedThreadRef.current = activeThreadId
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeThreadId, newChatToken])

  // -- Persist tracked docs across navigation / reloads --
  // The green bar represents pending uploads only — sent files live in the
  // conversation as file-card messages and should not re-appear here.
  // Mid-simulation rows aren't persisted: the setTimeout chain dies on
  // remount, so they would appear stuck. The backend upload itself already
  // succeeded by the time a doc reaches trackedDocs.
  useEffect(() => {
    const persistable = trackedDocs.filter(d =>
      d.stepIndex === -1 || d.stepIndex === RAG_STEPS.length - 1
    )
    writePendingUploads('consultation', persistable)
  }, [trackedDocs])

  // -- Mic toggle --
  const handleMicToggle = useCallback(() => {
    if (isListening) {
      stopListening()
    } else {
      stopSpeaking()
      startListening()
    }
  }, [isListening, startListening, stopListening, stopSpeaking])

  const handlePageDragEnter = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    if (showUpload) return
    pageDragDepthRef.current += 1
    setIsFileDragActive(true)
  }, [showUpload])

  const handlePageDragOver = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
    if (showUpload) return
    if (!isFileDragActive) {
      setIsFileDragActive(true)
    }
  }, [isFileDragActive, showUpload])

  const handlePageDragLeave = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    if (showUpload) {
      pageDragDepthRef.current = 0
      setIsFileDragActive(false)
      return
    }
    pageDragDepthRef.current = Math.max(0, pageDragDepthRef.current - 1)
    if (pageDragDepthRef.current === 0) {
      setIsFileDragActive(false)
    }
  }, [showUpload])

  const handlePageDrop = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    pageDragDepthRef.current = 0
    setIsFileDragActive(false)
    if (showUpload) return
    const files = Array.from(event.dataTransfer?.files || [])
    if (!files.length) return
    openUploadModal(files)
  }, [openUploadModal, showUpload])

  // -- Simulated RAG processing steps --
  const simulateRagSteps = useCallback((docId) => {
    let stepIdx = 0
    const advance = () => {
      stepIdx += 1
      if (stepIdx >= RAG_STEPS.length) return
      setTrackedDocs((prev) => prev.map((d) => (d.id === docId ? { ...d, stepIndex: stepIdx } : d)))
      if (stepIdx < RAG_STEPS.length - 1) {
        setTimeout(advance, 1200 + Math.random() * 800)
      }
    }
    setTimeout(advance, 1000 + Math.random() * 500)
  }, [])

  // -- Called by the modal when a doc finishes uploading on the backend --
  const handleDocUploaded = useCallback((result) => {
    const id = Math.random().toString(36).slice(2, 9)
    setTrackedDocs((prev) => [
      ...prev,
      {
        id,
        name: result.name,
        ok: result.ok,
        chunks: result.chunks,
        scope: result.scope || scope,
        documentId: result.documentId ?? null,
        stepIndex: result.ok ? 0 : -1,
      },
    ])
    if (result.ok) {
      simulateRagSteps(id)
      // A new source landed in the library — refetch it, and make sure the
      // panel is open so the user can watch it index.
      setDocsRefreshToken((t) => t + 1)
      setSourcesCollapsed(false)
    }
  }, [simulateRagSteps, scope])

  const removeTrackedDoc = useCallback((docId) => {
    setTrackedDocs((prev) => prev.filter((d) => d.id !== docId))
  }, [])

  // -- Sources panel callbacks --
  // Open an already-indexed library document in the in-page side viewer
  // (reuses the citation viewer rather than a new browser tab).
  const handleOpenLibraryDoc = useCallback((doc) => {
    // `doc.document_id` from listMyDocuments is ALREADY the base64url-encoded
    // storage_path the serve endpoint expects — unlike upload/tracked docs,
    // whose `documentId` is the raw storage_path. Going through
    // openUploadedDoc() (which re-encodes) would double-encode it and the
    // serve endpoint would 404, surfacing as "document no longer available".
    if (!doc?.document_id) return
    setOpenDoc({
      documentId: doc.document_id,
      filename: doc.filename || 'Document',
      pageNumber: 1,
      mimeType: null,
      jumpToken: Date.now(),
    })
  }, [])

  // Attach an existing library document as context for the current chat. It
  // joins trackedDocs as an already-complete row, so the next send flushes it
  // into the conversation as a file-card just like a fresh upload.
  const handleUseLibraryDoc = useCallback((doc) => {
    // listMyDocuments hands back an already-encoded document_id; trackedDocs
    // holds the RAW storage_path (the send + open paths encode once at the
    // boundary). Decode here so the chip/open resolve to a single-encoded id.
    const rawId = decodeDocumentId(doc.document_id)
    setTrackedDocs((prev) => {
      if (prev.some((d) => d.documentId === rawId)) return prev
      return [...prev, {
        id: `lib-${doc.document_id}`,
        name: doc.filename,
        ok: true,
        chunks: 0,
        scope: doc.scope || 'public',
        documentId: rawId,
        stepIndex: RAG_STEPS.length - 1,
      }]
    })
    setSourcesCollapsed(false)
  }, [])

  // A library doc was deleted from the panel — drop it from the chat context
  // too. onDocDeleted passes the encoded library id, while trackedDocs stores
  // the raw storage_path, so match against the decoded form.
  const handleLibraryDocDeleted = useCallback((documentId) => {
    const rawId = decodeDocumentId(documentId)
    setTrackedDocs((prev) => prev.filter((d) => d.documentId !== rawId && d.documentId !== documentId))
  }, [])

  // Normalize tracked docs onto the shared AttachmentBar shape so the composer
  // shows the same "documents attached to this chat" strip the AI Assistant
  // does — whether the source arrived via upload or "add to chat".
  const attachmentItems = trackedDocs.map((doc) => {
    const isFail = doc.stepIndex === -1
    const isDone = doc.stepIndex === RAG_STEPS.length - 1
    return {
      id: doc.id,
      name: doc.name,
      status: isFail ? 'error' : isDone ? 'done' : 'uploading',
      progress: isFail || isDone ? 100 : (RAG_STEPS[doc.stepIndex]?.pct ?? 0),
      canOpen: !!(doc.documentId && isDone),
      _doc: doc,
    }
  })

  return (
    <div
      ref={pageRef}
      className={`${styles.page} ${hasOpenDoc ? styles.pageSplit : ''}`}
      dir={isArabic ? 'rtl' : 'ltr'}
      style={hasOpenDoc ? {
        '--split-chat': `${(splitRatio * 100).toFixed(2)}%`,
        '--split-viewer': `${((1 - splitRatio) * 100).toFixed(2)}%`,
      } : undefined}
      onDragEnter={handlePageDragEnter}
      onDragOver={handlePageDragOver}
      onDragLeave={handlePageDragLeave}
      onDrop={handlePageDrop}
    >
      <div className={`${styles.chatPane} ${isWelcomeOnly ? styles.welcomeMode : ''}`}>
      {/* Soft green hero bloom — fades in only on the empty welcome state. */}
      <div className={styles.welcomeGlow} aria-hidden="true" />
      <div className={`${styles.topBar} ${isWelcomeOnly ? styles.topBarBare : ''} anim-enter-fade`}>
        {/* Welcome: the brand lockup sits centered. Once a conversation
            opens it glides to the trailing corner (clear of the leading help
            tip) and the thread title takes the center. */}
        <Link
          to="/assistant"
          className={`${styles.topBarLogoLink} ${isWelcomeOnly ? '' : styles.topBarLogoDocked}`}
          aria-label={strings.navConsultationAgent ?? strings.brandName ?? 'Home'}
          title={strings.navConsultationAgent ?? strings.brandName ?? 'Home'}
        >
          <img
            src="/images/logo/devoteam-primary.svg"
            alt={strings.brandName ?? 'Devoteam'}
            width={1118}
            height={330}
            fetchPriority="high"
            decoding="async"
            draggable={false}
            className={styles.topBarLogo}
          />
        </Link>
        {!isWelcomeOnly && (
          <h2 className={`${styles.conversationTitle} anim-enter-soft`}>
            <span>{conversationTitle}</span>
          </h2>
        )}

        <div
          ref={tipRef}
          className={styles.tipAnchor}
          onMouseEnter={() => setTipOpen(true)}
          onMouseLeave={() => { if (!tipPinned) setTipOpen(false) }}
        >
          <button
            type="button"
            className={styles.tipTrigger}
            aria-label={strings.consultationTipTrigger}
            aria-expanded={tipOpen}
            aria-haspopup="dialog"
            title={strings.consultationTipTrigger}
            onClick={() => {
              if (tipOpen && tipPinned) {
                setTipOpen(false)
                setTipPinned(false)
              } else {
                setTipOpen(true)
                setTipPinned(true)
              }
            }}
            onFocus={() => setTipOpen(true)}
            onBlur={() => { if (!tipPinned) setTipOpen(false) }}
          >
            <i className="fas fa-circle-question" aria-hidden="true" />
          </button>

          {tipOpen && (
            <div
              className={styles.tipPopover}
              role="dialog"
              aria-label={strings.consultationTipTitle}
            >
              <div className={styles.tipPopoverArrow} aria-hidden="true" />
              <div className={styles.tipPopoverTitle}>{strings.consultationTipTitle}</div>
              <p className={styles.tipPopoverIntro}>{strings.consultationTipIntro}</p>
              <ul className={styles.tipPopoverList}>
                <li>
                  <i className="fas fa-file-arrow-up" aria-hidden="true" />
                  <span>{strings.consultationTip1}</span>
                </li>
                <li>
                  <i className="fas fa-comments" aria-hidden="true" />
                  <span>{strings.consultationTip2}</span>
                </li>
                <li>
                  <i className="fas fa-quote-right" aria-hidden="true" />
                  <span>{strings.consultationTip3}</span>
                </li>
                <li>
                  <i className="fas fa-volume-up" aria-hidden="true" />
                  <span>{strings.consultationTip4}</span>
                </li>
              </ul>
            </div>
          )}
        </div>
      </div>

      <div className={styles.chatArea}>
        {isWelcomeOnly ? (
          <section className={styles.welcomeStage}>
            <h1 className={`${styles.welcomeTitle} anim-stagger-1`}>
              {greetingLine}
            </h1>
            <p className={`${styles.welcomeSub} anim-stagger-2`}>
              {strings.consultationSub}
            </p>
          </section>
        ) : (
          <ChatMessages
            messages={messages}
            isLoading={isLoading}
            onSpeak={speak}
            onStopSpeaking={stopSpeaking}
            speakingMessageId={speakingMessageId}
            onCitationClick={handleCitationClick}
            onRetry={regenerate}
          />
        )}
      </div>

      {isFileDragActive && !showUpload && (
        <div className={styles.globalDropOverlay} aria-hidden="true">
          <div className={styles.dropBoxIcon}><i className="fas fa-file-arrow-up" aria-hidden="true" /></div>
          <div className={styles.dropBoxLabel}>{isArabic ? 'أفلت ملفات PDF أو DOCX لرفعها' : 'Drop PDF or DOCX files to upload'}</div>
        </div>
      )}

      <SpeechErrorBanner message={ttsError} onDismiss={clearTtsError} />

      <AttachmentBar
        items={attachmentItems}
        onRemove={removeTrackedDoc}
        onOpen={(item) => openUploadedDoc(item._doc)}
      />

      <ChatInput
        key={inputResetKey}
        onSend={(text) => {
          // Flush every doc whose backend upload succeeded. The RAG_STEPS
          // simulation is purely cosmetic — the upload itself returned
          // documentId synchronously — so requiring the simulation to have
          // hit its final step would drop file_cards whenever the user
          // sends faster than ~8s after upload.
          const toFlush = trackedDocs
            .filter(d => d.ok && d.documentId && d.stepIndex !== -1)
            .map(d => ({ name: d.name, documentId: d.documentId }))
          setTrackedDocs([])
          writePendingUploads('consultation', [])
          sendMessage(text, toFlush)
        }}
        onStop={stop}
        isLoading={isLoading}
        placeholder={trackedDocs.length > 0
          ? (isArabic ? 'اكتب سؤالك حول المستند...' : 'Ask about the document…')
          : strings.consultationPlaceholder}
        draftKey="draft:consultation"
        onAttach={() => openUploadModal()}
        attachTitle={strings.consultationUploadAction}
        isListening={isListening}
        audioLevel={audioLevel}
        transcript={transcript}
        sttSupported={sttSupported}
        onMicToggle={handleMicToggle}
      />

      {/* Grows only in the welcome (empty) state, floating the composer to
          the vertical centre. Collapses (flex-grow 1→0) once the first
          message lands, gliding the input down to the bottom. */}
      <div className={styles.bottomSpacer} aria-hidden="true" />
      </div>

      {/* -- Third bubble: My Documents / sources -- */}
      {/* Yields the trailing space to the document viewer when a source is
          open; otherwise it's the persistent NotebookLM-style sources rail. */}
      {!hasOpenDoc && (
        <MyDocumentsPanel
          collapsed={sourcesCollapsed}
          onToggleCollapsed={() => setSourcesCollapsed((v) => !v)}
          scope={scope}
          onScopeChange={setScope}
          trackedDocs={trackedDocs}
          ragSteps={RAG_STEPS}
          onRemoveTrackedDoc={removeTrackedDoc}
          onOpenTrackedDoc={openUploadedDoc}
          onUploadClick={() => openUploadModal()}
          onOpenDoc={handleOpenLibraryDoc}
          onUseDoc={handleUseLibraryDoc}
          onDocDeleted={handleLibraryDocDeleted}
          refreshToken={docsRefreshToken}
        />
      )}

      {hasOpenDoc && (
        // Outer .splitter holds only the visual full-height divider line.
        // The inner .splitterHandle is the only interactive hit-zone, sized
        // to match the DocumentViewer toolbar — drags can't start over the
        // iframe area, eliminating the missed-pointerup → stuck-cursor bug.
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
            onPointerDown={handleSplitterPointerDown}
            onKeyDown={handleSplitterKeyDown}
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
            <DocumentViewer doc={openDoc} onClose={handleCloseViewer} />
          </Suspense>
        </div>
      )}

      {showUpload && (
        <ConsultationUploadModal
          onClose={closeUploadModal}
          onDocUploaded={handleDocUploaded}
          initialScope={scope}
          initialFiles={prefillUploadFiles}
          onScopeChange={setScope}
        />
      )}
    </div>
  )
}

/* -- Helpers ------------------------------------------------------ */

function getTimeGreeting(language) {
  const h = new Date().getHours()
  if (language === 'ar') {
    if (h < 12) return 'صباح الخير'
    if (h < 17) return 'مساء الخير'
    return 'مساء الخير'
  }
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

function encodeDocumentId(rawDocumentId) {
  if (!rawDocumentId) return null
  return btoa(unescape(encodeURIComponent(String(rawDocumentId))))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
}

// Recover the raw storage_path from an already-encoded document_id (e.g. the
// ids listMyDocuments returns) so library docs can enter trackedDocs in the
// same RAW form fresh uploads use — the send/open paths encode once at the
// boundary, so storing an already-encoded id here would double-encode and 404.
function decodeDocumentId(encodedDocumentId) {
  if (!encodedDocumentId) return null
  try {
    let b64 = String(encodedDocumentId).replace(/-/g, '+').replace(/_/g, '/')
    b64 += '='.repeat((4 - (b64.length % 4)) % 4)
    return decodeURIComponent(escape(atob(b64)))
  } catch {
    return null
  }
}

function deriveConversationTitle(messages, fallback) {
  const firstUserMessage = messages.find(
    (message) => message?.role === 'user' && typeof message?.content === 'string' && message.content.trim(),
  )

  if (!firstUserMessage) return fallback

  const normalized = firstUserMessage.content.replace(/\s+/g, ' ').trim()
  return normalized.length > 72 ? `${normalized.slice(0, 71)}...` : normalized
}

function resolveStoredTitle(chatThreads, threadId) {
  if (!threadId) return ''
  return String(chatThreads?.[threadId]?.title || '').trim()
}
