import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import { readAllChatThreads } from '@/services/chatHistory'
import { listChatThreads } from '@/services/api'
import styles from './CommandPalette.module.css'

// Mirror of agentRoute() in Sidebar.jsx / Search.jsx.
function chatRoute(agentId, threadId) {
  if (agentId === 'assistant') return `/assistant?thread=${threadId}`
  if (agentId === 'scheduler') return `/calendar?thread=${threadId}`
  if (agentId === 'task-manager') return `/tasks?thread=${threadId}`
  if (agentId === 'consultation') return `/consultation-agent?thread=${threadId}`
  return `/agents?chat=${encodeURIComponent(agentId)}&thread=${threadId}`
}

// Same mapping the sidebar uses, kept local so the palette does not depend on
// the sidebar's internals.
function agentIdFromBackend(thread) {
  if (thread.agent_type === 'agent' && thread.agent_id) return String(thread.agent_id)
  if (thread.agent_type === 'rag') return 'consultation'
  if (thread.agent_type === 'scheduler') return 'scheduler'
  if (thread.agent_type === 'tasks') return 'task-manager'
  return 'assistant'
}

function shortenTitle(title) {
  return title.length > 64 ? `${title.slice(0, 63)}…` : title
}

/**
 * Recent conversations from the server.
 *
 * The palette used to read localStorage only, so in a fresh browser profile it
 * listed whichever two threads happened to have been cached there while the
 * sidebar and /search showed all 86 (BUG-N13). After clearing site data the
 * quickest route to a recent conversation silently stopped working.
 */
function mapBackendChats(remote, limit) {
  return (Array.isArray(remote) ? remote : [])
    .map((thread) => {
      const title = String(thread?.title || '').trim()
      if (!thread?.chat_id || !title) return null
      const ts = new Date(thread.last_message_at || 0).getTime()
      return {
        threadId: thread.chat_id,
        agentId: agentIdFromBackend(thread),
        title: shortenTitle(title),
        ts: Number.isFinite(ts) ? ts : 0,
      }
    })
    .filter(Boolean)
    .sort((a, b) => b.ts - a.ts)
    .slice(0, limit)
}

function readRecentChats(limit = 6) {
  try {
    const threads = readAllChatThreads()
    return Object.entries(threads)
      .map(([threadId, t]) => {
        const messages = Array.isArray(t?.messages) ? t.messages : []
        const firstUser = messages.find((m) => m?.role === 'user' && String(m?.content || '').trim())
        const title = String(t?.title || '').trim() || String(firstUser?.content || '').trim()
        if (!title) return null
        const ts = new Date(t?.updatedAt || t?.createdAt || 0).getTime()
        return {
          threadId,
          agentId: t?.agentId ?? 'assistant',
          title: shortenTitle(title),
          ts: Number.isFinite(ts) ? ts : 0,
        }
      })
      .filter(Boolean)
      .sort((a, b) => b.ts - a.ts)
      .slice(0, limit)
  } catch {
    return []
  }
}

/**
 * Ctrl/Cmd+K command palette — navigate anywhere, run quick actions, and
 * re-open recent conversations without touching the mouse.
 */
