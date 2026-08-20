import { useState, useCallback, useEffect, useRef } from 'react'
import { streamRagAssistant, pollChatThread, notifyRagUpload } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'
import { localizeError } from '@/utils/errorMessages'
import { parseBackendDate } from '@/utils/backendDates'
import { generateThreadId, readChatThread, writeChatThread, updateChatThreadMeta } from '@/services/chatHistory'
import { triggerTitleGeneration } from '@/services/chatTitleGenerator'

const STREAMING_ID = '__rag_streaming__'

function buildWelcome(content = '') {
  return { id: 'welcome', role: 'agent', agentId: 'consultation', content, timestamp: new Date() }
}

function encodeDocumentId(rawDocumentId) {
  if (!rawDocumentId) return null
  return btoa(unescape(encodeURIComponent(String(rawDocumentId))))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
}

function formatPageLabel(pages) {
  const unique = Array.from(new Set(pages.filter(n => Number.isFinite(n)))).sort((a, b) => a - b)
  if (unique.length === 0) return null

  const parts = []
  let start = unique[0]
  let prev = unique[0]

  for (let i = 1; i < unique.length; i += 1) {
    const current = unique[i]
    if (current === prev + 1) {
      prev = current
      continue
    }
    parts.push(start === prev ? String(start) : `${start}-${prev}`)
    start = current
    prev = current
  }

  parts.push(start === prev ? String(start) : `${start}-${prev}`)
  return parts.map(part => `p${part}`).join(', ')
}

// Convert backend citation payloads (saved from a streaming `done` event) into
// the source-row shape the FE renders. Shared between the live SSE handler and
// the cross-device hydration path so both produce identical metadata.
function mapCitationsToSources(citations, dateLocale = 'en-GB') {
  const mapped = (citations || []).map(c => {
    const uploadedAt = c.uploaded_at ? new Date(c.uploaded_at).toLocaleDateString(dateLocale) : null
    const meta = [
      c.uploaded_by_name ? `Uploaded by ${c.uploaded_by_name}` : null,
      uploadedAt,
    ].filter(Boolean).join('  ')
    const encodedDocId = encodeDocumentId(c.document_id)
    return {
      source: `${c.filename} — Page ${c.page_number}${meta ? `   (${meta})` : ''}`,
      relevance_score: c.relevance_score ?? 1,
      filename: c.filename,
      pageNumber: c.page_number,
      documentId: encodedDocId,
      mimeType: c.mime_type ?? null,
      uploadedBy: c.uploaded_by_name || null,
      uploadedAt,
    }
  })

  const grouped = new Map()
  for (const entry of mapped) {
    const key = entry.documentId || entry.filename
    if (!grouped.has(key)) {
      grouped.set(key, {
        ...entry,
        pageNumbers: [],
      })
    }
    const group = grouped.get(key)
    // Several chunks of one document collapse into a single card, so the card
    // reports that document's best match rather than whichever chunk happened
    // to arrive first (BUG-C05).
    if (Number.isFinite(entry.relevance_score)) {
      group.relevance_score = Math.max(group.relevance_score ?? 0, entry.relevance_score)
    }
    if (!group.documentId && entry.documentId) group.documentId = entry.documentId
    if (!group.mimeType && entry.mimeType) group.mimeType = entry.mimeType
    if (!group.uploadedBy && entry.uploadedBy) group.uploadedBy = entry.uploadedBy
    if (!group.uploadedAt && entry.uploadedAt) group.uploadedAt = entry.uploadedAt
    if (Number.isFinite(entry.pageNumber)) {
      group.pageNumbers.push(entry.pageNumber)
    }
  }

  return Array.from(grouped.values()).map(group => {
    const pageLabel = formatPageLabel(group.pageNumbers)
    const pageNumber = group.pageNumbers.length > 0
      ? Math.min(...group.pageNumbers)
      : null
    return {
      ...group,
      pageLabel,
      pageNumber,
    }
  })
}

