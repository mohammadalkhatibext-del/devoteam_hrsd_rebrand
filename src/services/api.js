/**
 * Devoteam AI Executive Office — API client
 *
 * Auth: the token is set by AuthContext on a successful POST /api/auth/login
 * and read here from localStorage. There is no longer a VITE_API_TOKEN env var
 * — every browser session uses the JWT minted for the user that just logged in,
 * which is what makes per-user data isolation work.
 *
 * Vite proxy strips /api prefix and forwards to http://localhost:8000
 */

import { getStoredToken } from '@/context/AuthContext'

const BASE = '/api'

function normalizeErrorDetail(detail, status) {
  const fallback = `HTTP ${status}`
  if (!detail) return fallback
  if (typeof detail === 'string') return detail
  if (typeof detail === 'object') {
    if (typeof detail.detail === 'string' && detail.detail.trim()) return detail.detail
    if (typeof detail.message === 'string' && detail.message.trim()) return detail.message
    if (typeof detail.error === 'string' && detail.error.trim()) return detail.error
  }
  return fallback
}

// Current UI language. api.js is a plain module (no React context), so we read
// the same localStorage key LanguageContext writes. Default 'ar' matches the
// LanguageProvider default so error copy is Arabic until the user opts into EN.
function currentLang() {
  try {
    // Must mirror LanguageProvider's default exactly — English unless Arabic
    // was explicitly chosen. Defaulting to 'ar' here (as this did pre-rebrand)
    // would send lang=ar to the backend for a first-time English user whose
    // UI is rendering in English.
    if (typeof window === 'undefined') return 'en'
    return window.localStorage.getItem('dvt_language') === 'ar' ? 'ar' : 'en'
  } catch {
    return 'en'
  }
}

// URL path → user-visible service name. Used to surface a clear "X service is
// currently unavailable" message when a specific backend is unreachable or
// returns 5xx, instead of a generic "server problem". Order matters — the
// first matching pattern wins, so list more specific routes first.
const SERVICE_ROUTES = [
  { match: /\/my-agents\b/,              en: 'My Agents service',  ar: 'خدمة وكلائي' },
  { match: /\/rag-assistant\b/,          en: 'Consultation Agent', ar: 'وكيل الاستشارات' },
  { match: /\/orchestrator\b/,           en: 'AI Assistant',       ar: 'المساعد الذكي' },
  { match: /\/schedulingagent\b/,        en: 'AI Scheduler',       ar: 'وكيل الجدولة' },
  { match: /\/tasks-?manager\b|\/tasks\b/, en: 'Tasks Manager',    ar: 'مدير المهام' },
  { match: /\/auth\b/,                   en: 'sign-in service',    ar: 'خدمة تسجيل الدخول' },
]

export function serviceNameFromUrl(url, lang = currentLang()) {
  if (!url) return null
  for (const { match, en, ar } of SERVICE_ROUTES) {
    if (match.test(url)) return lang === 'ar' ? ar : en
  }
  return null
}

function serviceDownMessage(serviceName, lang = currentLang()) {
  if (lang === 'ar') {
    const who = serviceName || 'الخدمة المطلوبة'
    return `${who} غير متاح حالياً. يرجى المحاولة مرة أخرى بعد قليل، وإذا استمرت المشكلة فيرجى التواصل مع قسم تقنية المعلومات.`
  }
  const who = serviceName || 'requested service'
  return `The ${who} is currently unavailable. Please try again shortly. If the problem persists, contact the IT department.`
}

function networkUnreachableMessage(serviceName, lang = currentLang()) {
  if (lang === 'ar') {
    const who = serviceName || 'الخادم'
    return `تعذّر الوصول إلى ${who}. يرجى التحقق من اتصالك، وإذا استمرت المشكلة فيرجى التواصل مع قسم تقنية المعلومات.`
  }
  const who = serviceName ? `the ${serviceName}` : 'the server'
  return `Cannot reach ${who}. Please check your connection. If the problem persists, contact the IT department.`
}

// Mid-stream SSE {"error"} frames (and read failures) can carry raw backend
// text — vendor names, stack traces, missing-key messages, Python exceptions.
// None of that should ever reach a user. Anything that looks technical (or is
// suspiciously long) collapses into the localized "service unavailable" copy,
// named for the affected service. Already-clean text (e.g. a short validation
// message) passes through unchanged.
const TECHNICAL_ERROR_RE =
  /cohere|embed|api[_\s-]?key|nonetype|traceback|status_code|<html|exception|stack:|subscriptable|runtimeerror|keyerror|oracle|ora-\d|httpx|illegal header|header value|\bbearer\b|authorization|\bnull\b|\bundefined\b|object is not/i

