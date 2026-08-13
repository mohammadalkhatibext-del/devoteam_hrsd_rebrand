// Chat history is namespaced by the currently-logged-in user_id so two users
// sharing the same browser never see each other's threads. The user_id is
// read from the same localStorage key AuthContext writes.
//
// Limitation: this is still device-local. A user on a second device will
// not see their history. Moving to a DB-backed store is a follow-up.
const STORAGE_KEY_PREFIX = 'dvt_chat_threads'
const TOMBSTONE_KEY_PREFIX = 'dvt_chat_tombstones'
const SYNC_EVENT = 'app:chat-history-updated'

function currentUserKey() {
  try {
    const raw = localStorage.getItem('dvt_auth_user')
    if (!raw) return 'anon'
    const user = JSON.parse(raw)
    return user?.user_id || 'anon'
  } catch {
    return 'anon'
  }
}

function storageKey() {
  return `${STORAGE_KEY_PREFIX}__${currentUserKey()}`
}

function tombstoneKey() {
  return `${TOMBSTONE_KEY_PREFIX}__${currentUserKey()}`
}

// Tombstones cover the case where the user deletes a chat but the backend
// DELETE call fails (offline, 5xx, stale server without the endpoint, etc.).
// Without them, the next sidebar fetch would merge the still-present row
// back into state and the chat would appear to "come back to life" on
// refresh. Cleared once the backend confirms the row is gone (204 or 404).
export function readDeletedTombstones() {
  if (!canUseStorage()) return new Set()
  try {
    const raw = window.localStorage.getItem(tombstoneKey())
    if (!raw) return new Set()
    const arr = JSON.parse(raw)
    return new Set(Array.isArray(arr) ? arr : [])
  } catch {
    return new Set()
  }
}

function writeTombstones(set) {
  if (!canUseStorage()) return
  window.localStorage.setItem(tombstoneKey(), JSON.stringify(Array.from(set)))
  // Tombstone changes do not affect chat thread data — do not dispatch SYNC_EVENT.
  // Dispatching here caused the Sidebar subscriber to call readAllChatThreads(),
  // which reads only localStorage and wiped all backend-only threads from state.
}

export function addDeletedTombstone(threadId) {
  if (!threadId) return
  const set = readDeletedTombstones()
  if (set.has(threadId)) return
  set.add(threadId)
  writeTombstones(set)
}

export function clearDeletedTombstone(threadId) {
  if (!threadId) return
  const set = readDeletedTombstones()
  if (!set.delete(threadId)) return
  writeTombstones(set)
}

// Agent IDs used before thread IDs were introduced.
// For backward compat: records keyed by one of these names have their agentId
// inferred from the key itself.
const LEGACY_AGENT_KEYS = new Set(['assistant', 'consultation', 'scheduler'])