// Convert raw Oracle messages (from getChatThread/pollChatThread) into frontend
// message objects. Two kinds of tool rows are recognised by their JSON payload:
//   - file_card  → emit a role='file' bubble (the bottom upload box).
//   - citations  → attach as `sources` to the most-recent agent message; do not
//                  emit a bubble of its own.
function hydrateBackendMessages(backendMessages, dateLocale = 'en-GB') {
  const out = []
  for (let idx = 0; idx < backendMessages.length; idx += 1) {
    const m = backendMessages[idx]

    if (m.role === 'tool') {
      let parsed = null
      try { parsed = JSON.parse(m.content) } catch { /* non-JSON tool row */ }

      if (parsed?.type === 'file_card') {
        const rawDocumentId = parsed.document_id ?? parsed.documentId ?? null
        out.push({
          id: idx + 1,
          role: 'file',
          fileName: parsed.filename,
          documentId: encodeDocumentId(rawDocumentId),
          timestamp: parseBackendDate(m.created_at),
        })
        continue
      }

      if (parsed?.type === 'citations' && Array.isArray(parsed.citations)) {
        const sources = mapCitationsToSources(parsed.citations, dateLocale)
        for (let j = out.length - 1; j >= 0; j -= 1) {
          if (out[j].role === 'agent') {
            out[j] = { ...out[j], sources }
            break
          }
        }
        continue
      }

      // Unknown tool row: skip rather than render JSON in a bubble.
      continue
    }

    out.push({
      id: idx + 1,
      role: m.role === 'assistant' ? 'agent' : m.role,
      agentId: 'consultation',
      content: m.content,
      timestamp: parseBackendDate(m.created_at),
    })
  }
  return out
}

/**
 * Chat hook for the RAG Consultation Agent.
 *
 * @param {object} options
 *   threadId {string|null}  When provided, restores that conversation from
 *                           localStorage or the backend. When null, starts fresh.
 *
 * Interface: { messages, sendMessage, isLoading, clearMessages }
 */