function friendlyStreamError(raw, url, lang = currentLang()) {
  const text = (typeof raw === 'string' ? raw : '').trim()
  if (!text || text.length > 200 || TECHNICAL_ERROR_RE.test(text)) {
    return serviceDownMessage(serviceNameFromUrl(url, lang), lang)
  }
  return text
}

function buildFriendlyMessage(status, detail, url) {
  const lang = currentLang()
  const ar = lang === 'ar'
  const raw = normalizeErrorDetail(detail, status)
  if (status === 401) return ar ? 'انتهت جلستك. يرجى تسجيل الدخول مرة أخرى.' : 'Your session expired. Please sign in again.'
  if (status === 403) return ar ? 'ليس لديك صلاحية لتنفيذ هذا الإجراء.' : 'You do not have permission to perform this action.'
  if (status === 404) return ar ? 'العنصر المطلوب غير موجود.' : 'The requested item was not found.'
  if (status === 413) return ar ? 'حجم الملف كبير جداً. جرّب ملفاً أصغر.' : 'The file is too large. Try a smaller file.'
  if (status === 422) return raw
  // 5xx — backend is broken/unreachable. Name the specific service so the
  // user (and IT) knows which subsystem is affected.
  if (status >= 500) return serviceDownMessage(serviceNameFromUrl(url, lang), lang)
  return raw
}

function createApiError(res, detail) {
  const message = buildFriendlyMessage(res.status, detail, res.url)
  const error = new Error(message)
  error.status = res.status
  error.detail = detail
  error.userMessage = message
  error.serviceName = serviceNameFromUrl(res.url)
  return error
}

// Builds a friendly error string for SSE/streaming endpoints whose call sites
// don't go through createApiError. Use this in catch blocks of fetch(...) for
// streaming routes so the error bubble still names the affected service.
export function streamServiceErrorMessage(url, kind /* 'network' | number */) {
  const lang = currentLang()
  const service = serviceNameFromUrl(url, lang)
  if (kind === 'network') return networkUnreachableMessage(service, lang)
  // Recognised by status, not by sniffing the body: a 429 body varies by
  // provider and the quota case must never fall through to the generic card
  // (BUG-C07). localizeError maps this marker to the "limit reached" copy.
  if (kind === 429) return 'rate_limit'
  if (typeof kind === 'number' && kind >= 500) return serviceDownMessage(service, lang)
  return null
}

export function getApiErrorMessage(error, fallback) {
  const lang = currentLang()
  const fb = fallback || (lang === 'ar' ? 'حدث خطأ ما. يرجى المحاولة مرة أخرى.' : 'Something went wrong. Please try again.')
  if (!error) return fb
  if (typeof error === 'string') return error
  const message = error.userMessage || error.message || fb
  if (/failed to fetch|networkerror/i.test(message) || error.name === 'TypeError') {
    return networkUnreachableMessage(error.serviceName, lang)
  }
  return message
}

// ── Auth token ────────────────────────────────────────────────────────────────

function getToken() {
  const token = getStoredToken()
  if (!token) {
    // Surface a clear error rather than sending an empty Bearer header that
    // would just produce a confusing 401 from the backend.
    throw new Error(currentLang() === 'ar'
      ? 'لم تسجّل الدخول. يرجى تسجيل الدخول للمتابعة.'
      : 'Not signed in. Please log in to continue.')
  }
  return token
}

function authHeaders(extra = {}) {
  return { Authorization: `Bearer ${getToken()}`, ...extra }
}

async function handleResponse(res) {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw createApiError(res, err)
  }
  if (res.status === 204 || res.status === 205) return null
  return res.json()
}

// ── My Agents — CRUD ──────────────────────────────────────────────────────────

// Dedup: Sidebar and Agents page each mount useAgents() at the same time.
// Both end up here simultaneously — share one fetch instead of firing two.
let _listAgentsPromise = null

export async function listAgents() {
  if (_listAgentsPromise) return _listAgentsPromise
  _listAgentsPromise = fetch(`${BASE}/my-agents/`, { headers: authHeaders() })
    .then(handleResponse)
    .finally(() => { _listAgentsPromise = null })
  return _listAgentsPromise
}

export async function createAgent(name, description, systemPrompt) {
  const res = await fetch(`${BASE}/my-agents/`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ name, description, system_prompt: systemPrompt }),
  })
  return handleResponse(res)
}