export default function CommandPalette() {
  const navigate = useNavigate()
  const { strings, isArabic, toggleLanguage } = useLanguage()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const inputRef = useRef(null)
  const listRef = useRef(null)

  const close = useCallback(() => {
    setOpen(false)
    setQuery('')
    setActiveIndex(0)
  }, [])

  // Global shortcut
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'k') {
        e.preventDefault()
        setOpen((prev) => !prev)
        setQuery('')
        setActiveIndex(0)
      } else if (e.key === 'Escape') {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    if (open) {
      // Wait one frame so the input exists before focusing.
      requestAnimationFrame(() => inputRef.current?.focus())
    }
  }, [open])

  // Recent chats come from the server. localStorage still seeds the list so the
  // palette is useful on the very first frame, then this replaces it with the
  // account's real history (BUG-N13).
  const [remoteChats, setRemoteChats] = useState(null)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    listChatThreads()
      .then((remote) => { if (!cancelled) setRemoteChats(remote) })
      .catch(() => { /* offline or unauthenticated — the local list still shows */ })
    return () => { cancelled = true }
  }, [open])

  const commands = useMemo(() => {
    if (!open) return []
    const t = (en, ar) => (isArabic ? ar : en)
    const base = [
      { id: 'nav-assistant',    icon: 'fa-wand-magic-sparkles', label: strings.navAssistant,         hint: t('Page', 'صفحة'), run: () => navigate('/assistant') },
      { id: 'nav-consultation', icon: 'fa-file-contract',       label: strings.navConsultationAgent, hint: t('Page', 'صفحة'), run: () => navigate('/consultation-agent') },
      // Calendar & Scheduling command hidden for client live version (develop_v11).
      // { id: 'nav-calendar',     icon: 'fa-calendar-days',       label: strings.navCalendar,          hint: t('Page', 'صفحة'), run: () => navigate('/calendar') },
      { id: 'nav-agents',       icon: 'fa-users-gear',          label: strings.navAgents,            hint: t('Page', 'صفحة'), run: () => navigate('/agents') },
      { id: 'nav-tasks',        icon: 'fa-list-check',          label: strings.navTasks,             hint: t('Page', 'صفحة'), run: () => navigate('/tasks') },
      { id: 'act-new-chat',     icon: 'fa-pen-to-square',       label: strings.sidebarNewChat ?? t('New chat', 'محادثة جديدة'), hint: t('Action', 'إجراء'), run: () => navigate(`/assistant?new=${Date.now()}`) },
      { id: 'act-search',       icon: 'fa-magnifying-glass',    label: strings.sidebarSearch ?? t('Search chats', 'بحث'), hint: t('Action', 'إجراء'), run: () => navigate('/search') },
      { id: 'act-docs',         icon: 'fa-folder-open',         label: strings.sidebarMyDocuments ?? t('My documents', 'مستنداتي'), hint: t('Action', 'إجراء'), run: () => window.dispatchEvent(new CustomEvent('app:open-mydocs')) },
      { id: 'act-lang',         icon: 'fa-globe',               label: t('Switch to العربية', 'التبديل إلى English'), hint: t('Action', 'إجراء'), run: () => toggleLanguage() },
    ]
    const RECENT_LIMIT = 6
    const chats = (remoteChats ? mapBackendChats(remoteChats, RECENT_LIMIT) : readRecentChats(RECENT_LIMIT)).map((c) => ({
      id: `chat-${c.threadId}`,
      icon: 'fa-comment-dots',
      label: c.title,
      hint: t('Recent chat', 'محادثة حديثة'),
      run: () => navigate(chatRoute(c.agentId, c.threadId)),
    }))
    return [...base, ...chats]
  }, [open, isArabic, strings, navigate, toggleLanguage, remoteChats])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return commands
    return commands.filter((c) => String(c.label).toLowerCase().includes(q))
  }, [commands, query])

  // Keep the active row in bounds and in view as the list filters down.
  useEffect(() => {
    setActiveIndex((i) => Math.min(i, Math.max(0, filtered.length - 1)))
  }, [filtered.length])

  useEffect(() => {
    const el = listRef.current?.querySelector('[data-active="true"]')
    el?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex])

  if (!open) return null

  const runItem = (item) => {
    close()
    item.run()
  }

  const onInputKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActiveIndex((i) => Math.min(i + 1, filtered.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiveIndex((i) => Math.max(i - 1, 0))
    } else if (e.key === 'Enter' && filtered[activeIndex]) {
      e.preventDefault()
      runItem(filtered[activeIndex])
    }
  }

  return (
    <div className={styles.overlay} onClick={close} dir={isArabic ? 'rtl' : 'ltr'}>
      <div
        className={styles.palette}
        role="dialog"
        aria-modal="true"
        aria-label={isArabic ? 'لوحة الأوامر' : 'Command palette'}
        onClick={(e) => e.stopPropagation()}
      >
        <div className={styles.inputRow}>
          <i className="fas fa-magnifying-glass" aria-hidden="true" />
          <input
            ref={inputRef}
            className={styles.input}
            type="text"
            value={query}
            placeholder={isArabic ? 'اكتب أمراً أو ابحث…' : 'Type a command or search…'}
            onChange={(e) => { setQuery(e.target.value); setActiveIndex(0) }}
            onKeyDown={onInputKeyDown}
            spellCheck={false}
            autoComplete="off"
          />
          <kbd className={styles.kbd}>Esc</kbd>
        </div>

        <div className={styles.list} ref={listRef} role="listbox">
          {filtered.length === 0 && (
            <div className={styles.empty}>
              {isArabic ? 'لا توجد نتائج' : 'No results'}
            </div>
          )}
          {filtered.map((item, index) => (
            <button
              key={item.id}
              type="button"
              role="option"
              aria-selected={index === activeIndex}
              data-active={index === activeIndex || undefined}
              className={`${styles.item} ${index === activeIndex ? styles.itemActive : ''}`}
              onMouseEnter={() => setActiveIndex(index)}
              onClick={() => runItem(item)}
            >
              <i className={`fas ${item.icon}`} aria-hidden="true" />
              <span className={styles.itemLabel} dir="auto">{item.label}</span>
              <span className={styles.itemHint}>{item.hint}</span>
            </button>
          ))}
        </div>

        <div className={styles.footer}>
          <span><kbd>↑</kbd><kbd>↓</kbd> {isArabic ? 'تنقل' : 'navigate'}</span>
          <span><kbd>↵</kbd> {isArabic ? 'فتح' : 'open'}</span>
          <span><kbd>Ctrl</kbd>+<kbd>K</kbd> {isArabic ? 'فتح/إغلاق' : 'toggle'}</span>
        </div>
      </div>
    </div>
  )
}
