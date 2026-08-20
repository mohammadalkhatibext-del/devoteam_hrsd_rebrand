import { useEffect, useCallback, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useOrchestratorChat } from '@/hooks/useOrchestratorChat'
import { useSpeech } from '@/hooks/useSpeech'
import ChatMessages from '@/components/chat/ChatMessages'
import ChatInput from '@/components/chat/ChatInput'
import SpeechErrorBanner from '@/components/chat/SpeechErrorBanner'
import DocumentSplitPane from '@/components/consultation/DocumentSplitPane'
import { extractOrchestratorAttachment } from '@/services/api'
import { readAllChatThreads, subscribeChatHistory } from '@/services/chatHistory'
import { useLanguage } from '@/context/LanguageContext'
import { useAuth } from '@/context/AuthContext'
import { hasDraggedFiles, splitSupportedDocumentFiles } from '@/utils/documentFiles'
import { buildGreetingLine } from '@/utils/greeting'
import { readPendingUploads, writePendingUploads } from '@/services/pendingUploads'
import { createLocalDocId, registerLocalBlob, getLocalBlobUrl, getLocalBlobMeta, isLocalDocId } from '@/services/localBlobs'
import ErrorToast from '@/components/common/ErrorToast'
import { useErrorToast } from '@/hooks/useErrorToast'
import styles from '@/app/page.module.css'

// Must match backend `_MAX_UPLOAD_BYTES` in orchestrator/router.py.
const MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
const MAX_ATTACHMENT_MB = MAX_ATTACHMENT_BYTES / (1024 * 1024)