export async function getAgent(agentId) {
  const res = await fetch(`${BASE}/my-agents/${agentId}`, {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

export async function updateAgent(agentId, { name, description, systemPrompt, learnedBehavior } = {}) {
  const body = {}
  if (name !== undefined) body.name = name
  if (description !== undefined) body.description = description
  if (systemPrompt !== undefined) body.system_prompt = systemPrompt
  if (learnedBehavior !== undefined) body.learned_behavior = learnedBehavior
  const res = await fetch(`${BASE}/my-agents/${agentId}`, {
    method: 'PATCH',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  })
  return handleResponse(res)
}

export async function deleteAgent(agentId) {
  const res = await fetch(`${BASE}/my-agents/${agentId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  return handleResponse(res)
}

// ── Shared SSE stream reader ──────────────────────────────────────────────────

/**
 * Reads an SSE stream from a ReadableStreamDefaultReader and dispatches events.
 * Each `data:` line is parsed as JSON and routed to the appropriate callback.
 *
 * @param {ReadableStreamDefaultReader} reader
 * @param {(token: string) => void}     onToken   — called for each {token} event
 * @param {(event: object) => void}     onDone    — called once for the {done} event (raw event object)
 * @param {(error: string) => void}     onError   — called for {error} events or read failures
 * @param {(status: string) => void}    [onStatus] — optional, called for {status} events
 */
// ── Client-side stall guards for streamed turns ──────────────────────────────
// A request that never settles used to lock the composer indefinitely: no
// timeout notice, no retry, no way back except a page reload. Two windows,
// because the failure modes are different — the server may never answer at
// all, or it may open the stream and then go quiet mid-generation.
const STREAM_CONNECT_TIMEOUT_MS = 30_000
const STREAM_IDLE_TIMEOUT_MS    = 30_000

/**
 * Wraps the caller's abort signal with stall timeouts.
 *
 * The returned signal aborts either when the caller aborts (Stop button) or
 * when a window elapses. `state.timedOut` tells the two apart afterwards — an
 * abort is a deliberate cancellation and must stay silent, a timeout must
 * surface an error the user can retry from.
 *
 * @param {AbortSignal} [callerSignal]
 */
function createStreamStallGuard(callerSignal) {
  const controller = new AbortController()
  const state = { timedOut: false }
  let timer = null

  const arm = (ms) => {
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => {
      state.timedOut = true
      controller.abort()
    }, ms)
  }

  const forwardAbort = () => controller.abort()
  if (callerSignal) {
    if (callerSignal.aborted) controller.abort()
    else callerSignal.addEventListener('abort', forwardAbort, { once: true })
  }

  arm(STREAM_CONNECT_TIMEOUT_MS)

  return {
    signal: controller.signal,
    state,
    // Called on every chunk read — the stream is alive, restart the clock.
    onActivity: () => arm(STREAM_IDLE_TIMEOUT_MS),
    cleanup: () => {
      if (timer) { clearTimeout(timer); timer = null }
      callerSignal?.removeEventListener?.('abort', forwardAbort)
    },
  }
}

// Canonical marker string; localizeError() maps it to the user-facing copy.
const STREAM_TIMEOUT_ERROR = 'The request timed out.'

async function _readSseStream(reader, onToken, onDone, onError, onStatus, url, onActivity) {
  const decoder = new TextDecoder()
  let buffer = ''
  // A well-behaved stream always ends on a `done` or `error` frame. If it
  // closes without either — a 200 whose body isn't valid SSE, a proxy that
  // truncates, a backend that dies mid-generation — nobody ever settles the
  // turn, and the caller is left with a blank bubble spinning forever.
  // Tracking this lets us fail the turn explicitly at EOF instead.
  let settled = false
  const settleDone  = (event) => { settled = true; onDone(event) }
  const settleError = (msg)   => { settled = true; onError(msg) }
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      // Any byte counts as liveness — resets the caller's idle timeout.
      onActivity?.()
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop()
      for (const line of lines) {
        if (!line.startsWith('data:')) continue
        const jsonStr = line.slice(5).trim()
        if (!jsonStr) continue
        try {
          const event = JSON.parse(jsonStr)
          if (event.token !== undefined) {
            onToken(event.token)
          } else if (event.status) {
            onStatus?.(event.status)
          } else if (event.done) {
            settleDone(event)
          } else if (event.error) {
            // Log the raw payload for debugging, show a clean localized message.
            if (typeof console !== 'undefined') console.error('[sse] backend error:', event.error)
            settleError(friendlyStreamError(event.error, url))
          }
        } catch {
          // ignore malformed SSE lines
        }
      }
    }
    if (!settled) {
      // Reached EOF with no terminal frame. "malformed" is the marker
      // localizeError() maps to "Could not process response. Please rephrase."
      if (typeof console !== 'undefined') {
        console.error('[sse] stream closed without a done/error frame:', url)
      }
      settleError('Stream ended without a complete reply (malformed response).')
    }
  } catch (err) {
    // A client-initiated abort (Stop button) surfaces here as an AbortError.
    // It's an intentional cancellation, not a failure — swallow it silently so
    // the hook keeps whatever partial text already streamed in.
    if (err?.name === 'AbortError') return
    settleError(friendlyStreamError(err.message, url))
  }
}

// ── My Agents — Chat (SSE streaming) ─────────────────────────────────────────

/**
 * Streams a chat response via SSE.
 * @param {string}   agentId
 * @param {string|null} chatId  — null to start a new conversation
 * @param {string}   message
 * @param {(token: string) => void}                    onToken
 * @param {({chat_id: string, message_id: string}) => void} onDone
 * @param {(error: string) => void}                    onError
 */
export async function streamAgentChat(agentId, chatId, message, onToken, onDone, onError, { signal } = {}) {
  const url = `${BASE}/my-agents/${agentId}/chat`
  let res
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ chat_id: chatId ?? null, message }),
      signal,
    })
  } catch (err) {
    // Aborted before the response arrived (Stop pressed early) — not a failure.
    if (err?.name === 'AbortError') return
    // Network failure before any response — server is unreachable.
    onError(streamServiceErrorMessage(url, 'network'))
    return
  }
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({ detail: res.statusText }))
    // 5xx → name the affected service; 4xx → fall back to backend's detail.
    const friendly = streamServiceErrorMessage(res.url, res.status)
    onError(friendly ?? errBody.detail ?? `HTTP ${res.status}`)
    return
  }
  await _readSseStream(
    res.body.getReader(),
    onToken,
    (event) => onDone({ chat_id: event.chat_id, message_id: event.message_id }),
    onError,
    undefined,
    url,
  )
}

// ── My Agents — Documents ─────────────────────────────────────────────────────

export async function uploadAgentDocument(agentId, file) {
  const form = new FormData()
  form.append('file', file)
  // No Content-Type header — let the browser set the multipart boundary
  const res = await fetch(`${BASE}/my-agents/${agentId}/documents`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  })
  return handleResponse(res)
}

export async function listAgentDocuments(agentId) {
  const res = await fetch(`${BASE}/my-agents/${agentId}/documents`, {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

export async function deleteAgentDocument(agentId, storagePath) {
  const res = await fetch(
    `${BASE}/my-agents/${agentId}/documents?storage_path=${encodeURIComponent(storagePath)}`,
    { method: 'DELETE', headers: authHeaders() }
  )
  return handleResponse(res)
}

export async function notifyAgentUpload(agentId, chatId, filename, documentId = null) {
  const res = await fetch(`${BASE}/my-agents/${agentId}/upload-event`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      chat_id: chatId,
      filename,
      ...(documentId ? { document_id: documentId } : {}),
    }),
  })
  return handleResponse(res)
}

// ── My Agents — Rating ────────────────────────────────────────────────────────

/**
 * Rates an agent conversation and streams the trainer's progress via SSE.
 * Resolves once the trainer is done (or errors), so callers can `await` it
 * directly — the spinner reflects the actual trainer run, not a polling guess.
 *
 * @param {string} agentId
 * @param {string} chatId
 * @param {'positive'|'negative'} rating
 * @param {string|null} feedback
 * @param {object} callbacks
 * @param {(status: string) => void} [callbacks.onStatus]   'rated' | 'training'
 * @param {({pending_behavior: string|null}) => void} [callbacks.onDone]
 * @param {(error: string) => void} [callbacks.onError]
 */
export async function rateAgentChat(agentId, chatId, rating, feedback = null, {
  onStatus, onDone, onError,
} = {}) {
  const url = `${BASE}/my-agents/${agentId}/chats/${chatId}/rate`
  let res
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ rating, feedback }),
    })
  } catch {
    onError?.(streamServiceErrorMessage(url, 'network'))
    return
  }
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({ detail: res.statusText }))
    const friendly = streamServiceErrorMessage(res.url, res.status)
    onError?.(friendly ?? errBody.detail ?? `HTTP ${res.status}`)
    return
  }
  await _readSseStream(
    res.body.getReader(),
    () => {},  // onToken — unused
    (event) => onDone?.({ pending_behavior: event.pending_behavior ?? null }),
    (msg) => onError?.(msg),
    (status) => onStatus?.(status),
    url,
  )
}

// ── My Agents — Behavior ──────────────────────────────────────────────────────

export async function confirmAgentBehavior(agentId, editedBehavior) {
  const res = await fetch(`${BASE}/my-agents/${agentId}/behavior/confirm`, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ behavior: editedBehavior ?? null }),
  })
  return handleResponse(res)
}

export async function rejectAgentBehavior(agentId) {
  const res = await fetch(`${BASE}/my-agents/${agentId}/behavior/reject`, {
    method: 'POST',
    headers: authHeaders(),
  })
  return handleResponse(res)
}

// ── RAG Assistant (Consultation Agent) ───────────────────────────────────────

export async function queryRagAssistant(question, topK = 20, chatId = null) {
  const res = await fetch(`${BASE}/rag-assistant/query`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ question, top_k: topK, chat_id: chatId ?? null }),
  })
  return handleResponse(res)
}

export async function uploadRagDocument(file, scope = 'public', { signal } = {}) {
  const form = new FormData()
  form.append('file', file)
  form.append('scope', scope)
  const res = await fetch(`${BASE}/rag-assistant/documents`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
    // Forwarded so the caller can abort the in-flight upload (e.g. user
    // clicks X on the upload modal mid-progress).
    signal,
  })
  return handleResponse(res)
}

export async function notifyRagUpload(chatId, filename, documentId = null) {
  const res = await fetch(`${BASE}/rag-assistant/upload-event`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      chat_id: chatId,
      filename,
      ...(documentId ? { document_id: documentId } : {}),
    }),
  })
  // 204 No Content — handleResponse returns null, which is fine
  return handleResponse(res)
}

export async function notifyAssistantUpload(chatId, filename, documentId = null) {
  const res = await fetch(`${BASE}/orchestrator/upload-event`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      chat_id: chatId,
      filename,
      ...(documentId ? { document_id: documentId } : {}),
    }),
  })
  return handleResponse(res)
}

export async function listRagDocuments() {
  const res = await fetch(`${BASE}/rag-assistant/documents`, {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

// My Documents (CMS) — bucketed listing for the sidebar modal.
// Returns { private: [...], minister: [...], public: [...] } where each entry
// is { filename, document_id, scope, is_owner, chunk_count, uploaded_at }.
export async function listMyDocuments() {
  const res = await fetch(`${BASE}/rag-assistant/my-documents`, {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

// Delete a document the caller uploaded. The backend removes both the vector
// chunks and the OCI object. Returns null on success (204), throws on 4xx/5xx.
export async function deleteRagDocument(documentId) {
  const qs = new URLSearchParams({ document_id: documentId }).toString()
  const res = await fetch(`${BASE}/rag-assistant/documents?${qs}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  return handleResponse(res)
}

// ── AI Scheduler ─────────────────────────────────────────────────────────────
// Note: /schedulingagent is proxied by Vite with no path rewrite, so we call it directly.

export async function sendSchedulerMessage(message, chatId = null) {
  const body = { message }
  if (chatId) body.chat_id = chatId
  const res = await fetch('/schedulingagent/api/chat', {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  })
  return handleResponse(res)
}

export async function listSchedulerConversations() {
  const res = await fetch('/schedulingagent/api/conversations', {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

export async function getSchedulerEvents(start = null, end = null) {
  const params = new URLSearchParams()
  if (start) params.set('start', start)
  if (end) params.set('end', end)
  const qs = params.toString() ? `?${params}` : ''
  const res = await fetch(`/schedulingagent/api/events${qs}`, {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

export async function createSchedulerEvent(summary, startTime, endTime, description = '', attendees = [], location = '') {
  const res = await fetch('/schedulingagent/calendar/events', {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ summary, start_time: startTime, end_time: endTime, description, attendees, location }),
  })
  return handleResponse(res)
}

export async function deleteSchedulerEvent(eventId) {
  const res = await fetch(`/schedulingagent/calendar/events/${eventId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  return handleResponse(res)
}

export async function updateSchedulerEvent(eventId, { summary, startTime, endTime, description, attendees, location } = {}) {
  const body = {}
  if (summary !== undefined) body.summary = summary
  if (startTime !== undefined) body.start_time = startTime
  if (endTime !== undefined) body.end_time = endTime
  if (description !== undefined) body.description = description
  if (attendees !== undefined) body.attendees = attendees
  if (location !== undefined) body.location = location
  const res = await fetch(`/schedulingagent/calendar/events/${eventId}`, {
    method: 'PATCH',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  })
  return handleResponse(res)
}

// ── Orchestrator (Home page) ──────────────────────────────────────────────────

/**
 * Send one turn to the orchestrator (non-streaming, kept for fallback).
 * The orchestrator classifies the intent and routes to the right agent.
 *
 * @param {string}   message   Current user message.
 * @param {string|null} chatId  Conversation ID (null for first turn, echo back after).
 * @param {Array}    history   Previous turns [{role:"user"|"assistant", content:str}].
 * @returns {{ reply, agent_used, chat_id, sources }}
 */
export async function sendOrchestratorMessage(message, chatId = null, history = [], attachments = []) {
  const res = await fetch(`${BASE}/orchestrator/chat`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ message, chat_id: chatId, history, attachments }),
  })
  return handleResponse(res)
}

/**
 * Extract text from a PDF/DOCX so it can be attached to the orchestrator chat
 * as in-chat context. The backend does NOT store the file — only returns text.
 *
 * @param {File} file
 * @returns {Promise<{filename: string, text: string, char_count: number}>}
 */
export async function extractOrchestratorAttachment(file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${BASE}/orchestrator/extract`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  })
  return handleResponse(res)
}

/**
 * Stream one turn through the orchestrator via SSE.
 *
 * The orchestrator classifies intent, routes to the right sub-agent, and
 * streams tokens as they arrive. Status events ("Classifying intent…" etc.)
 * are passed to onStatus so the UI can show progress while waiting.
 *
 * @param {string}   message
 * @param {string|null} chatId
 * @param {Array}    history
 * @param {(token: string) => void}                                    onToken
 * @param {({agent_used, chat_id, sources}) => void}                   onDone
 * @param {(error: string) => void}                                    onError
 * @param {(status: string) => void}                                   onStatus
 */
export async function streamOrchestratorMessage(
  message,
  chatId = null,
  history = [],
  attachments = [],
  onToken,
  onDone,
  onError,
  onStatus,
  { signal } = {},
) {
  const url = `${BASE}/orchestrator/chat/stream`
  const guard = createStreamStallGuard(signal)
  let res
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ message, chat_id: chatId, history, attachments }),
      signal: guard.signal,
    })
  } catch (err) {
    guard.cleanup()
    // Order matters: a stall aborts the request too, so check for it before
    // treating the AbortError as a user-initiated Stop.
    if (guard.state.timedOut) { onError(STREAM_TIMEOUT_ERROR); return }
    if (err?.name === 'AbortError') return
    onError(streamServiceErrorMessage(url, 'network'))
    return
  }
  if (!res.ok) {
    guard.cleanup()
    const errBody = await res.json().catch(() => ({ detail: res.statusText }))
    const friendly = streamServiceErrorMessage(res.url, res.status)
    onError(friendly ?? errBody.detail ?? `HTTP ${res.status}`)
    return
  }
  await _readSseStream(
    res.body.getReader(),
    onToken,
    (event) => onDone({
      agent_used:  event.agent_used,
      chat_id:     event.chat_id,
      sources:     event.sources ?? [],
      redirect_to: event.redirect_to ?? null,
    }),
    onError,
    onStatus,
    url,
    guard.onActivity,
  )
  guard.cleanup()
  // An idle stall surfaces inside the reader as an AbortError, which it
  // deliberately swallows (it cannot tell Stop from a stall). Report it here.
  if (guard.state.timedOut) onError(STREAM_TIMEOUT_ERROR)
}

/**
 * Stream one turn through the RAG Consultation Agent via SSE.
 *
 * @param {string}        question
 * @param {number}        topK
 * @param {string|null}   chatId
 * @param {string[]|null} filenames      File names from the thread's UI cards; restricts retrieval to those docs.
 * @param {string[]|null} newlyUploaded  Filenames flushed from the pending buffer at send time.
 * @param {(token: string) => void}                        onToken
 * @param {({chat_id: string, sources: Array}) => void}   onDone
 * @param {(error: string) => void}                        onError
 * @param {(status: string) => void}                       [onStatus]
 */
export async function streamRagAssistant(question, topK = 20, chatId = null, filenames = null, newlyUploaded = null, onToken, onDone, onError, onStatus, { signal } = {}) {
  const url = `${BASE}/rag-assistant/query/stream`
  let res
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        question,
        top_k: topK,
        chat_id: chatId ?? null,
        filenames: filenames?.length ? filenames : null,
        newly_uploaded: newlyUploaded?.length ? newlyUploaded : null,
      }),
      signal,
    })
  } catch (err) {
    if (err?.name === 'AbortError') return
    onError(streamServiceErrorMessage(url, 'network'))
    return
  }
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({ detail: res.statusText }))
    const friendly = streamServiceErrorMessage(res.url, res.status)
    onError(friendly ?? errBody.detail ?? `HTTP ${res.status}`)
    return
  }
  await _readSseStream(
    res.body.getReader(),
    onToken,
    (event) => onDone({ chat_id: event.chat_id, sources: event.sources ?? [] }),
    onError,
    onStatus,
    url,
  )
}

