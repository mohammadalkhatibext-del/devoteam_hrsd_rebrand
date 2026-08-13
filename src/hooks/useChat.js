import { useState, useCallback, useEffect, useRef } from 'react'
import { sendChatMessage } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'
import { readChatThread, writeChatThread } from '@/services/chatHistory'

function buildWelcome(agentId = 'assistant', content = '') {
  return {
    id: 'welcome',
    role: 'agent',
    agentId,
    content,
    timestamp: new Date(),
  }
}

export function useChat(agentId = 'assistant') {
  const { strings } = useLanguage()
  const welcomeContent = strings.chatWelcome

  const [messages, setMessages]   = useState(() => {
    const existingThread = readChatThread(agentId)
    if (existingThread.length > 0) return existingThread
    return [buildWelcome(agentId, welcomeContent)]
  })
  const [isLoading, setIsLoading] = useState(false)
  const idCounter = useRef(1)

  useEffect(() => {
    const existingThread = readChatThread(agentId)
    if (existingThread.length > 0) {
      setMessages(existingThread)
      return
    }
    setMessages([buildWelcome(agentId, welcomeContent)])
  }, [agentId, welcomeContent])

  useEffect(() => {
    setMessages((prev) => {
      if (prev.length === 1 && prev[0].id === 'welcome') {
        return [buildWelcome(agentId, welcomeContent)]
      }
      return prev
    })
  }, [agentId, welcomeContent])

  useEffect(() => {
    writeChatThread(agentId, messages, { clearIfWelcomeOnly: true })
  }, [agentId, messages])

  useEffect(() => {
    const maxId = messages.reduce((max, message) => {
      const numericId =
        typeof message.id === 'number'
          ? message.id
          : Number.parseInt(message.id, 10)

      return Number.isFinite(numericId) ? Math.max(max, numericId) : max
    }, 1)

    idCounter.current = maxId
  }, [messages])

  const nextId = () => { idCounter.current += 1; return idCounter.current }

  const sendMessage = useCallback(async (text) => {
    const trimmed = text.trim()
    if (!trimmed) return

    const userMsg = {
      id: nextId(),
      role: 'user',
      content: trimmed,
      timestamp: new Date(),
    }

    const baseMessages = messages

    setMessages(prev => [...prev, userMsg])
    setIsLoading(true)

    try {
      const history = [...baseMessages, userMsg]
        .filter(m => m.role === 'user' || m.role === 'assistant' || m.role === 'agent')
        .map(m => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.content }))

      const response = await sendChatMessage(agentId, history)

      const agentMsg = {
        id: nextId(),
        role: 'agent',
        agentId: response.agent_id ?? agentId,
        content: response.message,
        reasoning: response.reasoning,
        sources: response.sources ?? [],
        timestamp: new Date(),
      }

      setMessages(prev => [...prev, agentMsg])
    } catch (err) {
      const errorMsg = {
        id: nextId(),
        role: 'agent',
        agentId,
        content: `⚠️ **Error:** ${err.message}. Please ensure the backend server is running on port 8000.`,
        timestamp: new Date(),
      }
      setMessages(prev => [...prev, errorMsg])
    } finally {
      setIsLoading(false)
    }
  }, [agentId, messages])

  const clearMessages = useCallback(() => {
    setMessages([buildWelcome(agentId, welcomeContent)])
  }, [agentId, welcomeContent])

  return { messages, sendMessage, isLoading, clearMessages }
}
