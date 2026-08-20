import { useEffect, useRef, useState, lazy, Suspense } from 'react'
import { useSearchParams, Link } from 'react-router-dom'
import { useAgents } from '@/hooks/useAgents'
import { useLanguage } from '@/context/LanguageContext'
import AgentCard        from '@/components/agents/AgentCard'
import ErrorToast from '@/components/common/ErrorToast'
import { useErrorToast } from '@/hooks/useErrorToast'
import styles from '@/app/agents/page.module.css'

// Code-split the modals — they render only when opened, so keeping them out of
// the initial /agents chunk shrinks its parse/compile cost on first render.
const CreateAgentModal = lazy(() => import('@/components/agents/CreateAgentModal'))
const AgentChatModal   = lazy(() => import('@/components/agents/AgentChatModal'))
const EditAgentModal   = lazy(() => import('@/components/agents/EditAgentModal'))

export default function AgentsPage() {
  const { strings, isArabic } = useLanguage()
  const { agents, isLoading, error, deleteAgent, refetch } = useAgents()
  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const [showCreate, setShowCreate]         = useState(false)
  const [editingAgent, setEditing]          = useState(null)
  const [chattingWith, setChatting]         = useState(null)
  const [confirmDeleteTarget, setConfirmDeleteTarget] = useState(null)
  const chatAgentId = searchParams.get('chat')
  const chatThreadId = searchParams.get('thread') || null  // chatId to restore, if any
  const newChatToken = searchParams.get('new')

  // Restore the last-open agent chat when the user returns to /agents
  // without any ?chat= URL param (e.g. after navigating to Calendar and back).
  // The chat thread itself is already persisted in localStorage by useAgentChat;
  // we just need to re-open the modal pointed at the same agent + thread.
  useEffect(() => {
    if (chatAgentId) return
    if (newChatToken) return
    try {
      const raw = localStorage.getItem('dvt_last_agent_chat')
      if (!raw) return
      const saved = JSON.parse(raw)
      if (!saved?.agentId) return
      const next = new URLSearchParams(searchParams)
      next.set('chat', String(saved.agentId))
      if (saved.threadId) next.set('thread', String(saved.threadId))
      setSearchParams(next, { replace: true })
    } catch { /* malformed entry — ignore */ }
  }, [chatAgentId, newChatToken, searchParams, setSearchParams])

  // Remember the current agent chat so we can restore it on next visit.
  useEffect(() => {
    if (!chatAgentId) return
    try {
      localStorage.setItem('dvt_last_agent_chat', JSON.stringify({
        agentId: chatAgentId,
        threadId: chatThreadId,
      }))
    } catch { /* storage unavailable — non-critical */ }
  }, [chatAgentId, chatThreadId])
  // Ref so the new-chat effect can read the active agent without it becoming a dep.
  const chattingWithRef = useRef(chattingWith)
  useEffect(() => { chattingWithRef.current = chattingWith }, [chattingWith])

  // New Chat button — if no modal is open, clear out 'new'. If modal IS open,
  // let the modal's internal logic intercept the 'new' token so it can clear its messages.
  useEffect(() => {
    if (!newChatToken) return

    const next = new URLSearchParams(searchParams)

    if (chatAgentId) {
      // Agent chat is open — let AgentChatModal consume 'new' to clear its messages.
      // Clear the draft for this agent here since the modal won't do it.
      if (chattingWithRef.current) {
        localStorage.removeItem(`draft:agent:${String(chattingWithRef.current.agent_id)}`)
      }
      next.delete('thread')
      if (searchParams.get('thread')) setSearchParams(next, { replace: true })
    } else {
      // Not chatting with an agent — simply clean up the URL.
      setChatting(null)
      next.delete('new')
      next.delete('chat')
      next.delete('thread')
      setSearchParams(next, { replace: true })
    }
  }, [newChatToken, chatAgentId, searchParams, setSearchParams])

  // Restore chat modal from URL param (e.g. page refresh or deep link)
  useEffect(() => {
    if (!chatAgentId) {
      setChatting(null)
      return
    }
    if (agents.length === 0) return
    const target = agents.find(a => String(a.agent_id) === chatAgentId)
    if (!target) {
      setChatting(null)
      return
    }
    setChatting(prev =>
      prev && String(prev.agent_id) === String(target.agent_id) ? prev : target
    )
  }, [chatAgentId, agents])

  const openAgentChat = (agent) => {
    setChatting(agent)
    const next = new URLSearchParams(searchParams)
    next.set('chat', String(agent.agent_id))
    next.delete('thread')  // opening fresh — no thread to restore
    setSearchParams(next, { replace: true })
  }

  const closeAgentChat = () => {
    setChatting(null)
    const next = new URLSearchParams(searchParams)
    next.delete('chat')
    next.delete('thread')
    setSearchParams(next, { replace: true })
    // Explicit close — don't auto-restore on the next visit.
    try { localStorage.removeItem('dvt_last_agent_chat') } catch { /* non-critical */ }
    // Rating a conversation inside the modal can leave a Trainer proposal
    // pending. The cards read has_pending_proposal from the shared cache, so
    // without this the "Trainer proposal" badge never appeared for a proposal
    // created in the session that just ended (BUG-A03).
    refetch()
  }

  // The modal does its own create + uploads (so backend errors surface at
  // file-drop time). It calls onSave only on success — we just refresh the
  // list and close. Any pre-finalize error stays inside the modal.
  const handleSaveNew = async () => {
    await refetch()
    setShowCreate(false)
  }

  const handleDelete = (agent) => {
    setConfirmDeleteTarget(agent)
  }

  const handleConfirmDelete = async () => {
    const agent = confirmDeleteTarget
    setConfirmDeleteTarget(null)
    if (chattingWith && String(chattingWith.agent_id) === String(agent.agent_id)) {
      closeAgentChat()
    }
    try {
      await deleteAgent(String(agent.agent_id))
    } catch (err) {
      showToast(err, strings.deleteFailed ?? 'Delete failed')
    }
  }

  return (
    <div
      // Don't apply pageModalOpen here. The class was originally meant for
      // the fullscreen chat (which absolutely covers the page anyway), but
      // it was also kicking in for the regular centered modal stripping
      // the page's padding + gap and visibly shifting the grid behind the
      // semi-transparent overlay. The fullscreen wrap inside AgentChatModal
      // already covers the entire .page area via its own absolute layout,
      // so the page layout never needs to change when the modal opens.
      className={styles.page}
      dir={isArabic ? 'rtl' : 'ltr'}
    >
      <ErrorToast message={toastMessage} onClose={clearToast} title={strings.error ?? 'Error'} />

      <div className={styles.card}>
      {/* Page header — page identity on the leading edge, brand mark on the
          trailing edge (where the create action used to sit) */}
      <div className={styles.pageHeader}>
        <div className={styles.pageBrandLockup}>
          <span className={styles.pageBrandRule} aria-hidden="true" />
          <h1 className={styles.pageTitle}>{strings.agentsTitle}</h1>
        </div>
        <Link to="/assistant" aria-label={strings.navAssistant ?? strings.brandName} title={strings.navAssistant ?? strings.brandName}>
          <img
            src="/images/logo/devoteam-primary.svg"
            alt={strings.brandName}
            width={1118}
            height={330}
            fetchPriority="high"
            decoding="async"
            draggable={false}
            className={styles.pageBrandLogo}
          />
        </Link>
      </div>

      {/* Loading / error states */}
      {isLoading && (
        <div className={styles.grid} aria-hidden="true">
          {[0, 1, 2].map((i) => (
            <div key={i} className={styles.skeletonCard} style={{ animationDelay: `${i * 0.12}s` }} />
          ))}
        </div>
      )}
      {error && (
        <div style={{ padding: 40, textAlign: 'center', color: 'var(--color-error)' }}>
          <i className="fas fa-triangle-exclamation" style={{ marginInlineEnd: 8 }} />
          {error}
          <br />
          <button
            style={{ marginTop: 12, fontSize: 'var(--text-sm)', cursor: 'pointer' }}
            onClick={refetch}
          >
            Retry
          </button>
        </div>
      )}

      {/* Agents grid */}
      {!isLoading && !error && (
        <div className={styles.grid}>
          {agents.map((agent, i) => (
            <AgentCard
              key={String(agent.agent_id)}
              agent={agent}
              delay={i * 0.07}
              onChat={() => openAgentChat(agent)}
              onEdit={() => setEditing(agent)}
              onDelete={() => handleDelete(agent)}
            />
          ))}
          <button className={styles.addCard} onClick={() => setShowCreate(true)}>
            <div className={styles.addIcon}><i className="fas fa-plus" aria-hidden="true" /></div>
            <span>{strings.createNewAgent}</span>
          </button>
        </div>
      )}
      </div>

      {/* Modals — lazy-loaded; Suspense fallback is null since the trigger
          (button/card click) already gives immediate visual feedback. */}
      {showCreate && (
        <Suspense fallback={null}>
          <CreateAgentModal
            onSave={handleSaveNew}
            onClose={() => setShowCreate(false)}
          />
        </Suspense>
      )}

      {editingAgent && (
        <Suspense fallback={null}>
          <EditAgentModal
            agent={editingAgent}
            onClose={() => { setEditing(null); refetch() }}
            onUpdated={(updated) => { setEditing(prev => ({ ...prev, ...updated })); refetch() }}
          />
        </Suspense>
      )}

      {chattingWith && (
        <Suspense fallback={null}>
          <AgentChatModal
            agent={chattingWith}
            initialChatId={chatThreadId}
            onClose={closeAgentChat}
            onBehaviorConfirmed={(updated) => {
              setChatting(prev => ({ ...prev, ...updated }))
              refetch()
            }}
          />
        </Suspense>
      )}

      {confirmDeleteTarget && (
        <div className={styles.overlay} onClick={() => setConfirmDeleteTarget(null)}>
          <div className={styles.confirmModal} onClick={e => e.stopPropagation()}>
            <div className={styles.modalHeader}>
              <div>
                <div className={styles.modalTitle}>
                  {(strings.deleteAgentConfirmTitle ?? 'Delete {name}?').replace('{name}', confirmDeleteTarget.name)}
                </div>
              </div>
              <button className={styles.closeBtn} onClick={() => setConfirmDeleteTarget(null)} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}>
                <i className="fas fa-xmark" aria-hidden="true" />
              </button>
            </div>

            <div className={styles.deleteWarningBox}>
              <i className="fas fa-triangle-exclamation" aria-hidden="true" />
              <p>{strings.deleteAgentConfirmBody ?? 'Are you sure you want to delete this agent? You will lose all its information and will not be able to retrieve it back.'}</p>
            </div>

            <div className={styles.actions}>
              <button className={styles.cancelBtn} onClick={() => setConfirmDeleteTarget(null)}>
                {strings.cancel ?? 'Cancel'}
              </button>
              <button className={styles.dangerBtn} onClick={handleConfirmDelete}>
                <i className="fas fa-trash" aria-hidden="true" />
                {strings.deleteAgentConfirmBtn ?? 'Yes, Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