export function useRagChat({ threadId: initialThreadId = null } = {}) {
  const { strings, isArabic } = useLanguage()
  const dateLocale = strings?.calLocale || (isArabic ? 'ar-u-ca-gregory-nu-latn' : 'en-GB')

  const activeThreadIdRef = useRef(initialThreadId)
  // chatIdRef is the backend chat_id — same value as activeThreadIdRef for RAG
  // (the FE-generated thread ID is used as the backend chat_id on the first send).
  const chatIdRef = useRef(initialThreadId || null)
  const isLoadingThreadRef = useRef(!!initialThreadId)
  const idCounter = useRef(1)
  // Holds the AbortController for the in-flight stream so stop() can cancel it.
  const abortRef = useRef(null)
  // True from the moment a turn starts until it settles — see runTurn.
  const inFlightRef = useRef(false)

  const [messages, setMessages] = useState(() => {
    if (!initialThreadId) return []
    const saved = readChatThread(initialThreadId)
    const last = saved[saved.length - 1]
    const complete = saved.length > 0 && (last?.role === 'agent' || last?.role === 'assistant' || last?.role === 'file')
    if (complete) {
      idCounter.current = saved.reduce((max, m) => {
        const n = typeof m.id === 'number' ? m.id : Number.parseInt(m.id, 10)
        return Number.isFinite(n) ? Math.max(max, n) : max
      }, 1)
      return saved
    }
    return []
  })

  const [isLoading, setIsLoading] = useState(false)
  const [activeThreadId, setActiveThreadId] = useState(initialThreadId)

  // When the threadId prop changes, reload that thread from localStorage or
  // fall back to the backend (covers threads from other devices / sessions).
  useEffect(() => {
    // When the page syncs the active thread into the URL (e.g. ?thread=<id>),
    // the derived routeThreadId flips from null → the same id we already own.
    // That is NOT a real thread switch — skip so we don't wipe in-flight
    // streaming state by re-reading from localStorage.
    if (initialThreadId && initialThreadId === activeThreadIdRef.current) return

    isLoadingThreadRef.current = true
    activeThreadIdRef.current = initialThreadId
    chatIdRef.current = initialThreadId || null
    setActiveThreadId(initialThreadId)

    if (!initialThreadId) {
      idCounter.current = 1
      setMessages([])
      return
    }

    const saved = readChatThread(initialThreadId)
    const last = saved[saved.length - 1]
    const complete = saved.length > 0 && (last?.role === 'agent' || last?.role === 'assistant' || last?.role === 'file')

    if (complete) {
      idCounter.current = saved.reduce((max, m) => {
        const n = typeof m.id === 'number' ? m.id : Number.parseInt(m.id, 10)
        return Number.isFinite(n) ? Math.max(max, n) : max
      }, 1)
      setMessages(saved)
      return
    }

    // Empty OR last message is from user — backend's detached generation task
    // may still be running. Poll until the assistant row lands or timeout.
    const showAwaitingState = (baseMessages) => {
      idCounter.current = baseMessages.length || 1
      setMessages([
        ...baseMessages,
        {
          id: STREAMING_ID,
          role: 'agent',
          agentId: 'consultation',
          content: '',
          timestamp: new Date(),
          streaming: true,
        },
      ])
      setIsLoading(true)
    }

    if (saved.length > 0) {
      showAwaitingState(saved)
    } else {
      setMessages([])
    }

    const stop = pollChatThread(initialThreadId, {
      intervalMs: 2000,
      maxAttempts: 45,
      onPoll: (detail) => {
        const msgs = detail?.messages ?? []
        if (msgs.length === 0) return
        // File-card-only thread — already complete, no assistant reply expected
        const lastMeaningful = [...msgs].reverse().find(m => m.role !== 'system')
        if (lastMeaningful?.role === 'tool') {
          const hydrated = hydrateBackendMessages(msgs, dateLocale)
          idCounter.current = hydrated.length
          setMessages(hydrated)
          setIsLoading(false)
          return
        }
        if (!msgs.some(m => m.role === 'assistant')) {
          showAwaitingState(hydrateBackendMessages(msgs, dateLocale))
        }
      },
      onAssistant: (detail) => {
        const hydrated = hydrateBackendMessages(detail.messages, dateLocale)
        idCounter.current = hydrated.length
        setMessages(hydrated)
        setIsLoading(false)
      },
      onTimeout: () => {
        setMessages(prev => prev.map(m => (
          m.id === STREAMING_ID
            ? {
                ...m,
                id: 'timeout',
                content: '⚠️ Response timed out. Please send the message again.',
                streaming: false,
              }
            : m
        )))
        setIsLoading(false)
      },
      onError: () => {
        if (saved.length > 0) {
          idCounter.current = saved.reduce((max, m) => {
            const n = typeof m.id === 'number' ? m.id : Number.parseInt(m.id, 10)
            return Number.isFinite(n) ? Math.max(max, n) : max
          }, 1)
          setMessages(saved)
        }
        setIsLoading(false)
      },
    })

    return () => stop()
  }, [initialThreadId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Keep welcome text in sync when language switches (only if welcome-only state).
  useEffect(() => {
    setMessages(prev => {
      if (prev.length === 1 && prev[0].id === 'welcome') {
        return []
      }
      return prev
    })
  }, [strings.chatWelcome])

  const nextId = () => { idCounter.current += 1; return idCounter.current }

  // Streams one consultation turn built on top of `baseMessages`. Shared by
  // sendMessage (base = current thread) and regenerate (base minus last reply).
  const runTurn = useCallback(async (trimmed, baseMessages, attachments = []) => {
    // Synchronous re-entrancy guard. `isLoading` is React state, so it does not
    // flip until the next render: three Send clicks (or two fast Enters) inside
    // one tick all passed the isLoading check and opened three concurrent
    // streams against the same thread — each one a full billed completion, and
    // invisible in the UI because the transcript still showed one turn
    // (BUG-U02). A ref updates immediately, so the second call returns here.
    if (inFlightRef.current) return
    const isFirstMessage = !baseMessages.some(m => m.role === 'user')

    if (!activeThreadIdRef.current) {
      activeThreadIdRef.current = generateThreadId()
      setActiveThreadId(activeThreadIdRef.current)
    }
    if (!chatIdRef.current) {
      chatIdRef.current = activeThreadIdRef.current
    }

    // Flush pending attachments — add file cards and notify the backend
    // atomically at send time so the thread ID is always known.
    const normalizeAttachment = (entry) => {
      if (!entry) return null
      if (typeof entry === 'string') return { fileName: entry, documentId: null }
      if (typeof entry === 'object') {
        const fileName = entry.fileName || entry.name
        if (!fileName) return null
        return { fileName, documentId: entry.documentId ?? entry.document_id ?? null }
      }
      return null
    }

    const normalizedAttachments = attachments.map(normalizeAttachment).filter(Boolean)

    const fileMsgs = []
    const newlyUploaded = []
    for (const { fileName, documentId } of normalizedAttachments) {
      fileMsgs.push({
        id: nextId(),
        role: 'file',
        fileName,
        documentId: encodeDocumentId(documentId),
        timestamp: new Date(),
      })
      newlyUploaded.push(fileName)
      notifyRagUpload(chatIdRef.current, fileName, documentId || null).catch(() => { /* non-critical */ })
    }

    const userMsg = { id: nextId(), role: 'user', content: trimmed, timestamp: new Date() }
    const streamingMsg = {
      id: STREAMING_ID,
      role: 'agent',
      agentId: 'consultation',
      content: '',
      timestamp: new Date(),
      streaming: true,
    }
    setMessages([...baseMessages, ...fileMsgs, userMsg, streamingMsg])
    inFlightRef.current = true
    setIsLoading(true)

    // Collect filenames from all file-card messages on this turn's base plus
    // any just flushed above. These restrict retrieval to those documents so
    // citations stay anchored across devices (file_card rows are persisted to
    // chat_history by /rag-assistant/upload-event).
    const threadFilenames = [...baseMessages, ...fileMsgs]
      .filter(m => m.role === 'file' && m.fileName)
      .map(m => m.fileName)

    const controller = new AbortController()
    abortRef.current = controller

    await streamRagAssistant(
      trimmed,
      35,
      chatIdRef.current,
      threadFilenames.length ? threadFilenames : null,
      newlyUploaded.length ? newlyUploaded : null,
      (token) => {
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID ? { ...m, content: m.content + token } : m
        ))
      },
      ({ chat_id, sources: rawSources }) => {
        abortRef.current = null
        if (chat_id) chatIdRef.current = chat_id

        const sources = mapCitationsToSources(rawSources, dateLocale)

        const finalId = nextId()
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID
            ? { ...m, id: finalId, sources, streaming: false }
            : m
        ))
        inFlightRef.current = false
        setIsLoading(false)

        if (isFirstMessage && chat_id) {
          const threadId = activeThreadIdRef.current
          triggerTitleGeneration(chat_id, trimmed, (title) => {
            updateChatThreadMeta(threadId, { title })
          })
        }
      },
      (errMsg) => {
        abortRef.current = null
        const label = isArabic ? 'خطأ' : 'Error'
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID
            ? { ...m, id: nextId(), content: `⚠️ **${label}:** ${localizeError(errMsg, isArabic)}`, streaming: false }
            : m
        ))
        inFlightRef.current = false
        setIsLoading(false)
      },
      undefined,
      { signal: controller.signal },
    )
  }, [dateLocale])

  const sendMessage = useCallback(async (text, attachments = []) => {
    const trimmed = text.trim()
    if (!trimmed) return
    await runTurn(trimmed, messages.filter(m => m.id !== STREAMING_ID), attachments)
  }, [messages, runTurn])

  // Abort the in-flight stream, keeping whatever text already arrived. An empty
  // placeholder (no tokens yet) is dropped so no blank agent bubble lingers.
  // Abort the in-flight stream, keeping whatever text already arrived.
  //
  // The bubble is now kept either way. Dropping an empty one left the user with
  // a bare question, no sign of what happened, and — because Retry is only
  // offered on the most recent assistant message — the Retry affordance landed
  // on the PREVIOUS answer instead of the one they just stopped (BUG-C02).
  // A stopped notice keeps the turn visible and keeps Retry pointed at it.
  const stop = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    inFlightRef.current = false
    setIsLoading(false)
    setMessages(prev => {
      const streaming = prev.find(m => m.id === STREAMING_ID)
      if (!streaming) return prev
      const partial = String(streaming.content || '').trim()
      return prev.map(m => m.id === STREAMING_ID
        ? { ...m, id: nextId(), streaming: false, content: partial || strings.chatStopped, stopped: !partial }
        : m)
    })
  }, [strings])

  // Re-run the LLM on the most recent user turn, replacing the current reply.
  // Document filters are rebuilt from the surviving file cards inside runTurn.
  const regenerate = useCallback(() => {
    if (isLoading) return
    let pos = -1
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === 'user') { pos = i; break }
    }
    if (pos === -1) return
    runTurn(String(messages[pos].content || ''), messages.slice(0, pos), [])
  }, [messages, isLoading, runTurn])

  const clearMessages = useCallback(() => {
    activeThreadIdRef.current = null
    chatIdRef.current = null
    setActiveThreadId(null)
    idCounter.current = 1
    setMessages([])
  }, [strings.chatWelcome])

  // Add a file-card message into the persisted messages array.
  // Creates a thread ID on first call so the card survives page refresh.
  const addFileCard = useCallback((fileName, rawDocumentId = null) => {
    if (!activeThreadIdRef.current) {
      activeThreadIdRef.current = generateThreadId()
      setActiveThreadId(activeThreadIdRef.current)
    }
    if (!chatIdRef.current) {
      chatIdRef.current = activeThreadIdRef.current
    }
    const documentId = encodeDocumentId(rawDocumentId)
    const msg = { id: nextId(), role: 'file', fileName, documentId, timestamp: new Date() }
    setMessages(prev => [...prev, msg])
    return activeThreadIdRef.current
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Persist to localStorage whenever messages change (requires an active thread).
  // Skip the first fire after a thread load so we don't bump updatedAt.
  // Never persist the in-progress streaming placeholder.
  useEffect(() => {
    if (isLoadingThreadRef.current) {
      isLoadingThreadRef.current = false
      return
    }
    const threadId = activeThreadIdRef.current
    if (!threadId) return
    const stable = messages.filter(m => m.id !== STREAMING_ID)
    writeChatThread(threadId, stable, { agentId: 'consultation' })
  }, [messages])

  return { messages, sendMessage, isLoading, clearMessages, addFileCard, threadId: activeThreadId, stop, regenerate }
}