export default function HomePage() {
  const { language, strings } = useLanguage()
  const { username } = useAuth()
  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const [chatThreads, setChatThreads] = useState(() => readAllChatThreads())
  const [inputResetKey, setInputResetKey] = useState(0)
  const newChatToken = searchParams.get('new')
  // ?thread=<id> restores a specific past conversation; absent = fresh session.
  // Last-thread restoration is handled below via a one-shot mount effect.
  // Reading localStorage on every render would feed the hook a stale thread
  // id during transient URL frames, causing visible A↔B flashes when the
  // user switches between two chats in the same agent.
  const routeThreadId = newChatToken ? null : (searchParams.get('thread') || null)
  const { messages, sendMessage, isLoading, clearMessages, threadId: activeThreadId, stop, regenerate } = useOrchestratorChat({ threadId: routeThreadId })
  const fileInputRef = useRef(null)
  // Hydrated from localStorage so the green bar survives chat-thread switches
  // and tab reloads. Cleared when the user sends a prompt or removes via X.
  const [uploads, setUploads] = useState(() => readPendingUploads('assistant'))
  const [showUploadsPanel, setShowUploadsPanel] = useState(false)
  const progressTimersRef = useRef(new Map())
  const pageDragDepthRef = useRef(0)
  const [isFileDragActive, setIsFileDragActive] = useState(false)

  // File-preview state for assistant uploads. Server-backed docs rehydrate
  // across devices; local blobs cover the immediate in-session preview.
  const [openDoc, setOpenDoc] = useState(null)
  const closeDocViewer = useCallback(() => setOpenDoc(null), [])

  const openDocForViewer = useCallback((docId, fileName, pageNumber = 1) => {
    if (!docId) return
    if (isLocalDocId(docId)) {
      const blobUrl = getLocalBlobUrl(docId)
      if (!blobUrl) return
      const meta = getLocalBlobMeta(docId)
      setOpenDoc({
        documentId: docId,
        blobUrl,
        filename: fileName || meta?.filename || 'Document',
        mimeType: meta?.mimeType || null,
        pageNumber: Number.isFinite(pageNumber) && pageNumber > 0 ? pageNumber : 1,
        jumpToken: Date.now(),
      })
      return
    }
    setOpenDoc({
      documentId: docId,
      filename: fileName || 'Document',
      mimeType: null,
      pageNumber: Number.isFinite(pageNumber) && pageNumber > 0 ? pageNumber : 1,
      jumpToken: Date.now(),
    })
  }, [])

  // ChatMessages → MessageBubble surfaces file-card chips via onCitationClick.
  // For the assistant agent, the documentId is a local:* id that resolves to
  // an in-memory File blob. The source carries pageNumber for in-document
  // citations so the viewer can jump to the cited page.
  const handleCitationClick = useCallback((source) => {
    if (source?.documentId) {
      openDocForViewer(source.documentId, source.filename, source.pageNumber)
    }
  }, [openDocForViewer])
  const {
    sttSupported, isListening, transcript, audioLevel,
    startListening, stopListening,
    isSpeaking, speakingMessageId, speak, stopSpeaking,
    ttsError, clearTtsError,
  } = useSpeech()

  // Speech errors (mic permission denied, missing TTS voice) render via
  // the shared bottom-center <SpeechErrorBanner /> — see JSX below.
  const isWelcomeOnly = messages.length === 0 || (messages.length === 1 && messages[0].id === 'welcome')
  const greetingLine = buildGreetingLine(language, username)
  const titleThreadId = activeThreadId || routeThreadId
  const storedTitle = resolveStoredTitle(chatThreads, titleThreadId)
  const conversationTitle = storedTitle || deriveConversationTitle(messages, strings.assistantConversationTitle)
  const latestUpload = uploads[uploads.length - 1] || null
  const hasMoreUploads = uploads.length > 1

  const stopProgress = useCallback((uploadId) => {
    const timer = progressTimersRef.current.get(uploadId)
    if (timer) {
      window.clearInterval(timer)
      progressTimersRef.current.delete(uploadId)
    }
  }, [])

  const clearUploads = useCallback(() => {
    for (const timer of progressTimersRef.current.values()) {
      window.clearInterval(timer)
    }
    progressTimersRef.current.clear()
    setUploads([])
    setShowUploadsPanel(false)
    writePendingUploads('assistant', [])
  }, [])

  const removeUpload = useCallback((uploadId) => {
    stopProgress(uploadId)
    setUploads((prev) => prev.filter((item) => item.id !== uploadId))
  }, [stopProgress])

  const startProgress = useCallback((uploadId) => {
    const timer = window.setInterval(() => {
      setUploads((prev) => prev.map((item) => {
        if (item.id !== uploadId || item.status !== 'uploading') return item
        const delta = Math.max(1, Math.ceil((92 - item.progress) * 0.14))
        return { ...item, progress: Math.min(92, item.progress + delta) }
      }))
    }, 180)
    progressTimersRef.current.set(uploadId, timer)
  }, [])

  const appendRejectedUploads = useCallback((files) => {
    if (!files.length) return
    setUploads((prev) => [
      ...prev,
      ...files.map((file) => ({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        name: file.name,
        progress: 100,
        status: 'error',
        // Name the accepted formats — a bare "Unsupported file type" leaves the
        // user guessing what to convert to.
        errorMessage: language === 'ar'
          ? 'نوع الملف غير مدعوم. يرجى رفع ملف PDF أو DOCX.'
          : 'Unsupported file type. Please upload PDF or DOCX.',
      })),
    ])
  }, [language])

  const processUploadFiles = useCallback(async (fileList) => {
    const { accepted: supported, rejected } = splitSupportedDocumentFiles(fileList)
    const oversized = supported.filter((file) => file.size > MAX_ATTACHMENT_BYTES)
    const accepted = supported.filter((file) => file.size <= MAX_ATTACHMENT_BYTES)
    if (!accepted.length && !rejected.length && !oversized.length) return
    setShowUploadsPanel(false)

    if (rejected.length) {
      appendRejectedUploads(rejected)
    }

    if (oversized.length) {
      const oversizedMessage = language === 'ar'
        ? `الملف أكبر من الحد المسموح (${MAX_ATTACHMENT_MB} ميجابايت)`
        : `File exceeds the ${MAX_ATTACHMENT_MB} MB limit`
      setUploads((prev) => [
        ...prev,
        ...oversized.map((file) => ({
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          name: file.name,
          progress: 100,
          status: 'error',
          errorMessage: oversizedMessage,
        })),
      ])
      showToast(oversizedMessage, strings.uploadFailed ?? 'Upload failed')
    }

    for (const file of accepted) {
      const uploadId = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      // Register the File in the local blob store so the upload row can open
      // an immediate preview while the server-backed doc is processing.
      const localDocId = createLocalDocId()
      registerLocalBlob(localDocId, file)

      setUploads((prev) => [...prev, { id: uploadId, name: file.name, progress: 6, status: 'uploading', localDocId }])
      startProgress(uploadId)

      try {
        // Extract text for in-chat context ONLY. US-09: a document dropped on
        // the assistant is one-off context for this conversation and must NOT
        // enter the RAG knowledge base — no chunking, no embedding, and nothing
        // showing up later under Consultation Agent → My Documents. The preview
        // is served from the local blob registered above, so the file never
        // needs a server-side document id.
        const extractResult = await extractOrchestratorAttachment(file)
        stopProgress(uploadId)
        setUploads((prev) => prev.map((item) => (
          item.id === uploadId
            ? {
                ...item,
                progress: 100,
                status: 'done',
                text: extractResult?.text || '',
                filename: file.name,
                documentId: null,
                documentIdRaw: null,
              }
            : item
        )))
      } catch (err) {
        stopProgress(uploadId)
        setUploads((prev) => prev.map((item) => (
          item.id === uploadId
            ? { ...item, progress: 100, status: 'error', errorMessage: err.message || 'Upload failed' }
            : item
        )))
        showToast(err, strings.uploadFailed ?? 'Upload failed')
      }
    }
  }, [appendRejectedUploads, language, showToast, startProgress, stopProgress, strings.uploadFailed])

  useEffect(() => {
    return subscribeChatHistory(() => {
      setChatThreads(readAllChatThreads())
    })
  }, [])

  useEffect(() => {
    if (!newChatToken) return

    localStorage.removeItem('draft:assistant')
    setInputResetKey(k => k + 1)
    clearMessages()
    clearUploads()

    const nextParams = new URLSearchParams(searchParams)
    nextParams.delete('new')
    nextParams.delete('thread')
    setSearchParams(nextParams, { replace: true })
  }, [newChatToken, clearMessages, clearUploads, searchParams, setSearchParams])

  // ── Active-thread → URL (only when a brand-new thread is born) ─────
  // sendMessage mints a thread id on the first user prompt; mirror that
  // into the URL once so the user can refresh / share / browser-back to
  // the same chat. Skipped when the URL already has a thread — re-pushing
  // would fight sidebar clicks that change the URL mid-flight.
  //
  // The URL is the SOLE source of restoration. Visiting bare /assistant
  // (no ?thread=) always yields a fresh welcome — we don't read from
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

  // -- Persist uploads across navigation / reloads --
  // In-flight 'uploading' rows can't survive a remount (the fetch was tied to
  // the original closure), so we only persist completed/errored rows.
  useEffect(() => {
    const persistable = uploads.filter(u => u.status !== 'uploading')
    writePendingUploads('assistant', persistable)
  }, [uploads])

  useEffect(() => {
    return () => {
      for (const timer of progressTimersRef.current.values()) {
        window.clearInterval(timer)
      }
      progressTimersRef.current.clear()
      pageDragDepthRef.current = 0
    }
  }, [])

  useEffect(() => {
    if (uploads.length <= 1 && showUploadsPanel) {
      setShowUploadsPanel(false)
    }
  }, [uploads.length, showUploadsPanel])

  const handleMicToggle = useCallback(() => {
    if (isListening) {
      stopListening()
    } else {
      stopSpeaking() // Stop TTS if playing before starting STT
      startListening()
    }
  }, [isListening, startListening, stopListening, stopSpeaking])

  const handleAttach = useCallback(() => {
    fileInputRef.current?.click()
  }, [])

  const handleFilesPicked = useCallback(async (e) => {
    await processUploadFiles(e.target.files)
    e.target.value = ''
  }, [processUploadFiles])

  const handlePageDragEnter = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    pageDragDepthRef.current += 1
    setIsFileDragActive(true)
  }, [])

  const handlePageDragOver = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
    if (!isFileDragActive) {
      setIsFileDragActive(true)
    }
  }, [isFileDragActive])

  const handlePageDragLeave = useCallback((event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    pageDragDepthRef.current = Math.max(0, pageDragDepthRef.current - 1)
    if (pageDragDepthRef.current === 0) {
      setIsFileDragActive(false)
    }
  }, [])

  const handlePageDrop = useCallback(async (event) => {
    if (!hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    pageDragDepthRef.current = 0
    setIsFileDragActive(false)
    await processUploadFiles(event.dataTransfer?.files)
  }, [processUploadFiles])

  // True while at least one attachment is still uploading. Used to disable
  // the chat input until the file lands, otherwise the user can fire a
  // prompt that beats the document to the backend and the assistant
  // answers without the attachment context.
  const hasUploadingFiles = uploads.some((u) => u.status === 'uploading')

  const handleSendMessage = useCallback((text) => {
    if (uploads.some((u) => u.status === 'uploading')) {
      showToast(
        language === 'ar'
          ? 'يرجى الانتظار حتى يكتمل رفع الملف قبل الإرسال.'
          : 'Please wait until the file finishes uploading before sending.',
        strings.error ?? 'Upload in progress',
      )
      return
    }
    // Pass any successfully-extracted attachments as in-chat context. The
    // green upload bar clears as soon as the user hits send (parity with
    // consultation); the file-cards survive in the chat as clickable chips
    // attached to the user's message bubble.
    const attachments = uploads
      .filter((u) => u.status === 'done' && u.text)
      .map((u) => ({
        fileName: u.filename || u.name,
        filename: u.filename || u.name,
        documentId: u.documentId || u.localDocId || null,
        documentIdRaw: u.documentIdRaw || null,
        text: u.text,
      }))
    clearUploads()
    sendMessage(text, attachments)
  }, [uploads, sendMessage, clearUploads, showToast, language, strings.error])

  return (
    <DocumentSplitPane doc={openDoc} onClose={closeDocViewer} splitKey="assistant">
    <div
      className={`${styles.page} ${isWelcomeOnly ? styles.welcomeMode : ''}`}
      onDragEnter={handlePageDragEnter}
      onDragOver={handlePageDragOver}
      onDragLeave={handlePageDragLeave}
      onDrop={handlePageDrop}
    >
      <div className={styles.chatPane}>
      {/* Soft green hero bloom — fades in only on the empty welcome state. */}
      <div className={styles.welcomeGlow} aria-hidden="true" />

      <ErrorToast message={toastMessage} onClose={clearToast} title={strings.error ?? 'Error'} />
      <SpeechErrorBanner message={ttsError} onDismiss={clearTtsError} />

      {/* ── Top bar ──
          Welcome state: the brand lockup sits centered, no tile behind it.
          Once a conversation starts the logo docks to the far edge and the
          chat title takes the center. */}
      <div className={`${styles.topBar} anim-enter-fade`}>
        <Link
          to="/assistant"
          className={`${styles.topBarLogoLink} ${isWelcomeOnly ? '' : styles.topBarLogoDocked}`}
          aria-label={strings.navAssistant ?? strings.brandName ?? 'Home'}
          title={strings.navAssistant ?? strings.brandName ?? 'Home'}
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
        {/* h1, not h2: this and .welcomeTitle are mutually exclusive, so the page
            carries exactly one top-level heading either way. As an h2 it left
            the page with no h1 at all for the whole of a conversation, which is
            what a screen reader walks the outline by (BUG-U06). */}
        {!isWelcomeOnly && (
          <h1 className={`${styles.conversationTitle} anim-enter-soft`}>
            {/* Plain text — AnimatedWordText replayed its delete/type animation
                on every chat switch (and sometimes mid-session when the title
                backfilled from async generation), which felt like a UI glitch. */}
            <span>{conversationTitle}</span>
          </h1>
        )}
      </div>

      {/* ── Chat area ── */}
      <div className={styles.chatArea}>
        {isWelcomeOnly && (
          <div className={styles.welcome}>
            <h1 className={`${styles.welcomeTitle} anim-stagger-1`}>
              {greetingLine}
            </h1>
            <p className={`${styles.welcomeSub} anim-stagger-2`}>
              {strings.homeSub}
            </p>
          </div>
        )}
        {!isWelcomeOnly && (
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

      {/* ── Input ── */}
      {latestUpload && (
        <div className={styles.uploadBarArea} role="status" aria-live="polite">
          {showUploadsPanel && hasMoreUploads && (
            <div className={styles.uploadPanel}>
              {uploads.slice(0, -1).reverse().map((item, index) => (
                <div
                  key={item.id}
                  className={styles.uploadPanelRow}
                  style={{ '--entry-index': index }}
                >
                  <i
                    className={`fas ${
                      item.status === 'done'
                        ? 'fa-circle-check'
                        : item.status === 'error'
                          ? 'fa-circle-xmark'
                          : 'fa-spinner fa-spin'
                    } ${styles.uploadPanelRowIcon} ${
                      item.status === 'done'
                        ? styles.uploadPanelRowIconDone
                        : item.status === 'error'
                          ? styles.uploadPanelRowIconError
                          : ''
                    }`}
                  />
                        <div
                          className={`${styles.uploadPanelRowName} ${item.status === 'done' && (item.documentId || (item.localDocId && getLocalBlobMeta(item.localDocId))) ? styles.uploadRowClickable : ''}`}
                          title={item.status === 'done' ? `Open ${item.name}` : item.name}
                          role={item.status === 'done' && (item.documentId || (item.localDocId && getLocalBlobMeta(item.localDocId))) ? 'button' : undefined}
                          tabIndex={item.status === 'done' && (item.documentId || (item.localDocId && getLocalBlobMeta(item.localDocId))) ? 0 : undefined}
                          onClick={(e) => {
                            if (item.status !== 'done') return
                            const docId = item.documentId || item.localDocId
                            if (!docId) return
                            e.stopPropagation()
                            openDocForViewer(docId, item.name)
                          }}
                          onKeyDown={(e) => {
                            if (item.status !== 'done') return
                            const docId = item.documentId || item.localDocId
                            if (!docId) return
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault()
                              openDocForViewer(docId, item.name)
                            }
                          }}
                        >
                    <span className={styles.uploadPanelRowFilename}>{item.name}</span>
                    {item.errorMessage && <span className={styles.uploadPanelRowErrorText}> — {item.errorMessage}</span>}
                  </div>
                  <button
                    type="button"
                    className={styles.uploadPanelRowRemove}
                    aria-label="Remove uploaded file"
                    title="Remove"
                    onClick={(e) => {
                      e.stopPropagation()
                      removeUpload(item.id)
                    }}
                  >
                    <i className="fas fa-xmark" aria-hidden="true" />
                  </button>
                  <div className={styles.uploadPanelRowTrack}>
                    <div
                      className={`${styles.uploadBarFill} ${
                        item.status === 'done'
                          ? styles.uploadBarFillDone
                          : item.status === 'error'
                            ? styles.uploadBarFillError
                            : ''
                      }`}
                      style={{ width: `${item.progress}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* A <div>, not a <button>: this row contains its own interactive
              controls (the filename opens a preview, the X removes the upload)
              and a <button> may not contain another <button> — React warns and
              the inner controls stop being reliably reachable by keyboard and
              screen readers. Expand/collapse keeps full keyboard parity via the
              role/tabIndex/onKeyDown below, applied only when it is clickable. */}
          <div
            className={`${styles.uploadBar} ${hasMoreUploads ? styles.uploadBarClickable : ''} ${showUploadsPanel ? styles.uploadBarOpen : ''}`}
            onClick={() => {
              if (hasMoreUploads) setShowUploadsPanel((prev) => !prev)
            }}
          >
            <i
              className={`fas ${
                latestUpload.status === 'done'
                  ? 'fa-circle-check'
                  : latestUpload.status === 'error'
                    ? 'fa-circle-xmark'
                    : 'fa-spinner fa-spin'
              } ${styles.uploadBarIcon} ${
                latestUpload.status === 'done'
                  ? styles.uploadBarIconDone
                  : latestUpload.status === 'error'
                    ? styles.uploadBarIconError
                    : ''
              }`}
            />
            <div
              className={`${styles.uploadBarName} ${latestUpload.status === 'done' && (latestUpload.documentId || (latestUpload.localDocId && getLocalBlobMeta(latestUpload.localDocId))) ? styles.uploadRowClickable : ''}`}
              title={latestUpload.status === 'done' ? `Open ${latestUpload.name}` : latestUpload.name}
              role={latestUpload.status === 'done' && (latestUpload.documentId || (latestUpload.localDocId && getLocalBlobMeta(latestUpload.localDocId))) ? 'button' : undefined}
              tabIndex={latestUpload.status === 'done' && (latestUpload.documentId || (latestUpload.localDocId && getLocalBlobMeta(latestUpload.localDocId))) ? 0 : undefined}
              onClick={(e) => {
                if (latestUpload.status !== 'done') return
                const docId = latestUpload.documentId || latestUpload.localDocId
                if (!docId) return
                e.stopPropagation()
                openDocForViewer(docId, latestUpload.name)
              }}
              onKeyDown={(e) => {
                if (latestUpload.status !== 'done') return
                const docId = latestUpload.documentId || latestUpload.localDocId
                if (!docId) return
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  openDocForViewer(docId, latestUpload.name)
                }
              }}
            >
              <span className={styles.uploadBarFilename}>{latestUpload.name}</span>
              {latestUpload.errorMessage && <span className={styles.uploadBarErrorText}> — {latestUpload.errorMessage}</span>}
            </div>

            {hasMoreUploads && (
              <>
                <span className={styles.uploadBarCount}>+{uploads.length - 1}</span>
                {/* The whole row stays clickable for the mouse; this is the
                    keyboard/screen-reader handle for the same toggle. */}
                <button
                  type="button"
                  className={styles.uploadBarChevronBtn}
                  aria-expanded={showUploadsPanel}
                  aria-label={showUploadsPanel
                    ? (language === 'ar' ? 'إخفاء الملفات الأخرى' : 'Hide other files')
                    : (language === 'ar' ? 'إظهار الملفات الأخرى' : 'Show other files')}
                  onClick={(e) => {
                    e.stopPropagation()
                    setShowUploadsPanel((prev) => !prev)
                  }}
                >
                  <i
                    className={`fas ${showUploadsPanel ? 'fa-chevron-down' : 'fa-chevron-right'} ${styles.uploadBarChevron}`}
                    aria-hidden="true"
                  />
                </button>
              </>
            )}

            <button
              type="button"
              className={styles.uploadBarRemove}
              aria-label="Remove uploaded file"
              title="Remove"
              onClick={(e) => {
                e.stopPropagation()
                removeUpload(latestUpload.id)
              }}
            >
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>

            <div className={styles.uploadBarTrack}>
              <div
                className={`${styles.uploadBarFill} ${
                  latestUpload.status === 'done'
                    ? styles.uploadBarFillDone
                    : latestUpload.status === 'error'
                      ? styles.uploadBarFillError
                      : ''
                }`}
                style={{ width: `${latestUpload.progress}%` }}
              />
            </div>
          </div>
        </div>
      )}

      {isFileDragActive && (
        <div className={styles.globalDropOverlay} aria-hidden="true">
          <div className={styles.dropBoxIcon}><i className="fas fa-file-arrow-up" aria-hidden="true" /></div>
          <div className={styles.dropBoxLabel}>{language === 'ar' ? 'أفلت ملفات PDF أو DOCX لرفعها' : 'Drop PDF or DOCX files to upload'}</div>
        </div>
      )}

      <ChatInput
        key={inputResetKey}
        onSend={handleSendMessage}
        onStop={stop}
        isLoading={isLoading || hasUploadingFiles}
        placeholder={hasUploadingFiles
          ? (language === 'ar' ? 'جارٍ رفع الملف…' : 'Uploading file…')
          : strings.chatPlaceholder}
        busyMessage={hasUploadingFiles
          ? (language === 'ar'
              ? 'يرجى الانتظار حتى يكتمل رفع الملف قبل الإرسال.'
              : 'Please wait until the file finishes uploading before sending.')
          : undefined}
        draftKey="draft:assistant"
        isListening={isListening}
        audioLevel={audioLevel}
        transcript={transcript}
        sttSupported={sttSupported}
        onMicToggle={handleMicToggle}
        onAttach={handleAttach}
      />

      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,.docx"
        multiple
        style={{ display: 'none' }}
        onChange={handleFilesPicked}
      />

      {/* Grows only in the welcome (empty) state, floating the composer to
          the vertical centre. Collapses (flex-grow 1→0) once the first
          message lands, gliding the input down to the bottom. */}
      <div className={styles.bottomSpacer} aria-hidden="true" />
      </div>
    </div>
    </DocumentSplitPane>
  )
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
