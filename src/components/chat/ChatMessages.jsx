import { useCallback, useEffect, useRef, useState } from 'react'
import MessageBubble from './MessageBubble'
import styles from './ChatMessages.module.css'

export default function ChatMessages({
  messages,
  isLoading,
  onSpeak,
  onStopSpeaking,
  speakingMessageId,
  onCitationClick,
  onRetry,
}) {
  const bottomRef = useRef(null)
  const containerRef = useRef(null)
  const isAutoScrollingRef = useRef(true)
  const prevIdsRef = useRef(messages.map((msg) => msg.id))
  const prevMsgLengthRef = useRef(messages.length)
  const prevIsLoadingRef = useRef(isLoading)
  const mountedRef = useRef(false)
  const [streamingMessageId, setStreamingMessageId] = useState(null)

  useEffect(() => {
    const currentIds = messages.map((msg) => msg.id)

    if (!mountedRef.current) {
      mountedRef.current = true
      prevIdsRef.current = currentIds
      prevIsLoadingRef.current = isLoading
      return
    }

    const previousIds = prevIdsRef.current
    const wasLoading = prevIsLoadingRef.current
    const isSimpleAppend =
      currentIds.length === previousIds.length + 1 &&
      previousIds.every((id, index) => id === currentIds[index])

    // Content-only update: same IDs, same length — tokens streaming into an
    // existing bubble. Preserve the current streamingMessageId so the caret
    // stays visible throughout the stream.
    const isContentUpdate =
      currentIds.length === previousIds.length &&
      currentIds.every((id, index) => id === previousIds[index])

    if (isSimpleAppend) {
      const last = messages[messages.length - 1]
      // Only animate live assistant replies generated during an active request.
      // Restored history loads should render instantly without replaying text.
      // React may batch "append assistant" + "set loading false" together,
      // so also accept the previous render's loading state.
      if ((isLoading || wasLoading) && last?.role === 'agent' && last?.id !== 'welcome') {
        setStreamingMessageId(last.id)
      } else {
        setStreamingMessageId(null)
      }
    } else if (isContentUpdate) {
      // Tokens arriving — keep the streaming indicator as-is.
      // If loading just ended (done event + final content in same batch),
      // clear it so the caret disappears.
      if (!isLoading && !wasLoading) {
        setStreamingMessageId(null)
      }
    } else {
      setStreamingMessageId(null)
    }

    prevIdsRef.current = currentIds
    prevIsLoadingRef.current = isLoading
  }, [messages, isLoading])

  const scrollScheduledRef = useRef(false)
  useEffect(() => {
    const isNewMessage = messages.length > prevMsgLengthRef.current
    prevMsgLengthRef.current = messages.length

    if (isNewMessage) {
      isAutoScrollingRef.current = true
    }

    if (!isAutoScrollingRef.current) return

    // During streaming (isLoading), use instant scroll throttled to one
    // animation frame so the browser isn't told to start a fresh smooth
    // animation on every appended token — that's the main source of stutter.
    if (isLoading) {
      if (scrollScheduledRef.current) return
      scrollScheduledRef.current = true
      window.requestAnimationFrame(() => {
        scrollScheduledRef.current = false
        bottomRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' })
      })
      return
    }

    // The global reduced-motion media query only covers CSS animations —
    // JS smooth-scroll is unaffected, so gate it here too.
    const prefersReducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    bottomRef.current?.scrollIntoView({ behavior: prefersReducedMotion ? 'auto' : 'smooth', block: 'end' })
  }, [messages, isLoading])

  const handleScroll = (e) => {
    const { scrollTop, scrollHeight, clientHeight } = e.currentTarget
    const distanceToBottom = scrollHeight - scrollTop - clientHeight
    
    // If user has scrolled up more than 150px from bottom, stop auto-scrolling.
    // This allows them to read past messages while streaming continues.
    if (distanceToBottom > 150) {
      isAutoScrollingRef.current = false
    } else {
      isAutoScrollingRef.current = true
    }
  }

  // Attach consecutive file-card messages to the next user message so they
  // render as chips below the prompt. File cards with no following user
  // message (uploaded but not yet sent) are dropped from the render list.
  const displayMessages = []
  let pendingFiles = []
  for (const msg of messages) {
    if (msg.role === 'file') {
      pendingFiles.push(msg)
    } else if (msg.role === 'user') {
      displayMessages.push(pendingFiles.length ? { ...msg, attachedFiles: pendingFiles } : msg)
      pendingFiles = []
    } else {
      displayMessages.push(msg)
    }
  }

  // Stable identity so MessageBubble's memo can skip re-renders for bubbles
  // whose only "changed" prop would otherwise be this inline closure.
  const handleStreamComplete = useCallback((messageId) => {
    setStreamingMessageId((current) => (current === messageId ? null : current))
  }, [])

  // The pulsing typing-dots indicator only shows while we're still waiting
  // for the very first streamed token. Once any text lands in the last
  // assistant bubble, the bubble itself takes over the "something is
  // happening" affordance and the dots vanish so we don't show two
  // overlapping loading states.
  const lastDisplay = displayMessages[displayMessages.length - 1]
  const isAwaitingFirstToken = isLoading && (
    !lastDisplay ||
    lastDisplay.role !== 'agent' ||
    !String(lastDisplay.content || '').trim()
  )

  // Retry is offered only on the most recent assistant reply (including a
  // failed one), and only when nothing is currently generating. The welcome
  // bubble is excluded — there is no preceding user turn to re-run.
  let lastAgentId = null
  for (let i = displayMessages.length - 1; i >= 0; i -= 1) {
    if (displayMessages[i].role === 'agent') { lastAgentId = displayMessages[i].id; break }
  }
  const canRetryId = !isLoading && lastAgentId !== 'welcome' ? lastAgentId : null

  return (
    <div
      className={styles.messages}
      ref={containerRef}
      onScroll={handleScroll}
      role="log"
      aria-live="polite"
      aria-relevant="additions text"
    >
      {displayMessages.map(msg => (
        <MessageBubble
          key={msg.id}
          message={msg}
          shouldStream={msg.id === streamingMessageId}
          onStreamComplete={handleStreamComplete}
          onSpeak={onSpeak}
          onStopSpeaking={onStopSpeaking}
          isSpeakingThis={speakingMessageId === msg.id}
          onCitationClick={onCitationClick}
          onRetry={onRetry}
          canRetry={Boolean(onRetry) && msg.id === canRetryId}
        />
      ))}

      {isAwaitingFirstToken && (
        <div className={styles.typingWrap} aria-live="polite" aria-label="Assistant is typing">
          <div className={styles.typingDots}>
            <span /><span /><span />
          </div>
        </div>
      )}

      <div ref={bottomRef} />
    </div>
  )
}
