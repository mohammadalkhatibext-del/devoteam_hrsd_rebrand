import { useState, useCallback, useMemo, useRef, useEffect } from 'react'
import { streamTaskManagerMessage, getChatThread } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'
import { localizeError } from '@/utils/errorMessages'
import { parseBackendDate } from '@/utils/backendDates'
import { generateThreadId, readChatThread, writeChatThread, updateChatThreadMeta } from '@/services/chatHistory'
import { triggerTitleGeneration } from '@/services/chatTitleGenerator'

const STREAMING_ID = '__sched_streaming__'
const WELCOME_ID = 'welcome'

function buildWelcome() {
  // Content is intentionally empty: the live text is resolved at render time
  // from the language context (see `localizedMessages` below). Baking the
  // string in here froze whichever language was active at mount, and a thread
  // restored from localStorage replayed that frozen copy for ever.
  return {
    id: WELCOME_ID,
    role: 'agent',
    content: '',
    timestamp: new Date(),
  }
}

/**
 * @param {object} options
 *   threadId {string|null}  When provided, restores that specific conversation.
 *                           When null, starts fresh from the welcome message.
 *
 * Interface: { messages, sendMessage, isLoading, clearMessages }
 */
export function useTaskManagerChat({ threadId: initialThreadId = null } = {}) {
  const { isArabic, strings } = useLanguage()

  const activeThreadIdRef = useRef(initialThreadId)
  const isLoadingThreadRef = useRef(!!initialThreadId)
  const chatIdRef = useRef(null)
  const idCounter = useRef(1)
  // Holds the AbortController for the in-flight stream so stop() can cancel it.
  const abortRef = useRef(null)
  // True from the moment a turn starts until it settles — see runTurn.
  const inFlightRef = useRef(false)

  const [messages, setMessages] = useState(() => {
    if (!initialThreadId) return [buildWelcome()]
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
    return [buildWelcome()]
  })

  const [isLoading, setIsLoading] = useState(false)
  // Mirror the active thread in state so the consuming component can pin it
  // to the URL — keeps the chat alive across page navigations.
  const [activeThreadId, setActiveThreadId] = useState(initialThreadId)

  // When the threadId prop changes (user clicked a different history item),
  // load that thread and reset all session state.
  useEffect(() => {
    // The page syncs the active thread into the URL (?thread=<id>). When that
    // round-trips back as a new initialThreadId that equals the one we already
    // own, it's a no-op — skip so we don't wipe in-flight streaming state.
    if (initialThreadId && initialThreadId === activeThreadIdRef.current) return

    isLoadingThreadRef.current = true
    activeThreadIdRef.current = initialThreadId
    // Use the thread ID as the backend chat_id so localStorage key and DB key
    // always match. Previously this was always reset to null, which caused the
    // backend to generate a new UUID on the first send — a different key from
    // what localStorage used, so sidebar links always opened to a blank chat.
    chatIdRef.current = initialThreadId || null
    setActiveThreadId(initialThreadId)

    if (!initialThreadId) {
      idCounter.current = 1
      setMessages([buildWelcome()])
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

    // Empty OR last message is from user (stream was cut off) — try backend.
    let cancelled = false
    setMessages([buildWelcome()])
    ;(async () => {
      try {
        const detail = await getChatThread(initialThreadId)
        if (cancelled) return
        const isInternalJson = (content) => {
          const t = (content || '').trim()
          // Catch pure JSON objects/arrays.
          if (t.startsWith('{') || t.startsWith('[')) {
            try { JSON.parse(t); return true } catch { /* fall through */ }
          }
          // Catch mixed prose containing an embedded tool-call JSON block.
          if (/\{\s*"tool"\s*:/.test(t)) return true
          // Catch protocol-like internal strings that should never render.
          if (/^tool execution result\s*:/i.test(t)) return true
          // Catch fenced JSON payloads echoed by the model.
          if (/```(?:json)?\s*[\[{]/i.test(t)) return true
          return false
        }
        const backendHasAssistant = detail?.messages?.some(m => m.role === 'assistant')
        if (backendHasAssistant) {
          const hydrated = detail.messages
            .filter(m => m.role !== 'tool' && !isInternalJson(m.content))
            .map((m, idx) => ({
              id: idx + 1,
              role: m.role === 'assistant' ? 'agent' : m.role,
              content: m.content,
              timestamp: parseBackendDate(m.created_at),
            }))
          idCounter.current = hydrated.length
          setMessages(hydrated)
        } else if (saved.length > 0) {
          idCounter.current = saved.reduce((max, m) => {
            const n = typeof m.id === 'number' ? m.id : Number.parseInt(m.id, 10)
            return Number.isFinite(n) ? Math.max(max, n) : max
          }, 1)
          setMessages(saved)
        }
      } catch {
        if (saved.length > 0) { setMessages(saved) }
      }
    })()
    return () => { cancelled = true }
  }, [initialThreadId]) // eslint-disable-line react-hooks/exhaustive-deps

  const nextId = () => { idCounter.current += 1; return idCounter.current }

  // Streams one task-manager turn on top of `baseMessages`. Shared by
  // sendMessage (base = current thread) and regenerate (base minus last reply).
  const runTurn = useCallback(async (trimmed, baseMessages) => {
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

    const userMsg = { id: nextId(), role: 'user', content: trimmed, timestamp: new Date() }
    const streamingMsg = {
      id: STREAMING_ID,
      role: 'agent',
      content: '',
      timestamp: new Date(),
      streaming: true,
    }
    setMessages([...baseMessages, userMsg, streamingMsg])
    inFlightRef.current = true
    setIsLoading(true)

    const controller = new AbortController()
    abortRef.current = controller

    await streamTaskManagerMessage(
      trimmed,
      chatIdRef.current,
      (token) => {
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID ? { ...m, content: m.content + token } : m
        ))
      },
      ({ chat_id }) => {
        abortRef.current = null
        if (chat_id) chatIdRef.current = chat_id

        const finalId = nextId()
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID ? { ...m, id: finalId, streaming: false } : m
        ))
        inFlightRef.current = false
        setIsLoading(false)

        // Notify the calendar view that the agent may have mutated Outlook.
        window.dispatchEvent(new CustomEvent('calendar:refresh'))

        if (isFirstMessage && chat_id) {
          const threadId = activeThreadIdRef.current
          triggerTitleGeneration(chat_id, trimmed, (title) => {
            updateChatThreadMeta(threadId, { title })
          })
        }
      },
      (errMsg) => {
        abortRef.current = null
        // ⚠️ prefix so MessageBubble renders the shared localized error card
        // (same treatment as the other agents) instead of raw text.
        setMessages(prev => prev.map(m =>
          m.id === STREAMING_ID
            ? { ...m, id: nextId(), content: `⚠️ ${localizeError(errMsg, isArabic)}`, streaming: false }
            : m
        ))
        inFlightRef.current = false
        setIsLoading(false)
      },
      undefined,
      { signal: controller.signal },
    )
    // isArabic is read by localizeError in the error branch above, so the
    // callback has to be rebuilt when the language changes.
  }, [isArabic])

  const sendMessage = useCallback(async (text) => {
    const trimmed = text.trim()
    if (!trimmed) return
    await runTurn(trimmed, messages.filter(m => m.id !== STREAMING_ID))
  }, [messages, runTurn])

  // Abort the in-flight stream, keeping whatever text already arrived.
  //
  // Unlike the orchestrator, this backend has no token-level stream: it runs
  // the whole graph and emits the finished reply as a single frame. Stop is
  // therefore only reachable *before* any text exists, and dropping the
  // placeholder there left the user with a bare user message and no sign of
  // what happened. Leave a stopped notice instead — it is the last agent
  // bubble, so ChatMessages offers Retry on it.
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
  const regenerate = useCallback(() => {
    if (isLoading) return
    let pos = -1
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === 'user') { pos = i; break }
    }
    if (pos === -1) return
    runTurn(String(messages[pos].content || ''), messages.slice(0, pos))
  }, [messages, isLoading, runTurn])

  const clearMessages = useCallback(() => {
    activeThreadIdRef.current = null
    chatIdRef.current = null
    setActiveThreadId(null)
    idCounter.current = 1
    setMessages([buildWelcome()])
  }, [])

  // Persist to localStorage whenever messages change (requires an active thread).
  // Never persist the in-progress streaming placeholder.
  useEffect(() => {
    if (isLoadingThreadRef.current) {
      isLoadingThreadRef.current = false
      return
    }
    const threadId = activeThreadIdRef.current
    if (!threadId) return
    const stable = messages.filter(m => m.id !== STREAMING_ID)
    writeChatThread(threadId, stable, { agentId: 'task-manager' })
  }, [messages])

  // The welcome bubble is UI chrome rather than conversation content, so it
  // follows the active language even when the stored thread predates the
  // current selection.
  const localizedMessages = useMemo(
    () => messages.map(m => (
      m.id === WELCOME_ID ? { ...m, content: strings.tasksChatWelcome } : m
    )),
    [messages, strings],
  )

  return {
    messages: localizedMessages,
    sendMessage,
    isLoading,
    clearMessages,
    threadId: activeThreadId,
    stop,
    regenerate,
  }
}
