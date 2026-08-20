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
  //
  // `agentId` MUST come from the caller. It used to default to the threadId,
  // which meant renaming or pinning a thread that existed only in the backend
  // wrote a record whose agentId was a thread id. The sidebar buckets rows into
  // workspace modes by agentId, so the row matched no mode and vanished from
  // every list — the rename read as a delete (BUG-N02). With no agentId to hand,
  // leaving it blank is the safe failure: an unbucketed record is recoverable on
  // the next backend sync, a wrong one is not.
  const base = existing
    ? normalizeThreadRecord(threadId, existing)
    : {
      agentId: '',
      messages: [],
      title: '',
      pinned: false,
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    }

  allThreads[threadId] = {
    ...base,
    ...(typeof patch.agentId === 'string' && patch.agentId ? { agentId: patch.agentId } : {}),
    ...(typeof patch.title === 'string' ? { title: patch.title } : {}),
    ...(typeof patch.pinned === 'boolean' ? { pinned: patch.pinned } : {}),
  }

  saveAllThreads(allThreads)
}

/**
 * Fill in title/agentId for threads the backend knows about but localStorage
 * does not — without touching anything already stored locally.
 *
 * Opening a backend-only conversation used to destroy its generated title: the
 * chat hook's writeChatThread created the first local record, that record had
 * no title, and the sidebar fell back to rendering the raw first user message
 * (BUG-N04). Seeding from the thread list before any hook writes means the
 * title is already there for writeChatThread to preserve.
 *
 * Only ever adds; a locally-set title (a user rename) always wins. Batched into
 * a single write because this runs over the caller's whole thread list.
 *
 * @param {Array<{chat_id: string, title?: string, agentId?: string}>} threads
 * @returns {number} how many records were touched
 */
export function seedBackendThreadMeta(threads) {
  if (!canUseStorage() || !Array.isArray(threads) || threads.length === 0) return 0

  const allThreads = readAllChatThreads()
  let touched = 0

  for (const thread of threads) {
    const threadId = thread?.chat_id
    if (!threadId) continue

    const existing = allThreads[threadId]
    const base = existing ? normalizeThreadRecord(threadId, existing) : null

    const needsTitle = thread.title && !base?.title
    const needsAgentId = thread.agentId && !base?.agentId

    // A thread the backend knows about with nothing stored locally still needs a
    // record, even when there is no title or agent to fill in — otherwise it is
    // invisible on a fresh profile.
    if (base && !needsTitle && !needsAgentId) continue
    if (!base && !thread.title && !thread.agentId && !thread.messageCount) continue

    allThreads[threadId] = base
      ? {
        ...base,
        ...(needsTitle ? { title: thread.title } : {}),
        ...(needsAgentId ? { agentId: thread.agentId } : {}),
      }
      : newSeededRecord(thread)
    touched += 1
  }

  if (touched) saveAllThreads(allThreads)
  return touched
}

/**
 * A record for a thread that exists only on the server.
 *
 * Two details are load-bearing, and getting either wrong hides the thread or
 * scrambles the sidebar:
 *
 * 1. A placeholder message. The sidebar drops any thread whose visible message
 *    list is empty, so a record with `messages: []` renders nowhere — on a
 *    cleared profile that meant a full backend history displaying as no history
 *    at all (BUG-N14). The placeholder is replaced by the real messages the
 *    moment the conversation is opened.
 * 2. Timestamps derived from last_message_at, never `now`. The sidebar orders by
 *    updatedAt and re-syncs on every navigation, so a `now` fallback would
 *    re-stamp the record and jump the thread to the top on each visit.
 */
function newSeededRecord(thread) {
  const ts = thread.lastMessageAt || '1970-01-01T00:00:00.000Z'
  const title = thread.title || ''
  return {
    agentId: thread.agentId || '',
    title,
    pinned: false,
    createdAt: ts,
    updatedAt: ts,
    messages: [{
      id: `backend_${thread.chat_id}`,
      role: 'user',
      content: title || '(conversation)',
      timestamp: ts,
    }],
  }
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
