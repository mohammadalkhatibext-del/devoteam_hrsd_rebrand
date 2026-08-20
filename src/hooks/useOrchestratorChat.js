/**
 * useOrchestratorChat — chat hook for the Home page.
 *
 * Routes each message through the orchestrator which classifies intent and
 * delegates to the right backend agent:
 *   - scheduling  → ai_scheduler  (calendar, HitL confirmation)
 *   - rag         → rag_assistant (document retrieval + citations)
 *   - general     → general work agent
 *
 * Responses are streamed via SSE so long answers appear word-by-word.
 *
 * @param {object} options
 *   threadId {string|null}  When provided, restores that specific conversation.
 *                           When null, starts fresh from the welcome message.
 *
 * Interface: { messages, sendMessage, isLoading, clearMessages }
 */

import { useState, useCallback, useRef, useEffect } from 'react'
import { streamOrchestratorMessage, pollChatThread, notifyAssistantUpload } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'
import { localizeError } from '@/utils/errorMessages'
import { generateThreadId, readChatThread, writeChatThread, updateChatThreadMeta } from '@/services/chatHistory'
import { triggerTitleGeneration } from '@/services/chatTitleGenerator'
import { encodeDocumentId } from '@/utils/documentIds'
import { parseBackendDate } from '@/utils/backendDates'

// Agent label shown in the message bubble for each routing outcome.
// "redirect" reuses 'assistant' since the bubble is rendered by the orchestrator.
const AGENT_LABELS = {
  scheduling: 'scheduler',
  rag:        'consultation',
  general:    'assistant',
  redirect:   'assistant',
}

// Sentinel ID used for the in-progress streaming message.
const STREAMING_ID = '__streaming__'

// ── Sticky attachments per thread ──────────────────────────────────────────
// The orchestrator's `document` intent + zero attachments → redirect to RAG.
// Without this cache, a user who uploads a file and asks a follow-up gets
// punted to the consultation page mid-conversation because only the first
// turn carries the extracted text. We keep the extracts in localStorage keyed
// by thread id so the orchestrator continues to see the document on every
// subsequent turn (and across refreshes).
const STICKY_KEY_PREFIX = 'orchestrator_sticky_attachments__'

