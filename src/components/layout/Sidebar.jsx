import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, NavLink, useNavigate, useLocation } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import { useAuth } from '@/context/AuthContext'
import { useAgents } from '@/hooks/useAgents'
import MyDocumentsModal from '@/components/documents/MyDocumentsModal'
import Tooltip from '@/components/common/Tooltip'
import {
  addDeletedTombstone,
  clearDeletedTombstone,
  deleteChatThread,
  readAllChatThreads,
  readDeletedTombstones,
  subscribeChatHistory,
  updateChatThreadMeta,
  seedBackendThreadMeta,
} from '@/services/chatHistory'
import { listChatThreads, deleteChatThreadRemote, renameChatThreadRemote } from '@/services/api'
import styles from './Sidebar.module.css'
import sharedStyles from '@/app/agents/page.module.css'

// Map the backend's agent_type column to the frontend agentId vocabulary that
// agentRoute() already understands.
function agentIdFromBackend(thread) {
  if (thread.agent_type === 'agent' && thread.agent_id) return String(thread.agent_id)
  if (thread.agent_type === 'rag') return 'consultation'
  if (thread.agent_type === 'scheduler') return 'scheduler'
  if (thread.agent_type === 'tasks') return 'task-manager'
  // 'general' — the orchestrator tags every AI Assistant turn as 'general'
  // regardless of the per-turn intent, so these always link back to Home.
  return 'assistant'
}

// Shape a backend thread summary so it fits into the same state object as the
// localStorage threads. Messages are not fetched here — the sidebar only needs
// enough to render a row; full hydration happens when the user opens the page.
function backendSummaryToThreadRecord(thread) {
  // CRITICAL: do NOT fall back to `new Date().toISOString()` here. The sidebar
  // refetches listChatThreads on every pathname change, so a fresh `now`
  // fallback would re-stamp the record on every navigation and jump the
  // thread to the top of the sidebar (the visible "reorder on click" bug).
  // When last_message_at is missing we derive a stable sentinel from the
  // chat_id so this record always hashes to the same ordering position.
  const stableFallback = `1970-01-01T00:00:00.000Z`
  const ts = thread.last_message_at || stableFallback
  return {
    agentId: agentIdFromBackend(thread),
    title: thread.title || '',
    pinned: false,
    createdAt: ts,
    updatedAt: ts,
    messages: [{
      id: `backend_${thread.chat_id}`,
      role: 'user',
      content: thread.title || '(conversation)',
      timestamp: ts,
    }],
  }
}

function shorten(text, max = 64) {
  const value = String(text || '').replace(/\s+/g, ' ').trim()
  if (!value) return ''
  return value.length > max ? `${value.slice(0, max - 1)}...` : value
}

// Sidebar modes — a Claude-style segmented switcher at the top of the panel.
// Each mode owns a home route, its own quick actions, and its own slice of
// the chat history. Calendar rides with Tasks; custom Agents have their own
// mode (which carries the agents list + every custom-agent conversation).
const MODES = [
  { id: 'assistant',    href: '/assistant',          icon: 'fa-wand-magic-sparkles', labelKey: 'sidebarModeAssistant' },
  { id: 'consultation', href: '/consultation-agent', icon: 'fa-file-contract',       labelKey: 'sidebarModeConsultation' },
  { id: 'tasks',        href: '/tasks',              icon: 'fa-list-check',          labelKey: 'sidebarModeTasks' },
  { id: 'agents',       href: '/agents',             icon: 'fa-users-gear',          labelKey: 'sidebarModeAgents' },
]

function modeFromPath(pathname) {
  if (pathname.startsWith('/consultation-agent') || pathname.startsWith('/knowledge-based')) return 'consultation'
  if (pathname.startsWith('/tasks') || pathname.startsWith('/calendar')) return 'tasks'
  if (pathname.startsWith('/agents')) return 'agents'
  // Search is not one of the workspace modes — give it its own value so no
  // mode tab is highlighted as active. Otherwise it would fall through to
  // 'assistant', which both mis-highlights the Assistant tab AND makes the
  // mode-switch click guard (`if (mode !== m.id)`) treat clicking Assistant
  // as a no-op, trapping the user on the search page.
  if (pathname.startsWith('/search')) return 'search'
  return 'assistant'
}

// Which mode a chat thread belongs to. Custom agents (and rows whose agent
// was later deleted) live under the Agents mode.
function modeOfThread(agentId) {
  if (agentId === 'consultation') return 'consultation'
  if (agentId === 'task-manager' || agentId === 'scheduler') return 'tasks'
  if (agentId === 'assistant') return 'assistant'
  return 'agents'
}

// Persisted collapse state, one key per foldable section (BUG-N05).
const CHATS_COLLAPSED_KEY = 'dvt_chats_collapsed'
const AGENTS_COLLAPSED_KEY = 'dvt_agents_collapsed'

/** Collapsed/expanded state for one sidebar section, remembered across sessions. */
function usePersistedCollapse(storageKey) {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem(storageKey) === '1' } catch { return false }
  })

  const toggle = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev
      try { localStorage.setItem(storageKey, next ? '1' : '0') } catch { /* non-critical */ }
      return next
    })
  }, [storageKey])

  return [collapsed, toggle]
}

/**
 * Section header that folds its contents away.
 *
 * Shared by Chats and Agents so the two headers cannot drift apart — the same
 * chevron, the same hit area, the same aria wiring.
 */
