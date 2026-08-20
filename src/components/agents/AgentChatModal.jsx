import { useCallback, useEffect, useMemo, useRef, useState, lazy, Suspense } from 'react'
import { createPortal } from 'react-dom'
import { useSearchParams } from 'react-router-dom'
import { useAgentChat } from '@/hooks/useAgentChat'
import { useSpeech } from '@/hooks/useSpeech'
import { useLanguage } from '@/context/LanguageContext'
import { getAgent, rateAgentChat, confirmAgentBehavior, rejectAgentBehavior, uploadAgentDocument, listAgentDocuments, deleteAgentDocument } from '@/services/api'
import ChatMessages from '@/components/chat/ChatMessages'
import ChatInput from '@/components/chat/ChatInput'
import SpeechErrorBanner from '@/components/chat/SpeechErrorBanner'
import RatingBar from '@/components/agents/RatingBar'
import SuggestionPopup from '@/components/agents/SuggestionPopup'
import { hasDraggedFiles, splitSupportedDocumentFiles } from '@/utils/documentFiles'
import { firstLine } from '@/utils/textUtils'
import { readPendingUploads, writePendingUploads } from '@/services/pendingUploads'
import { createLocalDocId, registerLocalBlob, getLocalBlobUrl, getLocalBlobMeta, isLocalDocId } from '@/services/localBlobs'
import { encodeDocumentId } from '@/utils/documentIds'
import { getStoredToken } from '@/context/AuthContext'
import ErrorToast from '@/components/common/ErrorToast'
import { useErrorToast } from '@/hooks/useErrorToast'
import styles from '@/app/agents/page.module.css'

const DocumentViewer = lazy(() => import('@/components/consultation/DocumentViewer'))

function getInitials(name = '') {
  return name.split(' ').map(w => w[0]).join('').slice(0, 2).toUpperCase()
}

// Brand tokens only, restricted to ones that hold up under the white
// initials rendered on top (Intense Fire / Candy / Aqua / Beige are too
// light for that contrast, so they're not in this set).
function hashColor(str) {
  const palette = [
    'var(--color-teal)',
    'var(--dv-blue-lagoon)',
    'var(--dv-violet)',
    'var(--dv-fresh-mint)',
    'var(--color-teal-dark)',
    'var(--color-ink)',
  ]
  let h = 0
  for (let i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) & 0xffff
  return palette[h % palette.length]
}