function loadStickyAttachments(threadId) {
  if (!threadId) return []
  try {
    const raw = localStorage.getItem(STICKY_KEY_PREFIX + threadId)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch { return [] }
}

function saveStickyAttachments(threadId, list) {
  if (!threadId) return
  try {
    if (!list || list.length === 0) {
      localStorage.removeItem(STICKY_KEY_PREFIX + threadId)
    } else {
      localStorage.setItem(STICKY_KEY_PREFIX + threadId, JSON.stringify(list))
    }
  } catch { /* storage unavailable — sticky attachments are best-effort */ }
}

function mergeAttachments(prev, next) {
  const byKey = new Map()
  for (const a of [...prev, ...next]) {
    if (!a || !a.filename || !a.text) continue
    byKey.set(a.filename, { filename: a.filename, text: a.text })
  }
  return Array.from(byKey.values())
}

function buildWelcome(isArabic) {
  return {
    id:        'welcome',
    role:      'agent',
    agentId:   'assistant',
    content:   isArabic
      ? 'مرحباً! أنا مساعدك التنفيذي الذكي. يمكنني مساعدتك في إدارة التقويم، والبحث في الوثائق، والإجابة على أسئلة الموارد البشرية. كيف يمكنني خدمتك؟'
      : "Hello! I'm your AI Executive Assistant. I can help you manage your calendar, search policy documents, or answer HR and work-related questions. How can I help you today?",
    timestamp: new Date(),
  }
}

export function useOrchestratorChat({ threadId: initialThreadId = null } = {}) {
  const { isArabic, strings } = useLanguage()
  const dateLocale = strings?.calLocale || (isArabic ? 'ar-u-ca-gregory-nu-latn' : 'en-GB')

  const activeThreadIdRef = useRef(initialThreadId)
  const isLoadingThreadRef = useRef(!!initialThreadId)
  // Holds a thread id this session just minted in runTurn, waiting for the page
  // to mirror it into the URL (?thread=<id>). That round-trip arrives back as a
  // "new" initialThreadId and must NOT restart thread loading — it would wipe
  // the stream in flight. Consumed on first match, so a later return to the
  // same thread hydrates normally.
  //
  // This replaces a guard that compared initialThreadId against
  // activeThreadIdRef, which is SEEDED with initialThreadId: on a direct load
  // of /assistant?thread=<id> it matched instantly and the effect bailed before
  // it could poll the backend. A thread whose reply landed after the user
  // navigated away has no complete copy in localStorage, so it rendered as an
  // empty welcome screen until an unrelated thread switch let the effect run.
  const pendingUrlSyncRef = useRef(null)
  const chatIdRef = useRef(null)
  const idCounter = useRef(1)
  // Holds the AbortController for the in-flight stream so stop() can cancel it.
  const abortRef = useRef(null)
  // True from the moment a turn starts until it settles — see runTurn.
  const inFlightRef = useRef(false)
  // Sticky attachments for the active thread (filename + extracted text).
  // Seeded from localStorage when restoring, rebuilt on every sendMessage,
  // and replayed to the backend on every turn so the orchestrator never
  // sees "document intent + no attachments" once a file has been uploaded.
  const stickyAttachmentsRef = useRef(loadStickyAttachments(initialThreadId))

  const [messages, setMessages] = useState(() => {
    if (!initialThreadId) return []
    const saved = readChatThread(initialThreadId)
    const last = saved[saved.length - 1]
    const complete = saved.length > 0 && (last?.role === 'agent' || last?.role === 'assistant')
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

  // When the threadId prop changes (user clicked a different history item),
  // load that thread and reset all session state.
  useEffect(() => {
    // The page syncs the active thread into the URL (?thread=<id>). When that
    // round-trips back it is not a navigation — skip so we don't wipe the
    // stream in flight. Any other id, including a direct load of this same
    // thread, falls through to the hydration path below.
    if (initialThreadId && initialThreadId === pendingUrlSyncRef.current) {
      pendingUrlSyncRef.current = null
      return
    }

    isLoadingThreadRef.current = true
    activeThreadIdRef.current = initialThreadId
    chatIdRef.current = initialThreadId || null
    setActiveThreadId(initialThreadId)
    // Rehydrate sticky attachments for the new thread (or wipe for a fresh chat).
    stickyAttachmentsRef.current = loadStickyAttachments(initialThreadId)

    if (!initialThreadId) {
      idCounter.current = 1
      setMessages([])
      return
    }

    const saved = readChatThread(initialThreadId)
    const last = saved[saved.length - 1]
    const complete = saved.length > 0 && (last?.role === 'agent' || last?.role === 'assistant')

    if (complete) {
      idCounter.current = saved.reduce((max, m) => {
        const n = typeof m.id === 'number' ? m.id : Number.parseInt(m.id, 10)
        return Number.isFinite(n) ? Math.max(max, n) : max
      }, 1)
      setMessages(saved)
      return
    }

    // Empty OR last message is from user — backend's detached generation task
    // may still be running. Poll the chat-history endpoint until the assistant
    // row lands or the timeout expires. While polling, render the user message
    // plus an empty streaming bubble so the UI matches the live-stream state.
    const hydrateFromBackend = (msgs) => {
      const out = []
      for (let idx = 0; idx < msgs.length; idx += 1) {
        const m = msgs[idx]

        if (m.role === 'tool') {
          let parsed = null
          try { parsed = JSON.parse(m.content) } catch { /* ignore */ }
          if (parsed?.type === 'file_card') {
            const rawId = parsed.document_id ?? parsed.documentId ?? null
            out.push({
              id: idx + 1,
              role: 'file',
              fileName: parsed.filename,
              documentId: encodeDocumentId(rawId),
              timestamp: parseBackendDate(m.created_at),
            })
          }
          continue
        }

        // Two shapes carry a redirect: "redirect:<target>" (the assistant
        // declined and pointed elsewhere) and "general+redirect:<target>" (it
        // answered and also offered a route). The backend keeps them distinct
        // so follow-up intent inheritance only fires on the first — but both
        // render the same CTA, so match the target in either.
        let redirectTo = null
        if (typeof m.action_type === 'string') {
          const target = m.action_type.split('redirect:')[1]
          if (target === 'rag' || target === 'scheduler' || target === 'tasks') redirectTo = target
        }
        out.push({
          id: idx + 1,
          role: m.role === 'assistant' ? 'agent' : m.role,
          agentId: 'assistant',
          content: m.content,
          timestamp: parseBackendDate(m.created_at),
          ...(redirectTo ? { redirectTo } : {}),
        })
      }
      return out
    }

    const showAwaitingState = (baseMessages) => {
      idCounter.current = baseMessages.length || 1
      setMessages([
        ...baseMessages,
        {
          id: STREAMING_ID,
          role: 'agent',
          agentId: 'assistant',
          content: '',
          timestamp: new Date(),
          streaming: true,
        },
      ])
      setIsLoading(true)
    }

    // Initial render while we wait for the first poll: show whatever localStorage
    // has (welcome + user message at minimum) so the user is not staring at a
    // blank page during the round-trip.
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
        if (msgs.length > 0 && !msgs.some(m => m.role === 'assistant')) {
          showAwaitingState(hydrateFromBackend(msgs))
        }
      },
      onAssistant: (detail) => {
        const hydrated = hydrateFromBackend(detail.messages)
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
                content: isArabic
                  ? '⚠️ انتهت مهلة الاستجابة. يرجى إعادة إرسال الرسالة.'
                  : '⚠️ Response timed out. Please send the message again.',
                streaming: false,
              }
            : m
        )))
        setIsLoading(false)
      },
      onError: () => {
        // Backend unreachable / 404 — fall back to whatever localStorage has.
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

  const nextId = () => { idCounter.current += 1; return idCounter.current }

  // Streams one orchestrator turn built on top of `baseMessages`. Shared by
  // sendMessage (base = current thread) and regenerate (base = thread minus the
  // last reply + its user turn, which is then re-appended and re-sent).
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
      // The page mirrors this into ?thread=<id>; flag it so the round-trip
      // doesn't look like a navigation and restart thread loading mid-stream.
      pendingUrlSyncRef.current = activeThreadIdRef.current
      setActiveThreadId(activeThreadIdRef.current)
    }
    if (!chatIdRef.current) {
      chatIdRef.current = activeThreadIdRef.current
    }

    // File cards rendered as chips below the user prompt. ChatMessages picks
    // up consecutive role:'file' rows and attaches them to the next user
    // message (see ChatMessages.jsx). The orchestrator backend still receives
    // the extracted text as `attachments`; the cards are a UI-only artefact.
    const fileMsgs = (attachments || [])
      .filter((a) => a && (a.fileName || a.filename))
      .map((a) => ({
        id: nextId(),
        role: 'file',
        fileName: a.fileName || a.filename,
        documentId: a.documentId ?? null,
        timestamp: new Date(),
      }))

    const userMsg = {
      id:        nextId(),
      role:      'user',
      content:   trimmed,
      timestamp: new Date(),
    }

    // Inject streaming placeholder immediately
    const streamingMsg = {
      id:        STREAMING_ID,
      role:      'agent',
      agentId:   'assistant',
      content:   '',
      timestamp: new Date(),
      streaming: true,
    }

    setMessages([...baseMessages, ...fileMsgs, userMsg, streamingMsg])
    inFlightRef.current = true
    setIsLoading(true)

    // Build history from the base snapshot (turns before this user message).
    const history = baseMessages
      .filter(m => m.role === 'user' || m.role === 'agent')
      .map(m => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.content }))

    const currentChatId = chatIdRef.current

    // Persist a file_card row for every attachment, even ones without a
    // server-side document_id. Without this, attachments uploaded in one
    // session don't surface as chips when the thread is re-opened on a
    // different device — the only place that knew about them was the
    // in-memory `attachments` array.
    const uploadEvents = (attachments || [])
      .filter((a) => a && (a.filename || a.fileName))
      .map((a) => notifyAssistantUpload(
        currentChatId,
        a.filename || a.fileName,
        a.documentIdRaw || null,
      ))

    if (uploadEvents.length > 0) {
      try {
        await Promise.all(uploadEvents)
      } catch (err) {
        console.warn('Assistant upload-event failed:', err)
      }
    }

    // Backend Attachment schema only accepts `filename` and `text`. Strip
    // the UI-only fields (fileName, documentId) so we don't tickle a
    // Pydantic validation error on stricter configurations.
    const newApiAttachments = (attachments || [])
      .filter((a) => a && (a.filename || a.fileName) && a.text)
      .map((a) => ({ filename: a.filename || a.fileName, text: a.text }))

    // Merge with sticky cache so follow-up turns keep document context.
    // Without this, the orchestrator sees "document intent + no attachments"
    // on every message after the first and redirects to the RAG page.
    const apiAttachments = mergeAttachments(stickyAttachmentsRef.current, newApiAttachments)
    stickyAttachmentsRef.current = apiAttachments
    saveStickyAttachments(currentChatId, apiAttachments)

    const controller = new AbortController()
    abortRef.current = controller

    await streamOrchestratorMessage(
      trimmed,
      currentChatId,
      history,
      apiAttachments,

      // onToken — append to the streaming bubble
      (token) => {
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID ? { ...m, content: m.content + token } : m
        ))
      },

      // onDone — finalize the message with real ID, agent label, sources, redirect
      ({ agent_used, chat_id, sources, redirect_to }) => {
        abortRef.current = null
        chatIdRef.current = chat_id

        const formattedSources = (sources ?? []).map(c => {
          const uploadedAt = c.uploaded_at ? new Date(c.uploaded_at).toLocaleDateString(dateLocale) : null
          const meta = [
            c.uploaded_by_name ? `Uploaded by ${c.uploaded_by_name}` : null,
            uploadedAt,
          ].filter(Boolean).join('  ')
          return {
            source:          `${c.filename} — Page ${c.page_number}${meta ? `   (${meta})` : ''}`,
            relevance_score: c.relevance_score ?? 1,
          }
        })

        const finalId = nextId()
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID
            ? {
                ...m,
                id:         finalId,
                agentId:    AGENT_LABELS[agent_used] ?? 'assistant',
                sources:    formattedSources,
                redirectTo: redirect_to ?? null,
                streaming:  false,
              }
            : m
        ))

        inFlightRef.current = false
        setIsLoading(false)

        // Fire-and-forget title generation after first AI reply
        if (isFirstMessage && chat_id) {
          const threadId = activeThreadIdRef.current
          triggerTitleGeneration(chat_id, trimmed, (title) => {
            updateChatThreadMeta(threadId, { title })
          })
        }
      },

      // onError — replace streaming bubble with error
      (errMsg) => {
        abortRef.current = null
        const label = isArabic ? 'خطأ' : 'Error'
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID
            ? {
                ...m,
                id:       nextId(),
                content:  `⚠️ **${label}:** ${localizeError(errMsg, isArabic)}`,
                streaming: false,
              }
            : m
        ))
        inFlightRef.current = false
        setIsLoading(false)
      },

      // onStatus — optional: could surface in UI; ignored for now
      (_status) => {},

      { signal: controller.signal },
    )
  }, [dateLocale, isArabic])

  const sendMessage = useCallback(async (text, attachments = []) => {
    const trimmed = text.trim()
    if (!trimmed) return
    await runTurn(trimmed, messages.filter(m => m.id !== STREAMING_ID), attachments)
  }, [messages, runTurn])

  // Abort the in-flight stream, keeping whatever text already arrived. An empty
  // placeholder (no tokens yet) is dropped so no blank agent bubble lingers.
  const stop = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    inFlightRef.current = false
    setIsLoading(false)
    setMessages(prev => {
      const streaming = prev.find(m => m.id === STREAMING_ID)
      if (!streaming) return prev
      if (String(streaming.content || '').trim()) {
        return prev.map(m => m.id === STREAMING_ID ? { ...m, id: nextId(), streaming: false } : m)
      }
      return prev.filter(m => m.id !== STREAMING_ID)
    })
  }, [])

  // Re-run the LLM on the most recent user turn, replacing the current reply.
  // Document context is preserved via the sticky-attachments ref inside runTurn.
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
    // Drop the sticky attachments for the thread we're leaving so a brand-new
    // chat doesn't inherit stale document context.
    saveStickyAttachments(activeThreadIdRef.current, [])
    stickyAttachmentsRef.current = []
    activeThreadIdRef.current = null
    chatIdRef.current = null
    setActiveThreadId(null)
    idCounter.current = 1
    setMessages([])
  }, [isArabic])

  // Persist to localStorage whenever messages change (requires an active thread).
  useEffect(() => {
    if (isLoadingThreadRef.current) {
      isLoadingThreadRef.current = false
      return
    }
    const threadId = activeThreadIdRef.current
    if (!threadId) return
    // Don't persist the in-progress streaming placeholder
    const stable = messages.filter(m => m.id !== STREAMING_ID)
    writeChatThread(threadId, stable, { agentId: 'assistant' })
  }, [messages])

  return { messages, sendMessage, isLoading, clearMessages, threadId: activeThreadId, stop, regenerate }
}