export function generateThreadId() {
  return `thread_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

function canUseStorage() {
  return typeof window !== 'undefined'
}

function serializeMessages(messages) {
  return messages.map((message) => ({
    ...message,
    timestamp:
      message.timestamp instanceof Date
        ? message.timestamp.toISOString()
        : message.timestamp ?? new Date().toISOString(),
  }))
}

// threadId is passed so legacy records (keyed by agentId) can infer their agentId.
function normalizeThreadRecord(threadId, record) {
  const legacyAgentId = LEGACY_AGENT_KEYS.has(threadId) ? threadId : null

  if (Array.isArray(record)) {
    const messages = serializeMessages(record)
    const ts = messages[messages.length - 1]?.timestamp ?? new Date().toISOString()
    return {
      agentId: legacyAgentId ?? threadId,
      messages,
      title: '',
      pinned: false,
      createdAt: ts,
      updatedAt: ts,
    }
  }

  if (!record || typeof record !== 'object') {
    const ts = new Date().toISOString()
    return {
      agentId: legacyAgentId ?? threadId,
      messages: [],
      title: '',
      pinned: false,
      createdAt: ts,
      updatedAt: ts,
    }
  }

  const messages = Array.isArray(record.messages) ? serializeMessages(record.messages) : []

  const updatedAt =
    typeof record.updatedAt === 'string'
      ? record.updatedAt
      : messages[messages.length - 1]?.timestamp ?? new Date().toISOString()

  return {
    agentId: typeof record.agentId === 'string' ? record.agentId : (legacyAgentId ?? threadId),
    messages,
    title: typeof record.title === 'string' ? record.title : '',
    pinned: !!record.pinned,
    // createdAt is set once at first write and never changed — used for stable sidebar order.
    createdAt: typeof record.createdAt === 'string' ? record.createdAt : updatedAt,
    updatedAt,
  }
}

function deserializeMessages(messages) {
  return messages.map((message) => ({
    ...message,
    timestamp: (() => {
      if (message.timestamp instanceof Date) return message.timestamp
      const parsed = new Date(message.timestamp)
      return Number.isNaN(parsed.getTime()) ? new Date() : parsed
    })(),
  }))
}

function saveAllThreads(allThreads) {
  window.localStorage.setItem(storageKey(), JSON.stringify(allThreads))
  window.dispatchEvent(new Event(SYNC_EVENT))
}

export function readAllChatThreads() {
  if (!canUseStorage()) return {}

  try {
    const raw = window.localStorage.getItem(storageKey())
    if (!raw) return {}

    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return {}

    return Object.entries(parsed).reduce((acc, [threadId, record]) => {
      acc[threadId] = normalizeThreadRecord(threadId, record)
      return acc
    }, {})
  } catch {
    return {}
  }
}

export function readChatThread(threadId) {
  const allThreads = readAllChatThreads()
  const thread = normalizeThreadRecord(threadId, allThreads[threadId])
  return deserializeMessages(thread.messages)
}

/**
 * Persist a thread to localStorage.
 *
 * @param {string} threadId   Stable ID for this conversation session.
 * @param {Array}  messages   Current message array.
 * @param {object} options
 *   agentId {string}  Required on first write so sidebar routing works.
 *                     Subsequent writes preserve the stored agentId.
 *
 * Welcome-only state is never persisted — but crucially, the existing thread
 * is also never deleted. Skipping a write leaves past conversations intact.
 */
export function writeChatThread(threadId, messages, options = {}) {
  if (!canUseStorage()) return

  const { agentId, title } = options
  const nextThread = Array.isArray(messages) ? messages : []

  const isWelcomeOnly = nextThread.length === 1 && nextThread[0]?.id === 'welcome'
  if (nextThread.length === 0 || isWelcomeOnly) return  // skip — never delete

  const allThreads = readAllChatThreads()
  const rawExisting = allThreads[threadId]
  const existing = normalizeThreadRecord(threadId, rawExisting)

  const now = new Date().toISOString()

  // createdAt must be stable so sidebar order doesn't shift when a thread is
  // opened or re-synced. If this thread is already in localStorage, keep its
  // createdAt. If this is the first local write (e.g. a backend-synced thread
  // being cached for the first time), anchor createdAt to the oldest message's
  // timestamp rather than "now" — otherwise the chat would jump to the top of
  // the sidebar every time it is first opened on this device.
  let stableCreatedAt = rawExisting?.createdAt || null
  if (!stableCreatedAt) {
    const earliest = nextThread.reduce((min, m) => {
      const ts = m.timestamp instanceof Date ? m.timestamp.getTime() : new Date(m.timestamp || 0).getTime()
      return Number.isFinite(ts) && ts < min ? ts : min
    }, Number.POSITIVE_INFINITY)
    stableCreatedAt = Number.isFinite(earliest) ? new Date(earliest).toISOString() : now
  }

  // Derive updatedAt from the last real message's timestamp, not "now".
  // The sidebar sorts by updatedAt; using "now" would cause a thread to jump
  // to the top every time it is opened and re-hydrated from the backend
  // (the rehydrate write would otherwise bump updatedAt unrelated to any new
  // user activity). Live messages still have new Date() timestamps, so order
  // updates naturally when actually chatting.
  const lastMsg = nextThread[nextThread.length - 1]
  const lastTs = lastMsg?.timestamp instanceof Date
    ? lastMsg.timestamp.getTime()
    : new Date(lastMsg?.timestamp || 0).getTime()
  const stableUpdatedAt = Number.isFinite(lastTs) && lastTs > 0
    ? new Date(lastTs).toISOString()
    : (rawExisting?.updatedAt || now)

  const nextRecord = {
    ...existing,
    ...(agentId ? { agentId } : {}),
    ...(title ? { title } : {}),
    createdAt: stableCreatedAt,
    messages: serializeMessages(nextThread),
    updatedAt: stableUpdatedAt,
  }

  // Skip the write (and the SYNC_EVENT it dispatches) when nothing meaningful
  // changed. Opening an existing chat used to round-trip the same messages
  // through here, which fired SYNC_EVENT → every subscriber (Sidebar) re-read
  // localStorage → chatHistoryItems recomputed → AnimatedWordText sometimes
  // saw a slightly-different title and re-animated. No diff → no re-render.
  if (rawExisting && _recordsMatch(rawExisting, nextRecord)) return

  allThreads[threadId] = nextRecord
  saveAllThreads(allThreads)
}

// Shallow equality on the fields the sidebar cares about (agentId, title,
// pinned, updatedAt, messages JSON). Skipping messages-deep comparison would
// miss real edits; comparing full JSON is fine here because writes are
// infrequent and the strings are short.
function _recordsMatch(a, b) {
  if (!a || !b) return false
  if ((a.agentId || '') !== (b.agentId || '')) return false
  if ((a.title || '') !== (b.title || '')) return false
  if (!!a.pinned !== !!b.pinned) return false
  if ((a.updatedAt || '') !== (b.updatedAt || '')) return false
  if ((a.createdAt || '') !== (b.createdAt || '')) return false
  try {
    return JSON.stringify(a.messages) === JSON.stringify(b.messages)
  } catch {
    return false
  }
}

export function updateChatThreadMeta(threadId, patch = {}) {
  if (!canUseStorage()) return

  const allThreads = readAllChatThreads()
  const existing = allThreads[threadId]

  // First-turn title generation can complete before the first message write
  // lands in localStorage. Create a lightweight placeholder so metadata isn't
  // dropped; the subsequent writeChatThread call will merge real messages.
  const base = existing
    ? normalizeThreadRecord(threadId, existing)
    : normalizeThreadRecord(threadId, {
      agentId: threadId,
      messages: [],
      title: '',
      pinned: false,
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    })

  allThreads[threadId] = {
    ...base,
    ...(typeof patch.title === 'string' ? { title: patch.title } : {}),
    ...(typeof patch.pinned === 'boolean' ? { pinned: patch.pinned } : {}),
  }

  saveAllThreads(allThreads)
}

export function deleteChatThread(threadId) {
  if (!canUseStorage()) return

  const allThreads = readAllChatThreads()
  if (!allThreads[threadId]) return

  delete allThreads[threadId]
  saveAllThreads(allThreads)
}

export function subscribeChatHistory(onChange) {
  if (!canUseStorage()) return () => {}

  const callback = () => onChange()
  window.addEventListener(SYNC_EVENT, callback)
  window.addEventListener('storage', callback)

  return () => {
    window.removeEventListener(SYNC_EVENT, callback)
    window.removeEventListener('storage', callback)
  }
}