/**
 * Stream one turn through the scheduling agent via SSE.
 *
 * @param {string}      message
 * @param {string|null} chatId
 * @param {(token: string) => void}          onToken
 * @param {({chat_id: string}) => void}      onDone
 * @param {(error: string) => void}          onError
 * @param {(status: string) => void}         [onStatus]
 */
export async function streamSchedulerMessage(message, chatId = null, onToken, onDone, onError, onStatus, { signal } = {}) {
  const url = '/schedulingagent/api/chat/stream'
  let res
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ message, chat_id: chatId ?? null }),
      signal,
    })
  } catch (err) {
    if (err?.name === 'AbortError') return
    onError(streamServiceErrorMessage(url, 'network'))
    return
  }
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({ detail: res.statusText }))
    const friendly = streamServiceErrorMessage(res.url, res.status)
    onError(friendly ?? errBody.detail ?? `HTTP ${res.status}`)
    return
  }
  await _readSseStream(
    res.body.getReader(),
    onToken,
    (event) => onDone({ chat_id: event.chat_id, mutated: event.mutated ?? false }),
    onError,
    onStatus,
    url,
  )
}

// ── Chat history (DB-backed, per-user) ────────────────────────────────────────
//
// The backend now owns AI Assistant (orchestrator) chat history in the
// chat_history table, scoped by user_id from the JWT. Agents already write
// there too. Consultation + Scheduler threads remain in localStorage for now.

