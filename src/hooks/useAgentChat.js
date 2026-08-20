import { useState, useCallback, useEffect, useRef } from 'react'
import { streamAgentChat, pollChatThread, notifyAgentUpload } from '@/services/api'
import {
  generateThreadId,
  readChatThread,
  writeChatThread,
  updateChatThreadMeta,
} from '@/services/chatHistory'
import { triggerTitleGeneration } from '@/services/chatTitleGenerator'
import { encodeDocumentId } from '@/utils/documentIds'
import { useLanguage } from '@/context/LanguageContext'
import { localizeError } from '@/utils/errorMessages'
import { parseBackendDate } from '@/utils/backendDates'

/**
 * SSE-backed chat hook for a single My Agents session.
 *
 * @param {string} agentId       The agent's UUID.
 * @param {object} options
 *   initialChatId {string|null}  When provided, restores that specific past
 *                                conversation from localStorage (or the backend
 *                                as a fallback) and continues it.
 *   agentName     {string}       Used as the localStorage thread title so the
 *                                sidebar shows the agent's name.
 */
export function useAgentChat(agentId, { initialChatId = null, agentName = '' } = {}) {
  const { isArabic } = useLanguage()
  const inFlightRef    = useRef(false)
  const hasGreetedRef  = useRef(!!initialChatId)
  // Stop-button plumbing: the live stream's AbortController, its timeout
  // watchdog, and the id of the assistant bubble currently being written, so
  // stop() can cancel the fetch, clear the watchdog, and finalize the bubble.
  const abortRef       = useRef(null)
  const watchdogRef    = useRef(null)
  const streamingAsstIdRef = useRef(null)

  // Refs so async onDone callbacks always see the current values, never stale.
  const agentIdRef   = useRef(agentId)
  const agentNameRef = useRef(agentName)
  const chatIdRef    = useRef(initialChatId)

  // Chat IDs minted *inside* this hook (via sendMessage / greet). The URL-sync
  // effect in AgentChatModal echoes our setChatId back as a new initialChatId
  // prop mid-stream — without this guard the polling effect below would fire,
  // call showAwaitingState, and wipe the in-progress streaming bubble.
  const selfMintedChatIdsRef = useRef(new Set())

  useEffect(() => { agentIdRef.current   = agentId   }, [agentId])
  useEffect(() => { agentNameRef.current = agentName }, [agentName])

  const [messages, setMessages] = useState(() => {
    if (!initialChatId) return []
    return readChatThread(initialChatId)
  })
  const [isLoading, setIsLoading] = useState(false)
  const [chatId, setChatId]       = useState(initialChatId)

  // The id of a conversation THIS hook created, and the only thing the parent
  // may mirror into ?thread=.
  //
  // The parent used to push `chatId` into the URL whenever it disagreed with
  // ?thread=. That made the URL and this state two writers of the same value,
  // each one render behind the other, so switching threads from the sidebar
  // deadlocked into a flip-flop: the URL said T2, the effect wrote back the
  // still-stale T1, the hook loaded T1 and set chatId to T2, the effect wrote
  // T2 … forever, and the user saw the two conversations strobe.
  //
  // Only a freshly minted id needs to reach the URL. When the URL is the one
  // driving, this stays null and the hook simply follows.
  const [mintedChatId, setMintedChatId] = useState(null)

  // Persist to localStorage. Writes only stable messages (no streaming placeholders).
  const persist = useCallback((id, msgs) => {
    const hasUserMessage = Array.isArray(msgs) && msgs.some(m => m.role === 'user')
    writeChatThread(id, msgs, {
      agentId: agentIdRef.current,
      title: hasUserMessage ? undefined : (agentNameRef.current || undefined),
    })
  }, [])

  // When initialChatId changes (same modal, different history item clicked):
  // 1. If localStorage has a COMPLETE conversation (last msg is from the agent),
  //    use it immediately — no network round-trip needed.
  // 2. Otherwise (empty OR last msg is the user's — stream was cut off) fall back
  //    to the backend, which may already have the completed assistant response
  //    thanks to the background generation task.
  useEffect(() => {
    if (!initialChatId) return

    // Skip when this id was minted by sendMessage/greet — the parent's URL
    // sync echoes it back as a new prop, but the live stream owns the
    // messages array; re-running this effect would clobber the bubble.
    if (selfMintedChatIdsRef.current.has(initialChatId)) {
      hasGreetedRef.current = true
      chatIdRef.current     = initialChatId
      return
    }

    // Not ours — the URL (a sidebar click, a deep link) is driving. Drop any
    // pending sync so the parent does not overwrite the thread we are loading.
    setMintedChatId(null)

    const saved = readChatThread(initialChatId)
    const last = saved[saved.length - 1]
    const complete = saved.length > 0 && (last?.role === 'agent' || last?.role === 'assistant')

    if (complete) {
      hasGreetedRef.current = true
      chatIdRef.current     = initialChatId
      setChatId(initialChatId)
      setMessages(saved)
      return
    }

    // Incomplete or empty — backend may still be generating the assistant reply
    // in a detached task. Poll until the assistant row lands or timeout, and
    // show a streaming placeholder bubble so the user sees their message
    // followed by a typing indicator instead of a blank assistant slot.
    hasGreetedRef.current = true
    chatIdRef.current     = initialChatId
    setChatId(initialChatId)

    const STREAMING_PLACEHOLDER_ID = '__agent_streaming__'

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

        out.push({
          id: idx + 1,
          role: m.role === 'assistant' ? 'agent' : m.role,
          content: m.content,
          timestamp: parseBackendDate(m.created_at),
        })
      }
      return out
    }

    const showAwaitingState = (baseMessages) => {
      setMessages([
        ...baseMessages,
        {
          id: STREAMING_PLACEHOLDER_ID,
          role: 'agent',
          content: '',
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

    const stop = pollChatThread(initialChatId, {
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
        setMessages(hydrated)
        setIsLoading(false)
        writeChatThread(initialChatId, hydrated, { agentId: agentIdRef.current })
      },
      onTimeout: () => {
        setMessages(prev => prev.map(m => (
          m.id === STREAMING_PLACEHOLDER_ID
            ? {
                ...m,
                id: Date.now(),
                content: '⚠️ Response timed out. Please send the message again.',
                streaming: false,
              }
            : m
        )))
        setIsLoading(false)
      },
      onError: () => {
        if (saved.length > 0) setMessages(saved)
        setIsLoading(false)
      },
    })

    return () => stop()
  }, [initialChatId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Streams one agent turn built on top of `baseMessages`. Shared by
  // sendMessage (base = current thread) and regenerate (base minus last reply).
  const runTurn = useCallback(async (trimmed, baseMessages, attachments = []) => {
    if (inFlightRef.current) return

    const isFirstUserMessage = !baseMessages.some(m => m.role === 'user')
    const firstText = trimmed

    // Generate a client-side chat ID for new conversations so we can persist
    // the user message to localStorage immediately — before the backend stream
    // returns. The same UUID is passed to the backend so both sides use the
    // same key and no ID mismatch can occur.
    if (!chatIdRef.current) {
      const localId = generateThreadId()
      selfMintedChatIdsRef.current.add(localId)
      chatIdRef.current = localId
      setChatId(localId)
      setMintedChatId(localId)
    }

    inFlightRef.current = true
    setIsLoading(true)

    const userMsgId  = Date.now()
    const asstMsgId  = userMsgId + 1
    const sendTs     = new Date()
    const messagesBefore = baseMessages
    let partialContent = ''
    streamingAsstIdRef.current = asstMsgId

    // File-card chips rendered below the user prompt. These are UI-only:
    // agent uploads are stored in the agent's library independently and
    // the backend doesn't need them on the message turn. The chip's
    // documentId is a local:* token so the same-session preview works.
    const fileMsgs = (attachments || [])
      .filter((a) => a && (a.fileName || a.filename))
      .map((a, i) => ({
        id: userMsgId - (attachments.length - i),
        role: 'file',
        fileName: a.fileName || a.filename,
        documentId: a.documentId ?? null,
        timestamp: sendTs,
      }))

    setMessages([
      ...messagesBefore,
      ...fileMsgs,
      { id: userMsgId, role: 'user',  content: trimmed, timestamp: sendTs },
      { id: asstMsgId, role: 'agent', content: '', streaming: true, timestamp: sendTs },
    ])

    // Persist the user message immediately so the thread appears in the sidebar
    // even if the user navigates away before the assistant response arrives.
    persist(chatIdRef.current, [
      ...messagesBefore,
      ...fileMsgs,
      { id: userMsgId, role: 'user', content: trimmed, timestamp: sendTs },
    ])

    const uploadEvents = (attachments || [])
      .filter((a) => a && (a.filename || a.fileName) && a.documentIdRaw)
      .map((a) => notifyAgentUpload(
        agentId,
        chatIdRef.current,
        a.filename || a.fileName,
        a.documentIdRaw,
      ))

    if (uploadEvents.length > 0) {
      try {
        await Promise.all(uploadEvents)
      } catch (err) {
        console.warn('Agent upload-event failed:', err)
      }
    }

    // Timeout watchdog: if 30s pass with no streamed tokens AND no done event,
    // surface a retry message to the user instead of leaving the chat card
    // frozen with a typing indicator. Resets every time tokens arrive.
    let lastActivityAt = Date.now()
    const TIMEOUT_MS = 30_000
    let timeoutTriggered = false
    const timeoutMessage = (isArabicText) => (isArabicText
      ? 'استغرقت الاستجابة وقتاً طويلاً. الرجاء إعادة المحاولة.'
      : 'Response took too long. Retry?')
    const watchdog = window.setInterval(() => {
      if (timeoutTriggered) return
      if (Date.now() - lastActivityAt < TIMEOUT_MS) return
      timeoutTriggered = true
      window.clearInterval(watchdog)
      watchdogRef.current = null
      abortRef.current = null
      streamingAsstIdRef.current = null
      // Detect Arabic from the user's message so the toast matches.
      const arabicChars = /[؀-ۿ]/.test(trimmed)
      setMessages(prev =>
        prev.map(m =>
          m.id === asstMsgId
            ? { ...m, content: `⚠️ ${timeoutMessage(arabicChars)}`, streaming: false }
            : m
        )
      )
      setIsLoading(false)
      inFlightRef.current = false
    }, 1_000)
    watchdogRef.current = watchdog

    const controller = new AbortController()
    abortRef.current = controller

    await streamAgentChat(
      agentId,
      chatIdRef.current,
      trimmed,
      (token) => {
        if (timeoutTriggered) return
        lastActivityAt = Date.now()
        partialContent += token
        setMessages(prev =>
          prev.map(m => (m.id === asstMsgId ? { ...m, content: m.content + token } : m))
        )
      },
      ({ chat_id, message_id }) => {
        window.clearInterval(watchdog)
        watchdogRef.current = null
        abortRef.current = null
        streamingAsstIdRef.current = null
        if (timeoutTriggered) return
        selfMintedChatIdsRef.current.add(chat_id)
        chatIdRef.current = chat_id
        setChatId(chat_id)
        setMintedChatId(chat_id)

        const finalMessages = [
          ...messagesBefore,
          ...fileMsgs,
          { id: userMsgId, role: 'user',  content: trimmed, timestamp: sendTs },
          { id: asstMsgId, role: 'agent', content: partialContent, streaming: false, messageId: message_id, timestamp: new Date() },
        ]
        setMessages(finalMessages)
        persist(chat_id, finalMessages)

        if (isFirstUserMessage) {
          triggerTitleGeneration(chat_id, firstText, (title) => {
            updateChatThreadMeta(chat_id, { title })
          })
        }

        setIsLoading(false)
        inFlightRef.current = false
      },
      (errMsg) => {
        window.clearInterval(watchdog)
        watchdogRef.current = null
        abortRef.current = null
        streamingAsstIdRef.current = null
        if (timeoutTriggered) return
        setMessages(prev =>
          prev.map(m =>
            m.id === asstMsgId
              ? { ...m, content: `⚠️ ${localizeError(errMsg, isArabic)}`, streaming: false }
              : m
          )
        )
        setIsLoading(false)
        inFlightRef.current = false
      },
      { signal: controller.signal },
    )
  }, [agentId, persist])

  const sendMessage = useCallback(async (text, attachments = []) => {
    const trimmed = text.trim()
    if (!trimmed) return
    await runTurn(trimmed, messages.filter(m => !m.streaming), attachments)
  }, [messages, runTurn])

  // Abort the in-flight stream, keeping whatever text already arrived. An empty
  // placeholder (no tokens yet) is dropped, and the surviving thread is
  // re-persisted so the partial reply isn't lost on reopen.
  const stop = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    if (watchdogRef.current) { window.clearInterval(watchdogRef.current); watchdogRef.current = null }
    inFlightRef.current = false
    setIsLoading(false)
    const asstId = streamingAsstIdRef.current
    streamingAsstIdRef.current = null
    setMessages(prev => {
      let next = prev
      if (asstId != null) {
        const asst = prev.find(m => m.id === asstId)
        if (asst && String(asst.content || '').trim()) {
          next = prev.map(m => m.id === asstId ? { ...m, streaming: false } : m)
        } else {
          next = prev.filter(m => m.id !== asstId)
        }
      }
      if (chatIdRef.current) persist(chatIdRef.current, next.filter(m => !m.streaming))
      return next
    })
  }, [persist])

  // Re-run the LLM on the most recent user turn, replacing the current reply.
  const regenerate = useCallback(() => {
    if (inFlightRef.current) return
    let pos = -1
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === 'user') { pos = i; break }
    }
    if (pos === -1) return
    runTurn(String(messages[pos].content || ''), messages.slice(0, pos), [])
  }, [messages, runTurn])

  // Sends a silent greeting to trigger the agent's opening message.
  // Only adds the assistant bubble — no user bubble is shown.
  // NOTE: greeting always starts a fresh backend chat (chat_id: null) so that
  // the backend assigns a new UUID. chatIdRef is set in onDone.
  const greet = useCallback(async () => {
    if (hasGreetedRef.current || inFlightRef.current) return
    hasGreetedRef.current = true
    inFlightRef.current   = true
    setIsLoading(true)

    const asstMsgId    = Date.now()
    const greetTs      = new Date()
    let partialContent = ''
    streamingAsstIdRef.current = asstMsgId

    setMessages([{ id: asstMsgId, role: 'agent', content: '', streaming: true, timestamp: greetTs }])

    const controller = new AbortController()
    abortRef.current = controller

    await streamAgentChat(
      agentId,
      null,   // always null — let backend mint the UUID for the greeting chat
      'Hello',
      (token) => {
        partialContent += token
        setMessages(prev =>
          prev.map(m => (m.id === asstMsgId ? { ...m, content: m.content + token } : m))
        )
      },
      ({ chat_id, message_id }) => {
        abortRef.current = null
        streamingAsstIdRef.current = null
        selfMintedChatIdsRef.current.add(chat_id)
        chatIdRef.current = chat_id
        setChatId(chat_id)
        setMintedChatId(chat_id)

        const finalMessages = [
          { id: asstMsgId, role: 'agent', content: partialContent, streaming: false, messageId: message_id, timestamp: new Date() },
        ]
        setMessages(finalMessages)
        persist(chat_id, finalMessages)

        setIsLoading(false)
        inFlightRef.current = false
      },
      (errMsg) => {
        abortRef.current = null
        streamingAsstIdRef.current = null
        setMessages([])
        setIsLoading(false)
        inFlightRef.current  = false
        hasGreetedRef.current = false
        console.warn('Agent greeting failed:', errMsg)
      },
      { signal: controller.signal },
    )
  }, [agentId, persist])

  const clearMessages = useCallback(() => {
    setMessages([])
    setChatId(null)
    chatIdRef.current = null
    hasGreetedRef.current = false
  }, [])

  return { messages, sendMessage, greet, isLoading, chatId, mintedChatId, clearMessages, stop, regenerate }
}
