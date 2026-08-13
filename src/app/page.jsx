'use client'
import { useChat } from '@/hooks/useChat'
import ChatMessages from '@/components/chat/ChatMessages'
import ChatInput from '@/components/chat/ChatInput'
import styles from './page.module.css'

const SUGGESTION_CHIPS = [
  'Summarize today\'s agenda',
  'What are my key priorities this week?',
  'Brief me on the latest labor market updates',
  'Draft talking points for the upcoming press briefing',
]

export default function HomePage() {
  const { messages, sendMessage, isLoading } = useChat('assistant')

  const isWelcomeOnly = messages.length === 1 && messages[0].id === 'welcome'
  const conversationTitle = deriveConversationTitle(messages, 'AI Assistant')

  return (
    <div className={styles.page}>

      {/* ── Top bar ── */}
      <div className={styles.topBar}>
        <h2 className={styles.conversationTitle} dir="auto">{conversationTitle}</h2>
      </div>

      {/* ── Chat area ── */}
      <div className={styles.chatArea}>

        {/* Welcome screen */}
        {isWelcomeOnly && (
          <div className={styles.welcome}>
            <h1 className={`${styles.welcomeTitle} anim-stagger-1`}>
              Good{getTimeGreeting()}, welcome back
            </h1>
            <p className={`${styles.welcomeSub} anim-stagger-2`}>
              Your AI Executive Office is ready. How may I assist you today?
            </p>
            <div className={`${styles.chips} anim-stagger-3`}>
              {SUGGESTION_CHIPS.map(chip => (
                <button
                  key={chip}
                  className={styles.chip}
                  onClick={() => sendMessage(chip)}
                >
                  {chip}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Messages */}
        {!isWelcomeOnly && (
          <ChatMessages messages={messages} isLoading={isLoading} />
        )}
      </div>

      {/* ── Input ── */}
      <ChatInput
        onSend={sendMessage}
        isLoading={isLoading}
        placeholder="Ask your AI Executive Assistant anything…"
      />
    </div>
  )
}

function getTimeGreeting() {
  const h = new Date().getHours()
  if (h < 12) return ' morning'
  if (h < 17) return ' afternoon'
  return ' evening'
}

function deriveConversationTitle(messages, fallback) {
  const firstUserMessage = messages.find(
    (message) => message?.role === 'user' && typeof message?.content === 'string' && message.content.trim(),
  )

  if (!firstUserMessage) return fallback

  const normalized = firstUserMessage.content.replace(/\s+/g, ' ').trim()
  return normalized.length > 72 ? `${normalized.slice(0, 71)}...` : normalized
}
