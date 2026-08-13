import { useState, useCallback, useEffect } from 'react'
import {
  listAgents as apiList,
  createAgent as apiCreate,
  deleteAgent as apiDelete,
} from '@/services/api'

// ── Module-level shared cache ─────────────────────────────────────────────────
// All useAgents() instances (Sidebar, Agents page, etc.) share this state.
// Navigating between pages never triggers a redundant network request — the
// cache is only bypassed when a mutation explicitly calls fetchAgents().
let _cache = null             // null = not yet loaded; [] = loaded but empty
let _inflight = null          // shared in-flight Promise (dedup concurrent mounts)
const _listeners = new Set()  // setAgents callbacks from every mounted instance

function _broadcast(data) {
  _cache = data
  for (const fn of _listeners) fn(data)
}

// Call this to force the next mount to re-fetch (e.g. on logout / user switch).
export function invalidateAgentsCache() {
  _cache = null
  _inflight = null
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useAgents() {
  // Initialize immediately from cache so navigating back renders with no flash.
  const [agents, setAgents] = useState(() => _cache ?? [])
  const [isLoading, setIsLoading] = useState(_cache === null)
  const [error, setError] = useState(null)

  // Subscribe this instance to cache broadcasts from any other instance.
  useEffect(() => {
    _listeners.add(setAgents)
    return () => _listeners.delete(setAgents)
  }, [])

  const fetchAgents = useCallback(async () => {
    // If another instance already started a fetch, wait for it instead of
    // issuing a second request. The broadcast will update us via _listeners.
    if (_inflight) {
      setIsLoading(true)
      try { await _inflight } catch { /* error surfaced by the initiating instance */ }
      setIsLoading(false)
      return
    }
    setIsLoading(true)
    setError(null)
    try {
      _inflight = apiList()
      const data = await _inflight
      _broadcast(data)
    } catch (err) {
      setError(err.message)
    } finally {
      _inflight = null
      setIsLoading(false)
    }
  }, [])

  // Only fetch on first mount — skip when the cache is already warm.
  useEffect(() => {
    if (_cache === null) fetchAgents()
  }, [fetchAgents])

  // Create-only helper. Document uploads are handled inside CreateAgentModal
  // (eager uploads against the lazily-created agent so backend errors surface
  // at file-drop time and the create flow can stay atomic via rollback).
  const addAgent = useCallback(async ({ name, description, system_prompt }) => {
    const created = await apiCreate(name, description, system_prompt)
    await fetchAgents()
    return created
  }, [fetchAgents])

  const deleteAgent = useCallback(async (agentId) => {
    await apiDelete(agentId)
    // Optimistic: drop from the shared cache immediately; all instances update.
    _broadcast((_cache ?? []).filter(a => String(a.agent_id) !== String(agentId)))
    // Tell the Sidebar to prune any chat-history rows for this agent. The
    // backend hard-deletes them on the server side; this event keeps the
    // current in-memory thread list in sync without a full reload.
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('app:agent-deleted', { detail: { agentId: String(agentId) } }))
    }
  }, [])

  return { agents, isLoading, error, addAgent, deleteAgent, refetch: fetchAgents }
}
