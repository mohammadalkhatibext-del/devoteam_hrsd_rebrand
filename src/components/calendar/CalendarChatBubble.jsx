import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useSchedulerChat } from '@/hooks/useSchedulerChat'
import { useSpeech } from '@/hooks/useSpeech'
import { useLanguage } from '@/context/LanguageContext'
import ChatMessages from '@/components/chat/ChatMessages'
import ChatInput from '@/components/chat/ChatInput'
import SpeechErrorBanner from '@/components/chat/SpeechErrorBanner'
import styles from '@/app/calendar/page.module.css'

export default function CalendarChatBubble() {
  const { isArabic } = useLanguage()
  const [open, setOpen] = useState(false)
  const [inputResetKey, setInputResetKey] = useState(0)
  const dockRef = useRef(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const newChatToken = searchParams.get('new')
  // ?thread=<id> restores a specific past conversation; absent = fresh session.
  // Last-thread restoration is handled below via a one-shot mount effect.
  // Reading localStorage here on every render would feed the hook a stale
  // thread id during transient URL frames, causing visible A↔B flashes when
  // the user switches between two scheduler chats from the sidebar.
  const threadId = newChatToken ? null : (searchParams.get('thread') || null)
  const { messages, sendMessage, isLoading, clearMessages, threadId: activeThreadId, stop, regenerate } = useSchedulerChat({ threadId })
  const {
    sttSupported, isListening, transcript, audioLevel,
    startListening, stopListening,
    speakingMessageId, speak, stopSpeaking,
    ttsError, clearTtsError,
  } = useSpeech()

  const handleMicToggle = useCallback(() => {
    if (isListening) {
      stopListening()
    } else {
      stopSpeaking()
      startListening()
    }
  }, [isListening, startListening, stopListening, stopSpeaking])

  // Open the bubble automatically when navigating to a specific history thread.
  useEffect(() => {
    if (threadId) setOpen(true)
  }, [threadId])

  // Empty-state CTAs ("Schedule something") open the assistant directly.
  useEffect(() => {
    const openChat = () => setOpen(true)
    window.addEventListener('app:open-scheduler-chat', openChat)
    return () => window.removeEventListener('app:open-scheduler-chat', openChat)
  }, [])

  useEffect(() => {
    if (!newChatToken) return
    localStorage.removeItem('draft:scheduler')
    setInputResetKey(k => k + 1)
    clearMessages()
    const next = new URLSearchParams(searchParams)
    next.delete('new')
    next.delete('thread')
    setSearchParams(next, { replace: true })
  }, [newChatToken, clearMessages, searchParams, setSearchParams])

  // ── Active-thread → URL (only when a brand-new thread is born) ─────
  // sendMessage mints a thread id on the first user prompt; mirror that
  // into the URL once. Skipped when the URL already has a thread — re-
  // pushing would oscillate with sidebar clicks that change the URL mid-
  // flight. lastPushedThreadRef makes sure the same id isn't pushed twice.
  //
  // The URL is the SOLE source of restoration. Visiting bare /calendar
  // always yields a fresh scheduler bubble — we don't read from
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
    const next = new URLSearchParams(searchParams)
    next.set('thread', activeThreadId)
    setSearchParams(next, { replace: true })
    lastPushedThreadRef.current = activeThreadId
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeThreadId, newChatToken])

  // Auto-open the bubble when there's a thread to restore so the user
  // doesn't have to click the FAB just to see their in-flight reply.
  useEffect(() => {
    if (threadId && messages.length > 1) setOpen(true)
  }, [threadId, messages.length])

  useEffect(() => {
    if (!open) return
    const handleClickOutside = (e) => {
      if (dockRef.current && !dockRef.current.contains(e.target)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [open])

  useEffect(() => {
    if (open) return
    stopListening()
    stopSpeaking()
  }, [open, stopListening, stopSpeaking])

  const title = isArabic ? 'مساعد الجدولة' : 'Scheduling Assistant'
  const subtitle = isArabic ? 'محادثة سريعة مع وكيل التقويم' : 'Quick chat with your calendar agent'
  const placeholder = isArabic
    ? 'اسأل عن جدولك أو أضف متابعة...'
    : 'Ask about your agenda or add follow-ups...'

  return (
    <div className={styles.chatDock} ref={dockRef}>
      <SpeechErrorBanner message={ttsError} onDismiss={clearTtsError} />
      {open && (
        <section className={styles.chatBubblePanel}>
          <div className={styles.chatBubbleHeader}>
            <div className={styles.chatBubbleTitleWrap}>
              <h3 className={styles.chatBubbleTitle}>{title}</h3>
              <p className={styles.chatBubbleSubtitle}>{subtitle}</p>
            </div>
            <button
              className={styles.chatBubbleClose}
              type="button"
              onClick={() => setOpen(false)}
              title={isArabic ? 'إغلاق' : 'Close'}
            >
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>

          <div className={styles.chatBubbleMessages}>
            <ChatMessages
              messages={messages}
              isLoading={isLoading}
              onSpeak={speak}
              onStopSpeaking={stopSpeaking}
              speakingMessageId={speakingMessageId}
              onRetry={regenerate}
            />
          </div>

          <div className={styles.chatBubbleInput}>
            <ChatInput
              key={inputResetKey}
              onSend={sendMessage}
              onStop={stop}
              isLoading={isLoading}
              placeholder={placeholder}
              draftKey="draft:scheduler"
              hideAttach
              isListening={isListening}
              audioLevel={audioLevel}
              transcript={transcript}
              sttSupported={sttSupported}
              onMicToggle={handleMicToggle}
            />
          </div>
        </section>
      )}

      <button
        className={`${styles.chatFab} ${open ? styles.chatFabOpen : ''}`}
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        title={isArabic ? 'محادثة التقويم' : 'Calendar chat'}
      >
        <span className={styles.fabIconSwap}>
          <i className={`fas fa-comments ${styles.fabIconChat}`} aria-hidden="true" />
          <i className={`fas fa-xmark ${styles.fabIconClose}`} aria-hidden="true" />
        </span>
      </button>
    </div>
  )
}
