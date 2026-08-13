import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useTaskManagerChat } from '@/hooks/useTaskManagerChat'
import { useSpeech } from '@/hooks/useSpeech'
import { useLanguage } from '@/context/LanguageContext'
import ChatMessages from '@/components/chat/ChatMessages'
import ChatInput from '@/components/chat/ChatInput'
import SpeechErrorBanner from '@/components/chat/SpeechErrorBanner'
import styles from '@/app/calendar/page.module.css'

export default function TasksChatBubble() {
  const { isArabic } = useLanguage()
  const [open, setOpen] = useState(false)
  const [inputResetKey, setInputResetKey] = useState(0)
  const dockRef = useRef(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const newChatToken = searchParams.get('new')
  // ?thread=<id> restores a specific past conversation; absent = fresh session.
  // Last-thread restoration is handled below via a one-shot mount effect.
  // Reading localStorage on every render would feed the hook a stale thread
  // id during transient URL frames, causing visible A↔B flashes when the
  // user switches between two task-manager chats from the sidebar.
  const threadId = newChatToken ? null : (searchParams.get('thread') || null)
  const { messages, sendMessage, isLoading, clearMessages, threadId: activeThreadId, stop, regenerate } = useTaskManagerChat({ threadId })
  const {
    sttSupported, isListening, transcript, audioLevel,
    startListening, stopListening,
    speakingMessageId, speak, stopSpeaking,
    ttsError, clearTtsError, arabicVoiceAvailable,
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

  // Empty-state CTAs ("Plan a task") open the assistant directly.
  useEffect(() => {
    const openChat = () => setOpen(true)
    window.addEventListener('app:open-tasks-chat', openChat)
    return () => window.removeEventListener('app:open-tasks-chat', openChat)
  }, [])

  useEffect(() => {
    if (!newChatToken) return
    localStorage.removeItem('draft:task-manager')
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
  // The URL is the SOLE source of restoration. Visiting bare /tasks
  // always yields a fresh task-manager bubble — we don't read from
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

  // Auto-open the bubble when restoring a thread with content so the user
  // doesn't have to click the FAB to see their in-flight reply.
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

  const startNewChat = useCallback(() => {
    try { localStorage.removeItem('draft:task-manager') } catch {}
    setInputResetKey((k) => k + 1)
    clearMessages()
    const next = new URLSearchParams(searchParams)
    next.set('new', Date.now())
    next.delete('thread')
    setSearchParams(next, { replace: true })
  }, [clearMessages, searchParams, setSearchParams])

  const title = isArabic ? 'مهامي' : 'My Tasks'
  const subtitle = isArabic ? 'تحدث مع وكيل إدارة المهام' : 'Chat with your task manager agent'
  const placeholder = isArabic
    ? 'اسأل عن مهامك أو أضف مهمة جديدة...'
    : 'Ask about your tasks or create new ones...'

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
              onClick={startNewChat}
              title={isArabic ? 'محادثة جديدة' : 'New chat'}
            >
              <i className="fas fa-pen-to-square" aria-hidden="true" />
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
              draftKey="draft:task-manager"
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
        title={isArabic ? 'محادثة المهام' : 'Tasks chat'}
      >
        <span className={styles.fabIconSwap}>
          <i className={`fas fa-comments ${styles.fabIconChat}`} aria-hidden="true" />
          <i className={`fas fa-xmark ${styles.fabIconClose}`} aria-hidden="true" />
        </span>
      </button>
    </div>
  )
}