export async function listChatThreads() {
  const res = await fetch(`${BASE}/chat-history/threads`, { headers: authHeaders() })
  return handleResponse(res)
}

export async function getChatThread(chatId) {
  const res = await fetch(`${BASE}/chat-history/threads/${encodeURIComponent(chatId)}`, {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

/**
 * Persist a thread rename server-side.
 *
 * Renames used to be written to localStorage only, so the new title was invisible
 * on every other browser and device and disappeared with site data (BUG-N01).
 *
 * @param {string} chatId
 * @param {string} title
 * @returns {Promise<object|null>} the updated thread summary, or null when the
 *   thread has no backend rows yet (a local-only conversation — not an error).
 */
export async function renameChatThreadRemote(chatId, title) {
  const res = await fetch(`${BASE}/chat-history/threads/${encodeURIComponent(chatId)}`, {
    method: 'PATCH',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ title }),
  })
  // A thread that exists only in this browser has nothing to rename server-side.
  if (res.status === 404) return null
  return handleResponse(res)
}

export async function deleteChatThreadRemote(chatId) {
  const res = await fetch(`${BASE}/chat-history/threads/${encodeURIComponent(chatId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  // 204 No Content on success, 404 if not present (already gone — treat as ok).
  if (res.status === 204 || res.status === 404) return
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? `HTTP ${res.status}`)
  }
}

/**
 * Poll GET /chat-history/threads/{chatId} until the assistant turn lands
 * (or maxAttempts is reached). Used when a chat hook mounts on a thread
 * whose stream was cut off mid-generation: the backend's detached task
 * persists the assistant message asynchronously, so a single fetch can
 * return user-only and we have to wait for the row to appear.
 *
 * @param {string} chatId
 * @param {object} opts
 *   intervalMs    Poll interval in ms (default 2000).
 *   maxAttempts   Total poll attempts before giving up (default 45 ≈ 90s).
 *   onPoll        Called on every successful fetch (whether or not the
 *                 assistant message is present yet). Receives the detail.
 *   onAssistant   Called once when the assistant message arrives. Polling
 *                 stops automatically.
 *   onTimeout     Called after maxAttempts polls without success.
 *   onError       Called on a failed getChatThread (e.g. 404). Polling stops.
 *
 * @returns {() => void}  Cancel function — invoke from useEffect cleanup.
 */
export function pollChatThread(
  chatId,
  { intervalMs = 2000, maxAttempts = 45, onPoll, onAssistant, onTimeout, onError } = {},
) {
  let cancelled = false
  let attempts = 0
  let timer = null

  const tick = async () => {
    if (cancelled) return
    attempts += 1
    let detail
    try {
      detail = await getChatThread(chatId)
    } catch (err) {
      if (cancelled) return
      // 404 is expected for the brief window between the FE generating a
      // thread ID and the backend persisting the first row. Keep polling
      // until either the row appears or maxAttempts is reached.
      if (err?.status === 404) {
        if (attempts >= maxAttempts) {
          onTimeout?.()
          return
        }
        timer = setTimeout(tick, intervalMs)
        return
      }
      onError?.(err)
      return
    }
    if (cancelled) return
    onPoll?.(detail)
    const hasAssistant = detail?.messages?.some((m) => m.role === 'assistant')
    if (hasAssistant) {
      onAssistant?.(detail)
      return
    }
    if (attempts >= maxAttempts) {
      onTimeout?.()
      return
    }
    timer = setTimeout(tick, intervalMs)
  }

  tick()

  return () => {
    cancelled = true
    if (timer) clearTimeout(timer)
  }
}

// ── Legacy stubs — kept so non-Agents pages don't crash at import ─────────────

export async function sendChatMessage(_agentId, _messages) {
  throw new Error('sendChatMessage: not yet wired to backend')
}

export async function uploadDocument(_agentId, _file) {
  throw new Error('uploadDocument: use uploadAgentDocument for My Agents')
}

export async function listDocuments(_agentId) {
  throw new Error('listDocuments: use listAgentDocuments for My Agents')
}

export async function getCurrentUser() {
  const res = await fetch(`${BASE}/auth/me`, { headers: authHeaders() })
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`)
  }
  const data = await res.json()
  // Normalize to the shape the legacy callers expect.
  return {
    username:  data.sso_subject,
    full_name: data.display_name,
    role:      data.role,
  }
}