function CollapsibleSectionTitle({ label, collapsed, onToggle, controls, strings, children }) {
  return (
    <div className={styles.sectionTitle}>
      <button
        type="button"
        className={styles.sectionToggle}
        onClick={onToggle}
        aria-expanded={!collapsed}
        aria-controls={controls}
        title={collapsed
          ? (strings.sidebarExpandSection ?? 'Expand section')
          : (strings.sidebarCollapseSection ?? 'Collapse section')}
      >
        <i
          className={`fas ${collapsed ? 'fa-chevron-right' : 'fa-chevron-down'} ${styles.sectionChevron}`}
          aria-hidden="true"
        />
        <span>{label}</span>
        {children}
      </button>
    </div>
  )
}

export default function Sidebar({
  collapsed = true,
  pinned = false,
  onTogglePin,
  onClose,
}) {
  const { strings, language, isArabic, toggleLanguage } = useLanguage()
  const { username: authDisplayName, logout } = useAuth()
  const { agents } = useAgents()
  const navigate = useNavigate()
  const location = useLocation()
  const { pathname } = location
  // Active mode follows the route, so deep links and in-page navigation keep
  // the switcher and the panel content in sync without extra state.
  const mode = modeFromPath(pathname)
  // Track which thread is currently being viewed so we can highlight it.
  const activeThreadId = new URLSearchParams(location.search).get('thread')
  // Chats and Agents both fold away (BUG-N05), each remembering its own state.
  const [chatsCollapsed, toggleChats] = usePersistedCollapse(CHATS_COLLAPSED_KEY)
  const [agentsCollapsed, toggleAgentsCollapsed] = usePersistedCollapse(AGENTS_COLLAPSED_KEY)

  const toggleChatsCollapsed = useCallback(() => {
    toggleChats()
    // Folding the section away must not leave a row menu floating with no row
    // under it. Harmless on expand — a menu cannot be open while collapsed.
    setOpenMenuAgentId(null)
    setMenuAnchorTop(null)
  }, [toggleChats])
  const [chatThreads, setChatThreads] = useState(() => readAllChatThreads())
  // Tracks thread IDs that came from the backend and are NOT stored in localStorage.
  // The subscribeChatHistory callback only reads localStorage, so without this ref
  // those entries would be lost from state every time any localStorage write fires.
  const backendOnlyIdsRef = useRef(new Set())
  const displayName = authDisplayName || 'User'
  const [openMenuAgentId, setOpenMenuAgentId] = useState(null)
  const [menuAnchorTop, setMenuAnchorTop] = useState(null)
  const [profileMenuOpen, setProfileMenuOpen] = useState(false)
  const [profileMenuPos, setProfileMenuPos] = useState(null)
  const [editingThreadId, setEditingThreadId] = useState(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [confirmDeleteTarget, setConfirmDeleteTarget] = useState(null)
  const [deletedAgentNotice, setDeletedAgentNotice] = useState(null)
  const [showMyDocs, setShowMyDocs] = useState(false)
  const sidebarRef = useRef(null)
  // The floating menus are absolutely positioned against .surface (the
  // bubble), which is inset 12px inside the aside — anchor math must use
  // the surface rect, not the aside rect, or every menu lands 12px low.
  const surfaceRef = useRef(null)
  const scrollAreaRef = useRef(null)
  const renameInputRef = useRef(null)

  useEffect(() => {
    return subscribeChatHistory(() => {
      setChatThreads((prev) => {
        const fromStorage = readAllChatThreads()
        // Start with all localStorage threads (handles adds, updates, and deletes).
        const next = { ...fromStorage }
        // Re-add backend-only entries that are still present in the current state.
        // Without this, every localStorage write would wipe threads that were
        // fetched from the DB but never persisted to localStorage.
        for (const id of backendOnlyIdsRef.current) {
          if (!next[id] && prev[id]) {
            next[id] = prev[id]
          }
        }
        return next
      })
    })
  }, [])

  // When an agent is hard-deleted, the backend purges its chat_history rows
  // but the localStorage copy stays. Keep those rows in sidebar state so the
  // user can still SEE the conversation history (TC-06-03) — the chatHistoryItems
  // memo flags them with isDeletedAgent, the title gets a "[Deleted Agent]"
  // prefix, and clicking the row opens the "deleted agent" notice instead of
  // navigating to a dead /agents?chat=… route. We do drop the backend-only
  // tracking flag since the row is no longer fetchable from the DB.
  useEffect(() => {
    const onAgentDeleted = (event) => {
      const deletedAgentId = String(event?.detail?.agentId || '')
      if (!deletedAgentId) return
      setChatThreads((prev) => {
        let mutated = false
        const next = { ...prev }
        for (const [chatId, thread] of Object.entries(prev)) {
          if (String(thread?.agentId || '') === deletedAgentId) {
            if (backendOnlyIdsRef.current.delete(chatId) && !readAllChatThreads()[chatId]) {
              // Backend-only entry with nothing in localStorage — there is no
              // record left to display, so drop it from the sidebar.
              delete next[chatId]
              mutated = true
            }
          }
        }
        return mutated ? next : prev
      })
    }
    window.addEventListener('app:agent-deleted', onAgentDeleted)
    return () => window.removeEventListener('app:agent-deleted', onAgentDeleted)
  }, [])

  // Merge DB-backed threads (owned by the authenticated user) into the sidebar
  // state. Local state still wins when a chat_id exists in both places so the
  // currently-active session's in-memory messages stay visible without waiting
  // for a round-trip. Re-runs when pathname changes so navigating back to the
  // sidebar picks up any new threads written by the backend during a chat.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const remote = await listChatThreads()
        if (cancelled || !Array.isArray(remote)) return
        // Tombstones cover the case where a delete failed mid-flight (e.g.
        // backend returned 405 because uvicorn hadn't reloaded). Without this
        // filter the row would re-appear on every refresh until the backend
        // confirms the row is gone.
        const tombstones = readDeletedTombstones()
        // Retry any deletes that previously failed. On success the tombstone
        // is cleared; on failure it stays so the row remains hidden. We fire
        // these in parallel and don't await them — the UI doesn't need to
        // block on a best-effort sync.
        for (const chatId of tombstones) {
          deleteChatThreadRemote(chatId)
            .then(() => clearDeletedTombstone(chatId))
            .catch(() => {})
        }
        // Cache the backend's title and agent for anything localStorage is
        // missing them for, BEFORE any chat hook writes its first local record.
        // Opening a backend-only conversation otherwise created a local record
        // with an empty title, and the row fell back to rendering the raw first
        // user message in place of the generated one (BUG-N04). Adds only —
        // a local rename always wins.
        seedBackendThreadMeta(
          remote
            .filter((thread) => thread?.chat_id && !tombstones.has(thread.chat_id))
            .map((thread) => ({
              chat_id: thread.chat_id,
              title: thread.title || '',
              agentId: agentIdFromBackend(thread),
              // Both needed to build a complete record for a thread that has no
              // local copy — see newSeededRecord (BUG-N14).
              messageCount: thread.message_count ?? 0,
              lastMessageAt: thread.last_message_at || '',
            })),
        )

        // Snapshot localStorage so we can tell which backend threads are not
        // stored locally. Must be read before setChatThreads so the ref update
        // is synchronous with the decision we made here.
        const inStorage = readAllChatThreads()
        for (const thread of remote) {
          if (!thread?.chat_id || tombstones.has(thread.chat_id)) continue
          if (!inStorage[thread.chat_id]) {
            backendOnlyIdsRef.current.add(thread.chat_id)
          } else {
            backendOnlyIdsRef.current.delete(thread.chat_id)
          }
        }
        setChatThreads((prev) => {
          const next = { ...prev }
          for (const thread of remote) {
            if (!thread?.chat_id) continue
            if (tombstones.has(thread.chat_id)) continue
            if (!next[thread.chat_id]) {
              next[thread.chat_id] = backendSummaryToThreadRecord(thread)
            } else {
              const backendAgentId = agentIdFromBackend(thread)
              // Keep local messages, but prefer backend title when the local
              // record hasn't set one yet — avoids flicker when a fresh title
              // is persisted server-side.
              if (!next[thread.chat_id].title && thread.title) {
                next[thread.chat_id] = { ...next[thread.chat_id], title: thread.title }
              }
              // Self-heal stale local agent mapping for previously cached rows
              // so historical task threads route to /tasks instead of /assistant.
              if (next[thread.chat_id].agentId !== backendAgentId) {
                next[thread.chat_id] = { ...next[thread.chat_id], agentId: backendAgentId }
              }
            }
          }
          return next
        })
      } catch {
        // Unauthenticated or backend down — silently keep localStorage view.
      }
    })()
    return () => { cancelled = true }
  }, [pathname])

  useEffect(() => {
    if (editingThreadId && renameInputRef.current) {
      renameInputRef.current.focus()
      renameInputRef.current.select()
    }
  }, [editingThreadId])

  // Command palette → "My documents" action lands here (the modal state is
  // owned by the sidebar).
  useEffect(() => {
    const openDocs = () => setShowMyDocs(true)
    window.addEventListener('app:open-mydocs', openDocs)
    return () => window.removeEventListener('app:open-mydocs', openDocs)
  }, [])

  useEffect(() => {
    const closeOnOutsideClick = (event) => {
      if (!sidebarRef.current) return
      if (!sidebarRef.current.contains(event.target)) {
        setOpenMenuAgentId(null)
        setMenuAnchorTop(null)
        setProfileMenuOpen(false)
        setProfileMenuPos(null)
      }
    }

    document.addEventListener('pointerdown', closeOnOutsideClick)
    return () => document.removeEventListener('pointerdown', closeOnOutsideClick)
  }, [])

  useEffect(() => {
    const scroller = scrollAreaRef.current
    if (!scroller) return

    const closeMenuOnScroll = () => {
      setOpenMenuAgentId(null)
      setMenuAnchorTop(null)
      setProfileMenuOpen(false)
      setProfileMenuPos(null)
    }

    scroller.addEventListener('scroll', closeMenuOnScroll)
    return () => scroller.removeEventListener('scroll', closeMenuOnScroll)
  }, [])

  // Sidebar is always inline (pushes content) at every width — there's no
  // overlay drawer mode anymore, so we don't auto-close it after navigation.
  // The user toggles open/closed explicitly via the burger button.

  // All agents returned by the API belong to the current user — no filter needed.
  const createdAgents = agents
  const visibleAgents = createdAgents.slice(0, 3)
  const hiddenAgentCount = Math.max(0, createdAgents.length - 3)

  const avatarLetter = getInitial(displayName)

  // Used to tag rows whose agent is a custom agent that no longer exists locally.
  // Anything outside the known non-agent IDs is treated as a custom-agent
  // reference; if it's not in the current agents list, the agent was deleted.
  const activeAgentIds = useMemo(
    () => new Set(agents.map((agent) => String(agent.agent_id))),
    [agents],
  )
  const KNOWN_NON_CUSTOM_AGENTS = useMemo(
    () => new Set(['assistant', 'consultation', 'scheduler', 'task-manager']),
    [],
  )

  const deletedAgentPrefix = strings.sidebarDeletedAgentPrefix ?? (isArabic ? '[وكيل محذوف]' : '[Deleted Agent]')

  const chatHistoryItems = useMemo(() => {
    return Object.entries(chatThreads)
      .map(([threadId, threadData]) => {
        const thread = Array.isArray(threadData?.messages) ? threadData.messages : []
        const visible = thread.filter(
          (message) =>
            message?.id !== 'welcome' &&
            typeof message?.content === 'string' &&
            message.content.trim(),
        )

        // A thread with no locally cached messages is still a real conversation
        // when it carries a title — it just has not been opened on this device.
        // Dropping those made a cleared profile show an empty sidebar against a
        // full backend history (BUG-N14), and made renaming a backend-only thread
        // read as a delete (BUG-N02). Only a thread with neither messages nor a
        // title has genuinely nothing to render.
        const seededTitle = String(threadData?.title || '').trim()
        if (visible.length === 0 && !seededTitle) return null

        const firstUserMessage = visible.find((message) => message.role === 'user')
        const editableTitle =
          String(threadData?.title || '').trim() ||
          String(firstUserMessage?.content || '').trim() ||
          String(visible[0]?.content || '').trim() ||
          strings.sidebarUntitledChat

        // The agentId / isDeletedAgent check below depends on `KNOWN_NON_CUSTOM_AGENTS`
        // and `activeAgentIds` defined in the outer scope; computing the
        // prefix only when applicable avoids redundant string allocations.
        const agentId = threadData?.agentId ?? threadId
        const isDeletedAgent =
          !KNOWN_NON_CUSTOM_AGENTS.has(agentId) && !activeAgentIds.has(String(agentId))

        const baseTitle = shorten(editableTitle) || strings.sidebarUntitledChat
        const derivedTitle = isDeletedAgent
          ? `${deletedAgentPrefix} ${baseTitle}`
          : baseTitle

        // Sort by last activity (stack semantics): the chat that received the
        // most recent message floats to the top. Fall back to createdAt or the
        // last visible message's timestamp for legacy records.
        const lastActivity = new Date(
          threadData?.updatedAt || threadData?.createdAt || visible[visible.length - 1]?.timestamp
        ).getTime()

        return {
          threadId,
          agentId,
          title: derivedTitle,
          editableTitle,
          pinned: !!threadData?.pinned,
          lastActivity: Number.isFinite(lastActivity) ? lastActivity : 0,
          isDeletedAgent,
        }
      })
      .filter(Boolean)
      .sort((a, b) => {
        if (a.pinned !== b.pinned) return a.pinned ? -1 : 1
        return b.lastActivity - a.lastActivity
      })
  }, [chatThreads, strings.sidebarUntitledChat, activeAgentIds, KNOWN_NON_CUSTOM_AGENTS, deletedAgentPrefix])

  // Only the active mode's slice of history is shown; switching tabs swaps
  // the list (and the quick actions) in place.
  // /search is the one route that is not a workspace mode, and it is meant to be
  // the place you see everything — it was rendering the empty state instead
  // (BUG-N06). Everywhere else the list stays scoped to the active mode.
  //
  // Date and agent label deliberately live only on /search: in the rail they
  // crowded a row whose job is to be scannable by title alone.
  const modeChats = useMemo(
    () => (mode === 'search'
      ? chatHistoryItems
      : chatHistoryItems.filter((item) => modeOfThread(String(item.agentId)) === mode)),
    [chatHistoryItems, mode],
  )


  const togglePin = (agentId, pinned, threadAgentId) => {
    // threadAgentId is passed explicitly: without it the store had to invent one
    // for a backend-only thread and used the thread id, which bucketed the row
    // into no workspace mode and made it vanish (BUG-N02).
    updateChatThreadMeta(agentId, { pinned: !pinned, agentId: threadAgentId })
    setEditingThreadId(null)
    setRenameDraft('')
    setOpenMenuAgentId(null)
    setMenuAnchorTop(null)
  }

  const beginRenameChat = (agentId, currentTitle) => {
    setRenameDraft(String(currentTitle || ''))
    setEditingThreadId(agentId)
    setOpenMenuAgentId(null)
    setMenuAnchorTop(null)
  }

  const cancelRenameChat = useCallback(() => {
    setEditingThreadId(null)
    setRenameDraft('')
  }, [])

  const saveRenameChat = useCallback((agentId, fallbackTitle, threadAgentId) => {
    const trimmed = renameDraft.replace(/\s+/g, ' ').trim()

    if (!trimmed) {
      cancelRenameChat()
      return
    }

    if (trimmed !== String(fallbackTitle || '').trim()) {
      // Local write first so the row updates instantly, then persist. Passing
      // the agent id keeps a backend-only thread in its workspace mode (BUG-N02).
      updateChatThreadMeta(agentId, { title: trimmed, agentId: threadAgentId })
      // Without this the new title lived only in this browser: it was invisible
      // on any other device and gone with site data (BUG-N01). Fire-and-forget —
      // the local write already reflects the change, and a failure here should
      // not block the UI.
      renameChatThreadRemote(agentId, trimmed).catch((err) => {
        console.error('[sidebar] failed to persist rename:', err)
      })
    }

    cancelRenameChat()
  }, [cancelRenameChat, renameDraft])

  const removeChat = (chatId) => {
    // Remove from backend-only tracking first so the subscribeChatHistory
    // callback does not re-add this entry after it is deleted.
    backendOnlyIdsRef.current.delete(chatId)
    // Hard-delete from both stores: localStorage covers active sessions and
    // any agent that hasn't been migrated to DB persistence yet (Consultation,
    // Scheduler); the backend call removes the chat_history rows owned by
    // this user. Optimistically clear the row from local state so the row
    // disappears immediately even before the backend round-trip completes.
    //
    // The tombstone is what makes the delete *stick* across refreshes when
    // the backend round-trip fails or is rejected (e.g. stale uvicorn that
    // doesn't have the DELETE handler yet → 405). Without it, the next
    // sidebar fetch would merge the still-present row back into state and
    // the chat would appear to come back to life.
    addDeletedTombstone(chatId)
    deleteChatThread(chatId)
    setChatThreads((prev) => {
      if (!prev[chatId]) return prev
      const next = { ...prev }
      delete next[chatId]
      return next
    })
    deleteChatThreadRemote(chatId)
      .then(() => {
        // Backend confirmed the row is gone (204 or 404). Drop the tombstone
        // so the localStorage set doesn't grow without bound.
        clearDeletedTombstone(chatId)
      })
      .catch(() => {
        // Network, 5xx, or 405 — keep the tombstone so the row stays hidden
        // even after a refresh. Once the backend is healthy and the next
        // delete attempt succeeds, the tombstone will be cleared.
      })
    setEditingThreadId(null)
    setRenameDraft('')
    setOpenMenuAgentId(null)
    setMenuAnchorTop(null)
    setConfirmDeleteTarget(null)

    // Deleting the conversation that is currently open used to leave ?thread=<id>
    // in the URL and its messages on screen, so the user could keep reading — and
    // keep replying to — a thread that no longer exists, and reloading that URL
    // pointed at a deleted thread (BUG-N03). Reset to a fresh chat on the same
    // page. Only when the deleted row IS the open one; deleting any other row
    // must not disturb the conversation in view.
    if (chatId === activeThreadId) startNewChat()
  }

  const startNewChat = () => {
    setOpenMenuAgentId(null)
    setMenuAnchorTop(null)
    setEditingThreadId(null)
    setRenameDraft('')
    
    // If the user clicks "New Chat" from a 404 page or settings, route them back 
    // to the main assistant. Otherwise, clear the chat for their current agent.
    // '/calendar' removed — Calendar & Scheduling module hidden for client live version (develop_v11).
    const validPaths = ['/assistant', '/consultation-agent', '/agents', '/tasks']
    const targetPath = validPaths.includes(pathname) ? pathname : '/assistant'

    const params = new URLSearchParams()
    // If the user is currently chatting with a specific agent, preserve that modal
    if (targetPath === '/agents') {
      const activeAgentId = new URLSearchParams(location.search).get('chat')
      if (activeAgentId) {
        params.set('chat', activeAgentId)
      }
    }
    params.set('new', Date.now())
    
    navigate(`${targetPath}?${params.toString()}`)
  }

  const openMenuItem = useMemo(
    () => modeChats.find((item) => item.threadId === openMenuAgentId) || null,
    [modeChats, openMenuAgentId],
  )

  // On small screens the expanded sidebar is an overlay drawer — close it
  // after navigating so the destination isn't hidden behind it.
  const closeIfMobile = () => {
    if (typeof window !== 'undefined' && window.matchMedia?.('(max-width: 768px)').matches) {
      onClose?.()
    }
  }

  return (
    <>
      {!collapsed && (
        <div className={styles.backdrop} onClick={onClose} aria-hidden="true" />
      )}
    <aside
      ref={sidebarRef}
      className={[
        styles.sidebar,
        collapsed ? styles.collapsed : styles.open,
        pinned ? styles.pinnedOpen : '',
      ].filter(Boolean).join(' ')}
      dir={isArabic ? 'rtl' : 'ltr'}
    >
     <div ref={surfaceRef} className={styles.surface} style={profileMenuOpen && profileMenuPos != null ? { overflow: 'visible' } : undefined}>
      {/* ── Top controls: open/close toggle + search, above the switcher ── */}
      <div className={styles.topRow}>
        <Tooltip label={strings.sidebarToggle} placement={collapsed ? 'right' : 'bottom'}>
          <button
            type="button"
            className={`${styles.pinBtn} ${pinned ? styles.pinBtnActive : ''}`}
            onClick={onTogglePin}
            aria-label={strings.sidebarToggle}
            aria-expanded={!collapsed}
          >
            <i className="fas fa-table-columns" aria-hidden="true" />
          </button>
        </Tooltip>

        <Tooltip label={strings.sidebarSearch} placement={collapsed ? 'right' : 'bottom'}>
          <NavLink
            to="/search"
            aria-label={strings.sidebarSearch}
            onClick={closeIfMobile}
            className={({ isActive }) => `${styles.searchBtn} ${isActive ? styles.searchBtnActive : ''}`}
          >
            <i className="fas fa-magnifying-glass" aria-hidden="true" />
          </NavLink>
        </Tooltip>

        {collapsed && (
          <Tooltip label={strings.sidebarNewChat} placement="right">
            <button
              type="button"
              className={styles.pinBtn}
              onClick={startNewChat}
              aria-label={strings.sidebarNewChat}
            >
              <i className="fas fa-pen-to-square" aria-hidden="true" />
            </button>
          </Tooltip>
        )}
      </div>

      {collapsed && <div className={styles.topSeparator} />}

      {/* ── Mode switcher (Assistant / Consultation / Tasks / Agents) ──
          Always rendered: a vertical icon column on the collapsed rail (so
          the four workspaces stay one tap away) that reflows into the
          horizontal segmented control when the sidebar opens. */}
      <div className={styles.modeSwitch} role="tablist" aria-label="Workspace">
        {MODES.map((m) => (
          <Tooltip
            key={m.id}
            label={strings[m.labelKey]}
            placement={collapsed ? 'right' : 'bottom'}
            disabled={mode === m.id}
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === m.id}
              aria-label={strings[m.labelKey]}
              className={`${styles.modeTab} ${mode === m.id ? styles.modeTabActive : ''}`}
              onClick={() => {
                // Compare against the actual path, not `mode` — Calendar and
                // Tasks share the 'tasks' mode (see modeFromPath), so a
                // mode-equality check would no-op the Tasks tab while on
                // /calendar, trapping the user there.
                if (pathname !== m.href) navigate(m.href)
                closeIfMobile()
              }}
            >
              <i className={`fas ${m.icon}`} aria-hidden="true" />
              {mode === m.id && <span className={styles.modeTabLabel}>{strings[m.labelKey]}</span>}
            </button>
          </Tooltip>
        ))}
      </div>

      <div ref={scrollAreaRef} className={styles.sidebarScrollArea}>
        {!collapsed && (
          <div className={styles.menuBlock}>
            <button type="button" className={styles.menuItem} onClick={startNewChat}>
              <i className="fas fa-pen-to-square" aria-hidden="true" />
              <span>{strings.sidebarNewChat}</span>
            </button>

            {/* Calendar & Scheduling sub-link hidden for client live version (develop_v11).
                The Tasks workspace mode stays; only the Calendar entry is removed. */}
            {/* {mode === 'tasks' && (
              <NavLink
                to="/calendar"
                onClick={closeIfMobile}
                className={({ isActive }) => `${styles.menuItem} ${isActive ? styles.active : ''}`}
              >
                <i className="fas fa-calendar-days" aria-hidden="true" />
                <span>{strings.navCalendar}</span>
              </NavLink>
            )} */}
          </div>
        )}

        {!collapsed && mode === 'agents' && (
          <>
            <CollapsibleSectionTitle
              label={strings.sidebarAgentsSection}
              collapsed={agentsCollapsed}
              onToggle={toggleAgentsCollapsed}
              controls="sidebar-agents-list"
              strings={strings}
            />

            {!agentsCollapsed && (
            <div id="sidebar-agents-list" className={styles.subList}>
              {visibleAgents.length > 0 ? (
                <>
                  {visibleAgents.map((agent) => (
                    <Link
                      key={String(agent.agent_id)}
                      to={`/agents?chat=${encodeURIComponent(String(agent.agent_id))}`}
                      className={styles.subItem}
                      title={agent.name}
                    >
                      <i className={`fas fa-user-graduate ${styles.subIcon}`} />
                      <span className={styles.subText}>{agent.name}</span>
                    </Link>
                  ))}
                  {hiddenAgentCount > 0 && (
                    <Link to="/agents" className={styles.subShowMore}>
                      <i className="fas fa-ellipsis" aria-hidden="true" />
                      <span className={styles.subText}>+{hiddenAgentCount} {strings.sidebarMoreAgents}</span>
                    </Link>
                  )}
                </>
              ) : (
                <div className={styles.emptyState}>
                  <span>{strings.sidebarNoAgents}</span>
                  {/* Copy alone left a new user with no route out of the empty
                      state; the action belongs where the gap is (BUG-U13). */}
                  <Link to="/agents" className={styles.emptyAction} onClick={closeIfMobile}>
                    <i className="fas fa-plus" aria-hidden="true" />
                    {strings.sidebarNoAgentsAction ?? 'Create an agent'}
                  </Link>
                </div>
              )}
            </div>
            )}
          </>
        )}

        {!collapsed && (
          <>
            {/* The header was a plain div with no role and no chevron, so a long
                history could not be folded away to reach the agents list or the
                footer controls (BUG-N05). State persists under dvt_chats_collapsed. */}
            <CollapsibleSectionTitle
              label={strings.sidebarChats}
              collapsed={chatsCollapsed}
              onToggle={toggleChatsCollapsed}
              controls="sidebar-chat-list"
              strings={strings}
            >
              {/* Only on /search, where the list is every conversation and the
                  number therefore describes what is actually below it. On a
                  workspace route the list is mode-scoped, so a total across all
                  modes just contradicted the rows on screen. Counts modeChats,
                  not the full set, so the two can never drift apart. */}
              {mode === 'search' && (
                <span className={styles.sectionCount}>{modeChats.length}</span>
              )}
            </CollapsibleSectionTitle>

            {!chatsCollapsed && (
            <div id="sidebar-chat-list" className={styles.chatList}>
              {modeChats.length > 0 ? (
                modeChats.map((item) => (
                  <div
                    key={item.threadId}
                    className={[
                      styles.chatRow,
                      editingThreadId === item.threadId ? styles.chatRowEditing : '',
                      item.pinned ? styles.chatRowPinned : '',
                      openMenuAgentId === item.threadId ? styles.chatRowOpen : '',
                      item.threadId === activeThreadId && editingThreadId !== item.threadId ? styles.chatRowActive : '',
                    ].filter(Boolean).join(' ')}
                  >
                    {editingThreadId === item.threadId ? (
                      <input
                        ref={renameInputRef}
                        className={styles.chatRenameInput}
                        type="text"
                        value={renameDraft}
                        maxLength={120}
                        onChange={(event) => setRenameDraft(event.target.value)}
                        onBlur={() => saveRenameChat(item.threadId, item.editableTitle, item.agentId)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter') {
                            event.preventDefault()
                            event.currentTarget.blur()
                            return
                          }

                          if (event.key === 'Escape') {
                            event.preventDefault()
                            cancelRenameChat()
                          }
                        }}
                        aria-label={strings.sidebarRename}
                      />
                    ) : (
                      <Link
                        to={agentRoute(item.agentId, item.threadId)}
                        className={styles.chatItem}
                        title={item.editableTitle}
                        onClick={(event) => {
                          if (item.isDeletedAgent) {
                            // Block navigation — the agent is gone, so the
                            // /agents?chat=… route would land the user on an
                            // empty page with no modal. Show a notice instead.
                            event.preventDefault()
                            event.stopPropagation()
                            setDeletedAgentNotice(item)
                            setOpenMenuAgentId(null)
                            setMenuAnchorTop(null)
                          }
                        }}
                      >
                        {/* Plain span — using AnimatedWordText here replayed the
                            typewriter every time the title prop string changed
                            (e.g. async title generation backfilled, sidebar
                            re-merged backend titles, etc). That made unrelated
                            rows animate on every sidebar click. */}
                        <span className={styles.chatText}>{item.title}</span>
                      </Link>
                    )}

                    {item.pinned && (
                      <span className={styles.chatPinnedBadge} title={strings.sidebarPin} aria-label={strings.sidebarPin}>
                        <i className="fas fa-thumbtack" aria-hidden="true" />
                      </span>
                    )}

                    <button
                      type="button"
                      className={styles.chatMoreBtn}
                      title="More"
                      onClick={(event) => {
                        event.preventDefault()
                        event.stopPropagation()
                        if (!surfaceRef.current) {
                          setOpenMenuAgentId((current) => (current === item.threadId ? null : item.threadId))
                          return
                        }

                        const buttonRect = event.currentTarget.getBoundingClientRect()
                        const panelRect = surfaceRef.current.getBoundingClientRect()
                        const rawTop = buttonRect.top - panelRect.top + buttonRect.height / 2
                        const safeTop = Math.max(56, Math.min(panelRect.height - 56, rawTop))

                        setOpenMenuAgentId((current) => {
                          if (current === item.threadId) {
                            setMenuAnchorTop(null)
                            return null
                          }
                          setMenuAnchorTop(safeTop)
                          return item.threadId
                        })
                      }}
                    >
                      <i className="fas fa-ellipsis-vertical" aria-hidden="true" />
                    </button>
                  </div>
                ))
              ) : (
                <div className={styles.emptyState}>{strings.sidebarChatsPlaceholder}</div>
              )}
            </div>
            )}

            {openMenuItem && menuAnchorTop != null && (
              <div
                className={`${styles.chatMenu} ${styles.chatMenuFloating} ${styles.chatMenuToContent}`}
                style={{ top: `${menuAnchorTop}px` }}
              >
                <button
                  type="button"
                  className={styles.chatMenuItem}
                  onClick={() => togglePin(openMenuItem.threadId, openMenuItem.pinned, openMenuItem.agentId)}
                >
                  <i className="fas fa-thumbtack" aria-hidden="true" />
                  <span>{openMenuItem.pinned ? strings.sidebarUnpin : strings.sidebarPin}</span>
                </button>
                <button
                  type="button"
                  className={styles.chatMenuItem}
                  onClick={() => beginRenameChat(openMenuItem.threadId, openMenuItem.editableTitle)}
                >
                  <i className="fas fa-pen" aria-hidden="true" />
                  <span>{strings.sidebarRename}</span>
                </button>
                <button
                  type="button"
                  className={`${styles.chatMenuItem} ${styles.chatMenuDanger}`}
                  onClick={() => {
                    setConfirmDeleteTarget(openMenuItem)
                    setOpenMenuAgentId(null)
                    setMenuAnchorTop(null)
                  }}
                >
                  <i className="fas fa-trash" aria-hidden="true" />
                  <span>{strings.sidebarDelete}</span>
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* Pinned footer — language + account never scroll; the lists above
          scroll underneath them inside sidebarScrollArea. */}
      <div className={styles.bottomBlock}>
          <Tooltip label={strings.langToggleTitle} placement="right">
            <button
              type="button"
              className={styles.menuItem}
              onClick={toggleLanguage}
              aria-label={strings.langToggleTitle}
            >
              <i className="fas fa-globe" aria-hidden="true" />
              {/* translate="no" — the label is the name of the *other*
                  language, written in that language; browser translation
                  would defeat the point. */}
              {!collapsed && (
                <span translate="no">{language === 'en' ? 'العربية' : 'English'}</span>
              )}
            </button>
          </Tooltip>

          <Tooltip label={displayName} placement="right" disabled={!collapsed || profileMenuOpen}>
          <button
            type="button"
            className={styles.profileButton}
            aria-haspopup="menu"
            aria-expanded={profileMenuOpen}
            onClick={(event) => {
              event.preventDefault()
              event.stopPropagation()
              if (!surfaceRef.current) {
                setProfileMenuOpen((open) => !open)
                return
              }

              const buttonRect = event.currentTarget.getBoundingClientRect()
              const panelRect = surfaceRef.current.getBoundingClientRect()

              setProfileMenuOpen((open) => {
                if (open) {
                  setProfileMenuPos(null)
                  return false
                }
                // Pop out to the side of the rail — to the right in LTR, to the
                // left in RTL (handled by the inset-inline-start offset) —
                // vertically centred on the profile button in both the
                // collapsed and expanded sidebar.
                const rawTop = buttonRect.top - panelRect.top + buttonRect.height / 2
                const top = Math.max(56, Math.min(panelRect.height - 56, rawTop))
                setProfileMenuPos({ top })
                // Close any open chat menu so only one floats at a time.
                setOpenMenuAgentId(null)
                setMenuAnchorTop(null)
                return true
              })
            }}
          >
            <span className={styles.profileAvatar}>{avatarLetter}</span>
            {!collapsed && <span className={styles.profileName}>{displayName}</span>}
          </button>
          </Tooltip>
        </div>

        {/*
          The profile menu is rendered as a sibling of bottomBlock — not a
          child — because the expanded sidebar applies a sidebarReveal
          animation to bottomBlock with animation-fill-mode: both. That
          leaves a non-none transform on the element after the animation,
          which would create a new containing block for the absolutely-
          positioned menu and push it off-screen. Keeping the menu at the
          .surface level preserves the bubble as its containing block in
          both collapsed and expanded states.
        */}
        {profileMenuOpen && profileMenuPos != null && (
          <div
            className={`${styles.chatMenu} ${styles.chatMenuFloating} ${styles.chatMenuToRight}`}
            style={{ top: `${profileMenuPos.top}px` }}
            role="menu"
          >
            <button
              type="button"
              className={`${styles.chatMenuItem} ${styles.chatMenuDanger}`}
              onClick={() => {
                setProfileMenuOpen(false)
                setProfileMenuPos(null)
                logout()
              }}
              role="menuitem"
            >
              <i className="fas fa-right-from-bracket" aria-hidden="true" />
              <span>{strings.sidebarLogout}</span>
            </button>
          </div>
        )}
     </div>
    </aside>

    {showMyDocs && (
      <MyDocumentsModal onClose={() => setShowMyDocs(false)} />
    )}

    {deletedAgentNotice && (
      <div className={sharedStyles.overlay} onClick={() => setDeletedAgentNotice(null)} style={{ zIndex: 9999 }}>
        <div className={sharedStyles.confirmModal} onClick={(e) => e.stopPropagation()}>
          <div className={sharedStyles.modalHeader}>
            <div>
              <div className={sharedStyles.modalTitle}>
                {strings.deletedAgentNoticeTitle ?? 'Agent no longer available'}
              </div>
            </div>
            <button className={sharedStyles.closeBtn} onClick={() => setDeletedAgentNotice(null)}>
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>

          <div className={sharedStyles.deleteWarningBox}>
            <i className="fas fa-circle-info" aria-hidden="true" />
            <p>{strings.deletedAgentNoticeBody ?? 'This conversation was with an agent that has been deleted. The agent and its data are no longer accessible.'}</p>
          </div>

          <div className={sharedStyles.actions}>
            <button className={sharedStyles.cancelBtn} onClick={() => setDeletedAgentNotice(null)}>
              {strings.deletedAgentNoticeOk ?? 'OK'}
            </button>
            <button
              className={sharedStyles.dangerBtn}
              onClick={() => {
                const target = deletedAgentNotice
                setDeletedAgentNotice(null)
                if (target) removeChat(target.threadId)
              }}
            >
              <i className="fas fa-trash" aria-hidden="true" />
              {strings.deletedAgentNoticeDelete ?? 'Delete this chat'}
            </button>
          </div>
        </div>
      </div>
    )}

    {confirmDeleteTarget && (
      <div className={sharedStyles.overlay} onClick={() => setConfirmDeleteTarget(null)} style={{ zIndex: 9999 }}>
        <div className={sharedStyles.confirmModal} onClick={(e) => e.stopPropagation()}>
          <div className={sharedStyles.modalHeader}>
            <div>
              <div className={sharedStyles.modalTitle}>
                {(strings.deleteChatConfirmTitle ?? 'Delete chat ({title})').replace('{title}', confirmDeleteTarget.title)}
              </div>
            </div>
            <button className={sharedStyles.closeBtn} onClick={() => setConfirmDeleteTarget(null)}>
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>

          <div className={sharedStyles.deleteWarningBox}>
            <i className="fas fa-triangle-exclamation" aria-hidden="true" />
            <p>{strings.deleteChatConfirmBody}</p>
          </div>

          <div className={sharedStyles.actions}>
            <button className={sharedStyles.cancelBtn} onClick={() => setConfirmDeleteTarget(null)}>
              {strings.cancel ?? 'Cancel'}
            </button>
            <button
              className={sharedStyles.dangerBtn}
              onClick={() => removeChat(confirmDeleteTarget.threadId)}
            >
              <i className="fas fa-trash" aria-hidden="true" />
              {strings.deleteChatConfirmBtn}
            </button>
          </div>
        </div>
      </div>
    )}
    </>
  )
}

function getInitial(name) {
  const first = (name || '').trim().charAt(0)
  return first ? first.toUpperCase() : 'U'
}

function agentRoute(agentId, threadId) {
  if (agentId === 'assistant') return `/assistant?thread=${threadId}`
  if (agentId === 'scheduler') return `/calendar?thread=${threadId}`
  if (agentId === 'task-manager') return `/tasks?thread=${threadId}`
  if (agentId === 'consultation') return `/consultation-agent?thread=${threadId}`
  // Custom agent — link to agents page with chat open and thread restored
  return `/agents?chat=${encodeURIComponent(agentId)}&thread=${threadId}`
}