export default function AgentChatModal({ agent, initialChatId = null, onClose, onBehaviorConfirmed }) {
  const { strings, isArabic } = useLanguage()
  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const agentId = String(agent.agent_id)
  const newChatToken = searchParams.get('new')
  // Bumped to remount ChatInput so it re-reads (the now-absent) draft.
  const [inputResetKey, setInputResetKey] = useState(0)

  const { messages, sendMessage, isLoading, chatId, mintedChatId, clearMessages, stop, regenerate } = useAgentChat(agentId, {
    initialChatId,
    agentName: agent.name,
  })

  // Publish a NEWLY CREATED conversation to the URL so navigating away and back
  // to /agents reopens this exact thread instead of a blank chat. Agents.jsx
  // also mirrors {agentId, chatId} into localStorage for the no-params case.
  //
  // Deliberately keyed on `mintedChatId`, not `chatId`. Syncing `chatId` made
  // this effect and the ?thread= param two writers of one value, each a render
  // behind the other: picking a different conversation in the sidebar sent them
  // into an endless swap and the two chats visibly strobed. `mintedChatId` is
  // set only when the hook creates an id, so a URL-driven thread change is
  // followed, never argued with.
  // Each minted id is published exactly once. `searchParams` has to stay in the
  // dependency list (the effect reads it), so without this ref a later, unrelated
  // URL change would re-run the effect and re-publish an id the hook has already
  // moved on from — the same fight in a slower form. It also covers the one
  // commit where the hook has cleared mintedChatId but this closure still holds
  // the previous value.
  const publishedChatIdRef = useRef(null)

  useEffect(() => {
    if (!mintedChatId) return
    if (publishedChatIdRef.current === mintedChatId) return
    publishedChatIdRef.current = mintedChatId
    if (searchParams.get('chat') === agentId && searchParams.get('thread') === mintedChatId) return
    const next = new URLSearchParams(searchParams)
    next.set('chat', agentId)
    next.set('thread', mintedChatId)
    setSearchParams(next, { replace: true })
  }, [mintedChatId, agentId, searchParams, setSearchParams])
  const {
    sttSupported, isListening, transcript, audioLevel,
    startListening, stopListening,
    speakingMessageId, speak, stopSpeaking,
    ttsError, clearTtsError,
  } = useSpeech()

  // Speech errors render via the shared bottom-center <SpeechErrorBanner />
  // mounted alongside the modal — see JSX below.
  const [fullscreen, setFullscreen] = useState(false)

  // Conversation-end / rating flow
  const [isDone, setIsDone]               = useState(false)
  const [rating, setRating]               = useState(null)
  const [isRating, setIsRating]           = useState(false)
  const [noNewBehavior, setNoNewBehavior] = useState(false)

  // Trainer behavior proposal (from backend pending_behavior field)
  const [pendingBehavior, setPendingBehavior] = useState(null)

  // Live document count — starts from the list value, updates after uploads
  const [docCount, setDocCount] = useState(agent.document_count ?? 0)

  // Tracks mount status so async callbacks can bail out instead of calling
  // setState on an unmounted component. CRITICAL: set true on EVERY mount —
  // under React 18 StrictMode the dev double-invoke would otherwise leave the
  // ref stuck at false, silently no-op'ing every async state update.
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => { mountedRef.current = false }
  }, [])

  // Intercept 'New Chat' clicks from the sidebar when the modal is already open
  useEffect(() => {
    if (!newChatToken) return
    clearMessages()
    // New Chat is a clean slate, so the draft written for the *previous*
    // conversation goes with it. ChatInput seeds its text from localStorage on
    // mount only, so the key bump is what makes the cleared draft visible —
    // removing the entry alone leaves the stale text on screen (BUG-A02).
    try { localStorage.removeItem(`draft:agent:${agentId}`) } catch { /* storage unavailable */ }
    setInputResetKey(k => k + 1)
    setIsDone(false)
    setRating(null)
    setIsRating(false)
    setNoNewBehavior(false)
    setPendingBehavior(null)

    const next = new URLSearchParams(searchParams)
    next.delete('new')
    setSearchParams(next, { replace: true })
  }, [newChatToken, clearMessages, searchParams, setSearchParams, agentId])

  useEffect(() => {
    listAgentDocuments(agentId)
      .then(docs => setDocCount(Array.isArray(docs) ? docs.length : 0))
      .catch(() => {})
  }, [agentId])

  // Inline upload strip above chat input (same UX pattern as consultation/home)
  const fileInputRef = useRef(null)
  const progressTimersRef = useRef(new Map())
  const modalDragDepthRef = useRef(0)
  // Hydrated from localStorage (per-agent key) so the green bar survives
  // closing/reopening the modal and reloads. Cleared on send / X.
  const [uploads, setUploads] = useState(() => readPendingUploads(`agent:${agentId}`))
  const [showUploadsPanel, setShowUploadsPanel] = useState(false)
  const [isFileDragActive, setIsFileDragActive] = useState(false)

  // File-preview state. Server-backed docs persist across devices; local
  // blobs cover immediate in-session previews for fresh uploads.
  // NOTE: openDoc is only ever set while in fullscreen mode. In the
  // centered modal we open the file in a new browser tab instead, so the
  // chat modal isn't squeezed by a side panel.
  const [openDoc, setOpenDoc] = useState(null)
  const closeDocViewer = useCallback(() => setOpenDoc(null), [])

  // Side-panel preview only exists in fullscreen mode. If the user collapses
  // fullscreen while a doc is open, drop the side panel so we don't leave
  // an orphan portaled viewer hovering above the popup.
  useEffect(() => {
    if (!fullscreen && openDoc) setOpenDoc(null)
  }, [fullscreen, openDoc])

  // Open the server-backed document in a new browser tab. Local-blob docs
  // already have an in-memory blob URL; server-backed docs need to be
  // fetched with the bearer token, blob-ified, and handed to the tab via
  // an object URL (raw OCI URLs would 401 because the tab can't add headers).
  //
  // IMPORTANT: do NOT pass 'noopener' here. window.open() returns null when
  // 'noopener' is requested, so we can't later set tab.location.href —
  // which is exactly what we need to do once the fetch resolves. We null
  // out tab.opener manually after navigation as a (weaker) substitute.
  const openDocInNewTab = useCallback(async (docId, fileName) => {
    if (!docId) return
    if (isLocalDocId(docId)) {
      const blobUrl = getLocalBlobUrl(docId)
      if (!blobUrl) return
      const localTab = window.open(blobUrl, '_blank')
      if (localTab) {
        try { localTab.opener = null } catch { /* cross-origin lock — ignore */ }
      }
      return
    }
    // Open the tab synchronously inside the click handler so popup blockers
    // don't trip. The location is filled in once the fetch resolves.
    const tab = window.open('', '_blank')
    if (!tab) {
      // Browser blocked the popup. Surface a friendly toast instead of
      // failing silently.
      showToast(
        isArabic
          ? 'تم حظر النافذة المنبثقة بواسطة المتصفح. يرجى السماح بالنوافذ المنبثقة لهذا الموقع.'
          : 'Popup blocked by the browser. Please allow popups for this site.',
        strings.error ?? 'Error',
      )
      return
    }
    try {
      const token = getStoredToken() || ''
      const isDocx = (fileName || '').toLowerCase().endsWith('.docx')
      const endpoint = isDocx
        ? `/api/my-agents/${agentId}/documents/serve/html?document_id=${encodeURIComponent(docId)}`
        : `/api/my-agents/${agentId}/documents/serve?document_id=${encodeURIComponent(docId)}`
      const res = await fetch(endpoint, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      if (!res.ok) {
        tab.close()
        showToast(
          isArabic
            ? `تعذّر فتح "${fileName || 'المستند'}"`
            : `Could not open ${fileName || 'document'}`,
          strings.error ?? 'Error',
        )
        return
      }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      tab.location.href = url
      // Drop the opener back-reference once the tab is on a blob URL so a
      // misbehaving viewer can't navigate the parent window.
      try { tab.opener = null } catch { /* noop */ }
      // Revoke after a generous window — the tab needs time to fetch + render.
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (err) {
      try { tab.close() } catch { /* tab may have already navigated away */ }
      showToast(err, strings.error ?? 'Error')
    }
  }, [agentId, showToast, strings.error, isArabic])

  const openDocForViewer = useCallback((docId, fileName, pageNumber = 1) => {
    if (!docId) return
    // Centered modal mode: open in a new tab so the chat isn't squeezed.
    if (!fullscreen) {
      openDocInNewTab(docId, fileName)
      return
    }
    // Fullscreen mode: keep the in-app split-pane experience.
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
      apiBase: `/api/my-agents/${agentId}/documents`,
      filename: fileName || 'Document',
      mimeType: null,
      pageNumber: Number.isFinite(pageNumber) && pageNumber > 0 ? pageNumber : 1,
      jumpToken: Date.now(),
    })
  }, [agentId, fullscreen, openDocInNewTab])
  // Source carries pageNumber for in-document citations so the viewer can
  // jump straight to the cited page.
  const handleCitationClick = useCallback((source) => {
    if (source?.documentId) openDocForViewer(source.documentId, source.filename, source.pageNumber)
  }, [openDocForViewer])

  const bg = useMemo(() => hashColor(agentId), [agentId])
  const hasMessages = messages.length > 0
  const latestUpload = uploads[uploads.length - 1] || null
  const hasMoreUploads = uploads.length > 1
  const agentPlaceholder = strings.askAnythingWithName?.replace('{name}', agent.name) ?? `Ask ${agent.name}…`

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
    writePendingUploads(`agent:${agentId}`, [])
  }, [agentId])

  // Chat attachments are permanent knowledge-base additions (the strip says so
  // below). Dropping only the chip therefore left the agent's corpus silently
  // changed with no way back from the chat — the one gesture that reads as
  // "undo this attachment" did nothing to it (BUG-A01). Delete for real.
  const removeUpload = useCallback(async (uploadId) => {
    stopProgress(uploadId)
    const target = uploads.find((item) => item.id === uploadId)
    setUploads((prev) => prev.filter((item) => item.id !== uploadId))

    // document_id is the storage path; only a completed upload has one.
    const storagePath = target?.documentIdRaw
    if (!storagePath) return
    try {
      await deleteAgentDocument(agentId, storagePath)
      if (mountedRef.current) setDocCount((c) => Math.max(0, c - 1))
    } catch (err) {
      showToast(err, strings.agentDocDeleteFailed ?? 'Could not remove the document.')
    }
  }, [stopProgress, uploads, agentId, showToast, strings.agentDocDeleteFailed])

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
        errorMessage: isArabic ? 'نوع الملف غير مدعوم' : 'Unsupported file type',
      })),
    ])
  }, [isArabic])

  const processUploadFiles = useCallback(async (fileList) => {
    const { accepted, rejected } = splitSupportedDocumentFiles(fileList)
    if (!accepted.length && !rejected.length) return
    setShowUploadsPanel(false)

    if (rejected.length) {
      appendRejectedUploads(rejected)
    }

    let hadFailure = false
    for (const file of accepted) {
      const uploadId = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      const localDocId = createLocalDocId()
      registerLocalBlob(localDocId, file)
      setUploads((prev) => [...prev, { id: uploadId, name: file.name, progress: 6, status: 'uploading', localDocId }])
      startProgress(uploadId)

      try {
        const result = await uploadAgentDocument(agentId, file)
        const rawDocumentId = result?.document_id || result?.documentId || null
        const encodedDocumentId = encodeDocumentId(rawDocumentId)
        stopProgress(uploadId)
        setUploads((prev) => prev.map((item) => (
          item.id === uploadId
            ? {
                ...item,
                progress: 100,
                status: 'done',
                documentId: encodedDocumentId,
                documentIdRaw: rawDocumentId,
              }
            : item
        )))
        setDocCount(c => c + 1)
      } catch (err) {
        hadFailure = true
        stopProgress(uploadId)
        setUploads((prev) => prev.map((item) => (
          item.id === uploadId ? { ...item, progress: 100, status: 'error', errorMessage: err.message || 'Upload failed' } : item
        )))
        showToast(err, strings.uploadFailed ?? 'Upload failed')
      }
    }

    // Re-sync the doc count from the backend on failure so the header pill
    // can't drift above the true value (matches EditAgentModal's pattern).
    if (hadFailure) {
      try {
        const docs = await listAgentDocuments(agentId)
        if (mountedRef.current) {
          setDocCount(Array.isArray(docs) ? docs.length : 0)
        }
      } catch { /* best-effort sync */ }
    }
  }, [appendRejectedUploads, agentId, showToast, startProgress, stopProgress, strings.uploadFailed])

  const handleAttach = useCallback(() => {
    fileInputRef.current?.click()
  }, [])

  const handleFilesPicked = useCallback(async (e) => {
    await processUploadFiles(e.target.files)
    e.target.value = ''
  }, [processUploadFiles])

  const handleModalDragEnter = useCallback((event) => {
    if (isDone || !hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    modalDragDepthRef.current += 1
    setIsFileDragActive(true)
  }, [isDone])

  const handleModalDragOver = useCallback((event) => {
    if (isDone || !hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
    if (!isFileDragActive) {
      setIsFileDragActive(true)
    }
  }, [isDone, isFileDragActive])

  const handleModalDragLeave = useCallback((event) => {
    if (isDone || !hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    modalDragDepthRef.current = Math.max(0, modalDragDepthRef.current - 1)
    if (modalDragDepthRef.current === 0) {
      setIsFileDragActive(false)
    }
  }, [isDone])

  const handleModalDrop = useCallback(async (event) => {
    if (isDone || !hasDraggedFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    modalDragDepthRef.current = 0
    setIsFileDragActive(false)
    await processUploadFiles(event.dataTransfer?.files)
  }, [isDone, processUploadFiles])

  // True while at least one attachment is still uploading. We surface this to
  // the chat input so the user can't send a prompt before the upload
  // completes — sending now would race the file: the user message would
  // reach the agent without the document context they expected.
  const hasUploadingFiles = uploads.some((u) => u.status === 'uploading')

  const handleSendMessage = useCallback((text) => {
    // Defensive guard: ChatInput is disabled while uploading, but a
    // synthetic submit could still reach here. Bail out so we never strip
    // an in-flight attachment from the user's message.
    if (uploads.some((u) => u.status === 'uploading')) {
      showToast(
        isArabic
          ? 'يرجى الانتظار حتى يكتمل رفع الملف قبل الإرسال.'
          : 'Please wait until the file finishes uploading before sending.',
        strings.error ?? 'Upload in progress',
      )
      return
    }
    const attachments = uploads
      .filter((u) => u.status === 'done')
      .map((u) => ({
        fileName: u.name,
        documentId: u.documentId || u.localDocId || null,
        documentIdRaw: u.documentIdRaw || null,
      }))
    clearUploads()
    sendMessage(text, attachments)
  }, [uploads, clearUploads, sendMessage, showToast, isArabic, strings.error])

  const handleMicToggle = useCallback(() => {
    if (isListening) {
      stopListening()
    } else {
      stopSpeaking()
      startListening()
    }
  }, [isListening, startListening, stopListening, stopSpeaking])

  const handleClose = useCallback(() => {
    stopListening()
    stopSpeaking()
    onClose()
  }, [onClose, stopListening, stopSpeaking])

  // On open: check whether the Trainer has a proposal waiting for this agent.
  //
  // This deliberately does NOT gate on agent.has_pending_proposal. That flag
  // comes from the shared agents cache, which is not refetched while the user
  // works inside the chat — so after rating a conversation here it still reads
  // false, the check was skipped, and a proposal dismissed with X could only be
  // reached again through the original ?thread=<id> URL (BUG-A03). The server
  // is the only authority on whether something is pending.
  useEffect(() => {
    let cancelled = false
    getAgent(agentId)
      .then(detail => {
        if (cancelled) return
        if (detail?.pending_behavior) setPendingBehavior(detail.pending_behavior)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [agentId])

  // No body-scroll lock needed — fullscreen fills the .page content area only,
  // so the viewport (header + sidebar) is never covered.

  useEffect(() => {
    return () => {
      stopListening()
      stopSpeaking()
    }
  }, [stopListening, stopSpeaking])

  useEffect(() => {
    return () => {
      for (const timer of progressTimersRef.current.values()) {
        window.clearInterval(timer)
      }
      progressTimersRef.current.clear()
      modalDragDepthRef.current = 0
    }
  }, [])

  useEffect(() => {
    if (uploads.length <= 1 && showUploadsPanel) {
      setShowUploadsPanel(false)
    }
  }, [uploads.length, showUploadsPanel])

  // -- Persist uploads across modal close/reopen and reloads --
  // In-flight 'uploading' rows can't survive a remount, so persist only
  // completed/errored entries.
  useEffect(() => {
    const persistable = uploads.filter(u => u.status !== 'uploading')
    writePendingUploads(`agent:${agentId}`, persistable)
  }, [uploads, agentId])

  useEffect(() => {
    if (isDone) stopListening()
  }, [isDone, stopListening])

  useEffect(() => {
    if (!isDone) return
    modalDragDepthRef.current = 0
    setIsFileDragActive(false)
  }, [isDone])

  const handleRate = (value) => {
    if (!chatId) return
    setRating(value)
    setIsRating(true)
    setNoNewBehavior(false)

    // Single-shot settler — first one wins between SSE callbacks and the
    // safety timer, so the spinner can't be pinned by a stalled stream and
    // we never double-process a result.
    let settled = false

    const finalize = (pending) => {
      if (settled || !mountedRef.current) return
      settled = true
      if (pending) setPendingBehavior(pending)
      else setNoNewBehavior(true)
      setIsRating(false)
    }

    const finalizeViaBackend = async (reason) => {
      if (settled) return
      try {
        const detail = await getAgent(agentId)
        finalize(detail?.pending_behavior ?? null)
      } catch (err) {
        if (settled || !mountedRef.current) return
        settled = true
        console.error('[rate] fallback getAgent failed:', err.message)
        showToast(err, strings.ratingFailed ?? 'Rating failed')
        setIsRating(false)
      }
    }

    // Hard 90s ceiling so the spinner can never get stuck. If the SSE done
    // event hasn't arrived by then, query the backend directly.
    const safetyTimer = setTimeout(() => finalizeViaBackend('timeout'), 90000)

    rateAgentChat(agentId, chatId, value, null, {
      onDone: ({ pending_behavior }) => {
        clearTimeout(safetyTimer)
        finalize(pending_behavior ?? null)
      },
      onError: (msg) => {
        console.warn('[rate] sse error:', msg, '— falling back to getAgent')
        clearTimeout(safetyTimer)
        finalizeViaBackend('sse error: ' + msg)
      },
    }).then(() => {
      // Stream closed cleanly. If onDone never fired (proxy ate the event,
      // server crashed mid-stream, etc.), check the backend now instead of
      // waiting for the safety timer.
      if (settled) return
      clearTimeout(safetyTimer)
      finalizeViaBackend('stream closed without done')
    }).catch((err) => {
      // Network failure inside rateAgentChat that wasn't surfaced via onError.
      if (settled) return
      console.warn('[rate] sse promise rejected:', err.message)
      clearTimeout(safetyTimer)
      finalizeViaBackend('network: ' + err.message)
    })
  }

  const handleAcceptProposal = async (editedBehavior) => {
    try {
      await confirmAgentBehavior(agentId, editedBehavior)
      // Fetch the updated agent so the parent can refresh its state —
      // this ensures learned_behavior is correct the next time this chat opens.
      if (onBehaviorConfirmed) {
        const updated = await getAgent(agentId)
        onBehaviorConfirmed(updated)
      }
    } catch (err) {
      console.error('Confirm behavior failed:', err.message)
      showToast(err, strings.confirmBehaviorFailed ?? 'Confirm behavior failed')
    }
    setPendingBehavior(null)
  }

  const handleRejectProposal = async () => {
    try {
      await rejectAgentBehavior(agentId)
    } catch (err) {
      console.error('Reject behavior failed:', err.message)
      showToast(err, strings.rejectBehaviorFailed ?? 'Reject behavior failed')
    }
    setPendingBehavior(null)
  }

  return (
    <div
      className={`${fullscreen ? styles.chatFullscreenWrap : styles.overlay} ${openDoc ? styles.chatWithDocOpen : ''}`}
      onClick={!fullscreen ? (e => e.target === e.currentTarget && handleClose()) : undefined}
    >
      <ErrorToast message={toastMessage} onClose={clearToast} title={strings.error ?? 'Error'} />
      <SpeechErrorBanner message={ttsError} onDismiss={clearTtsError} />

      <div
        className={`${fullscreen
          ? styles.chatFullscreenModal
          : `${styles.modal} ${styles.chatModal}`} ${fullscreen && !hasMessages ? styles.chatWelcomeMode : ''} ${openDoc ? styles.chatModalShifted : ''}`}
        dir={isArabic ? 'rtl' : 'ltr'}
        onDragEnter={handleModalDragEnter}
        onDragOver={handleModalDragOver}
        onDragLeave={handleModalDragLeave}
        onDrop={handleModalDrop}
      >
        {isFileDragActive && !isDone && (
          <div className={styles.globalDropOverlay} aria-hidden="true">
            <div className={styles.dropBoxIcon}><i className="fas fa-file-arrow-up" aria-hidden="true" /></div>
            <div className={styles.dropBoxLabel}>{isArabic ? 'أفلت ملفات PDF أو DOCX لرفعها' : 'Drop PDF or DOCX files to upload'}</div>
          </div>
        )}

        {/* Screen-reader-only announcement so AT users learn the drop zone
            became active. Decoupled from the visual overlay (aria-hidden). */}
        <div className="sr-only" role="status" aria-live="polite">
          {isFileDragActive && !isDone
            ? (isArabic
              ? 'منطقة الإفلات نشطة. أفلت ملفات PDF أو DOCX لرفعها.'
              : 'Drop zone active. Release PDF or DOCX files to upload.')
            : ''}
        </div>

        {/* Header */}
        <div className={`${styles.modalHeader} ${fullscreen ? styles.chatHeaderFullscreenPad : ''}`}>
          <div className={styles.chatHeaderLeft}>
            {fullscreen && (
              <button
                className={`${styles.closeBtn} ${styles.chatHeaderBackBtn}`}
                onClick={handleClose}
                title={strings.backToAgents}
              >
                <i className={`fas ${isArabic ? 'fa-arrow-right' : 'fa-arrow-left'}`} />
              </button>
            )}
            <div className={styles.chatHeaderAvatar} style={{ '--avatar-bg': bg }}>
              {getInitials(agent.name)}
            </div>
            <div>
              <div className={styles.modalTitle}>{agent.name}</div>
              <div className={styles.modalSub}>{agent.description ?? ''}</div>
            </div>
          </div>

          <div className={styles.chatHeaderRight}>
            {/* End conversation — only once at least one full exchange completed */}
            {chatId && !isDone && (
              <button
                className={styles.doneConvBtn}
                type="button"
                onClick={() => setIsDone(true)}
              >
                <i className="fas fa-flag-checkered" aria-hidden="true" />
                {strings.feedbackDone}
              </button>
            )}

            <button
              className={styles.closeBtn}
              onClick={() => setFullscreen(f => !f)}
              title={fullscreen ? strings.exitFullscreen : strings.fullscreen}
              aria-label={fullscreen ? strings.exitFullscreen : strings.fullscreen}
              aria-pressed={fullscreen}
            >
              <i className={`fas ${fullscreen ? 'fa-compress' : 'fa-expand'}`} />
            </button>

            <button className={styles.closeBtn} onClick={handleClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}>
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Welcome screen — shown before first message */}
        {!hasMessages && (
          <div className={styles.chatWelcome}>
            <div className={styles.chatWelcomeAvatar} style={{ '--avatar-bg': bg }}>
              {getInitials(agent.name)}
            </div>
            <p className={styles.chatWelcomeStartLine}>
              {strings.startConversationWith} <strong className={styles.chatWelcomeStartName}>{agent.name}</strong>
            </p>
            <p className={styles.chatWelcomeDesc}>{agent.description}</p>

            {agent.system_prompt && (
              <p className={styles.chatWelcomeSystemPrompt} dir="auto" title={agent.system_prompt}>
                {firstLine(agent.system_prompt)}
              </p>
            )}
            {agent.learned_behavior && (
              <p className={styles.chatWelcomeBehavior} dir="auto" title={agent.learned_behavior}>
                <i className="fas fa-brain" aria-hidden="true" />
                {firstLine(agent.learned_behavior)}
              </p>
            )}
            <p className={styles.chatWelcomeMeta}>
              <i className="fas fa-file-lines" aria-hidden="true" />
              {docCount} {strings.docs ?? 'docs'}
            </p>
          </div>
        )}

        {/* Message thread */}
        {hasMessages && (
          <div className={styles.chatBody}>
            <ChatMessages
              messages={messages}
              isLoading={isLoading}
              onSpeak={speak}
              onStopSpeaking={stopSpeaking}
              speakingMessageId={speakingMessageId}
              onCitationClick={handleCitationClick}
              onRetry={regenerate}
            />
          </div>
        )}

        {/* Input / rating */}
        {isDone ? (
          <RatingBar
            rating={rating}
            isGenerating={isRating}
            noNewBehavior={noNewBehavior}
            onRate={handleRate}
          />
        ) : (
          <div className={styles.chatComposer}>
            {latestUpload && (
              <div className={styles.chatUploadBarArea} role="status" aria-live="polite">
                {showUploadsPanel && hasMoreUploads && (
                  <div className={styles.chatUploadPanel}>
                    {uploads.slice(0, -1).reverse().map((item) => (
                      <div key={item.id} className={styles.chatUploadPanelRow}>
                        <i
                          className={`fas ${
                            item.status === 'done'
                              ? 'fa-circle-check'
                              : item.status === 'error'
                                ? 'fa-circle-xmark'
                                : 'fa-spinner fa-spin'
                          } ${styles.chatUploadPanelRowIcon} ${
                            item.status === 'done'
                              ? styles.chatUploadPanelRowIconDone
                              : item.status === 'error'
                                ? styles.chatUploadPanelRowIconError
                                : ''
                          }`}
                        />
                        <div
                          className={`${styles.chatUploadPanelRowName} ${item.status === 'done' && (item.documentId || (item.localDocId && getLocalBlobMeta(item.localDocId))) ? styles.uploadRowClickable : ''}`}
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
                          className={styles.chatUploadPanelRowRemove}
                          aria-label={strings.agentChatUploadRemoveTitle}
                          title={strings.agentChatUploadRemoveTitle}
                          onClick={(e) => {
                            e.stopPropagation()
                            removeUpload(item.id)
                          }}
                        >
                          <i className="fas fa-xmark" aria-hidden="true" />
                        </button>
                        <div className={styles.chatUploadPanelRowTrack}>
                          <div
                            className={`${styles.chatUploadBarFill} ${
                              item.status === 'done'
                                ? styles.chatUploadBarFillDone
                                : item.status === 'error'
                                  ? styles.chatUploadBarFillError
                                  : ''
                            }`}
                            style={{ width: `${item.progress}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <button
                  type="button"
                  className={`${styles.chatUploadBar} ${hasMoreUploads ? styles.chatUploadBarClickable : ''} ${showUploadsPanel ? styles.chatUploadBarOpen : ''}`}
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
                    } ${styles.chatUploadBarIcon} ${
                      latestUpload.status === 'done'
                        ? styles.chatUploadBarIconDone
                        : latestUpload.status === 'error'
                          ? styles.chatUploadBarIconError
                          : ''
                    }`}
                  />
                  <div
                    className={`${styles.chatUploadBarName} ${latestUpload.status === 'done' && (latestUpload.documentId || (latestUpload.localDocId && getLocalBlobMeta(latestUpload.localDocId))) ? styles.uploadRowClickable : ''}`}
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
                      <span className={styles.chatUploadBarCount}>+{uploads.length - 1}</span>
                      <i
                        className={`fas ${showUploadsPanel ? 'fa-chevron-down' : 'fa-chevron-right'} ${styles.chatUploadBarChevron}`}
                      />
                    </>
                  )}

                  <button
                    type="button"
                    className={styles.chatUploadBarRemove}
                    aria-label={strings.agentChatUploadRemoveTitle}
                    title={strings.agentChatUploadRemoveTitle}
                    onClick={(e) => {
                      e.stopPropagation()
                      removeUpload(latestUpload.id)
                    }}
                  >
                    <i className="fas fa-xmark" aria-hidden="true" />
                  </button>

                  <div className={styles.chatUploadBarTrack}>
                    <div
                      className={`${styles.chatUploadBarFill} ${
                        latestUpload.status === 'done'
                          ? styles.chatUploadBarFillDone
                          : latestUpload.status === 'error'
                            ? styles.chatUploadBarFillError
                            : ''
                      }`}
                      style={{ width: `${latestUpload.progress}%` }}
                    />
                  </div>

                  {/* The attachment is not one-off: it is indexed into the
                      agent's knowledge base and stays there. Saying so is the
                      difference between a deliberate choice and a silent change
                      to what the agent knows (BUG-A01). Occupies the space the
                      progress track gives up once the upload completes. */}
                  {latestUpload.status === 'done' && (
                    <span className={styles.chatUploadKbHint}>
                      <i className="fas fa-circle-info" aria-hidden="true" />
                      {strings.agentChatUploadKbHint}
                    </span>
                  )}
                </button>
              </div>
            )}

            <ChatInput
              key={inputResetKey}
              onSend={handleSendMessage}
              onStop={stop}
              // Disable the input both while a reply is streaming AND while
              // an attachment is still uploading. Without the upload guard,
              // a user could send a prompt and have the file race the
              // backend — the message would arrive without its attachment.
              isLoading={isLoading || hasUploadingFiles}
              placeholder={hasUploadingFiles
                ? (isArabic ? 'جارٍ رفع الملف…' : 'Uploading file…')
                : agentPlaceholder}
              draftKey={`draft:agent:${agentId}`}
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
              hidden
              onChange={handleFilesPicked}
            />
          </div>
        )}

        {/* Grows only in the fullscreen welcome state, floating the composer to
            the vertical centre (parity with the assistant / consultation hero).
            Collapses to zero height once the first message lands. */}
        <div className={styles.chatBottomSpacer} aria-hidden="true" />
      </div>

      {/* Trainer behavior proposal popup.
          onDismiss closes the popup *without* rejecting — the suggestion stays
          in the backend's pending_behavior so the user can revisit it next
          time they open this agent's chat. Only the explicit Reject button
          calls handleRejectProposal. */}
      {pendingBehavior && (
        <SuggestionPopup
          suggestion={pendingBehavior}
          onAccept={handleAcceptProposal}
          onReject={handleRejectProposal}
          onDismiss={() => setPendingBehavior(null)}
        />
      )}

        {/* In-modal document preview. Portaled to <body> so its z-index escapes
          the chat wrap's local stacking context (chatFullscreenWrap creates a
          z-index:10 context, which used to bury the viewer's toolbar under the
          z-index:900 header in fullscreen mode). Local-blob mode uses the
          original File for immediate preview; when a server-backed documentId
          exists, DocumentViewer fetches from the agent documents endpoint so
          previews persist across sessions. */}
      {openDoc && createPortal(
        <div className={styles.docPreviewSidebar} dir={isArabic ? 'rtl' : 'ltr'}>
          <Suspense fallback={<div className={styles.docPreviewLoading}>Loading viewer…</div>}>
            <DocumentViewer doc={openDoc} onClose={closeDocViewer} />
          </Suspense>
        </div>,
        document.body,
      )}
    </div>
  )
}