// ── Tasks (Oracle DB) ────────────────────────────────────────────────────────

export async function listTasks(start = null, end = null) {
  const params = new URLSearchParams()
  if (start) params.set('start', start)
  if (end)   params.set('end', end)
  const qs = params.toString() ? `?${params}` : ''
  const res = await fetch(`${BASE}/tasks${qs}`, { headers: authHeaders() })
  return handleResponse(res)
}

export async function createTask(task) {
  const res = await fetch(`${BASE}/tasks`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(task),
  })
  return handleResponse(res)
}

export async function updateTask(taskId, updates) {
  const res = await fetch(`${BASE}/tasks/${taskId}`, {
    method: 'PATCH',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(updates),
  })
  return handleResponse(res)
}

export async function updateTaskStatus(taskId, status) {
  const res = await fetch(`${BASE}/tasks/${taskId}/status`, {
    method: 'PATCH',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ status }),
  })
  return handleResponse(res)
}

export async function deleteTask(taskId) {
  const res = await fetch(`${BASE}/tasks/${taskId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  return handleResponse(res)
}

// ── Tasks Manager Agent ────────────────────────────────────────────────────

export async function sendTaskManagerMessage(message, chatId = null) {
  const res = await fetch('/tasks-manager/api/chat', {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ message, chat_id: chatId }),
  })
  return handleResponse(res)
}

export async function listTaskManagerConversations() {
  const res = await fetch('/tasks-manager/api/conversations', {
    headers: authHeaders(),
  })
  return handleResponse(res)
}

export async function streamTaskManagerMessage(message, chatId, onToken, onDone, onError, onStatus, { signal } = {}) {
  const url = '/tasks-manager/api/chat/stream'
  let res
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ message, chat_id: chatId }),
      signal,
    })
  } catch (err) {
    if (err?.name === 'AbortError') return
    onError(streamServiceErrorMessage(url, 'network'))
    return
  }
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({ detail: res.statusText }))
    const friendly = streamServiceErrorMessage(res.url, res.status)
    onError(friendly ?? errBody.detail ?? `HTTP ${res.status}`)
    return
  }
  await _readSseStream(res.body.getReader(), onToken, onDone, onError, onStatus, url)
}
