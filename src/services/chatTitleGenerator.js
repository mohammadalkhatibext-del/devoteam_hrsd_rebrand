/**
 * chatTitleGenerator.js
 *
 * Plug-and-play title generation module.
 * Matches the exact decision tree used by ChatGPT, Claude, and Gemini:
 *
 *   0–500 chars  → call the backend LLM endpoint asynchronously
 *   >500 chars   → truncate to 6 words + "..." (skip LLM — pasted content)
 *   LLM fails   → 6-word truncation fallback
 *
 * Usage (fire-and-forget after the first AI reply):
 *
 *   import { triggerTitleGeneration } from '@/services/chatTitleGenerator'
 *
 *   // Inside your chat hook, after the first assistant message lands:
 *   triggerTitleGeneration(chatId, firstUserMessage, (title) => {
 *     updateChatThreadMeta(threadId, { title })
 *     // optionally re-render the sidebar
 *   })
 *
 * The title is locked after first generation — subsequent calls for the same
 * chatId are no-ops (the backend enforces this too).
 */

import { getStoredToken } from '@/context/AuthContext'

const BASE = '/api'

// ── Rule-based shortcuts (same as backend) ────────────────────────────────────

/**
 * Returns a title if the shortcut applies, otherwise null (→ use LLM).
 * @param {string} message
 * @returns {string|null}
 */
function ruleBasedTitle(message) {
  const stripped = message.trim()
  if (stripped.length <= 500) return null
  const words = stripped.split(/\s+/).filter(Boolean)
  return words.slice(0, 6).join(' ') + (words.length > 6 ? '...' : '')
}

/**
 * Truncation fallback used when the LLM call fails.
 * @param {string} message
 * @returns {string}
 */
function truncationFallback(message) {
  const words = message.trim().split(/\s+/)
  return words.slice(0, 6).join(' ') + (words.length > 6 ? '...' : '')
}

/**
 * Quality gate: keyboard-mash prompts ("jjs", "hmh") used to become sidebar
 * titles verbatim. Anything under 3 characters or without a single vowel-ish
 * character falls back to a dated generic title.
 * @param {string} title
 * @returns {string}
 */
function ensurePresentableTitle(title) {
  const value = String(title || '').trim()
  const isArabicText = /[؀-ۿ]/.test(value)
  const looksJunk =
    value.length < 3 ||
    // The vowel heuristic only makes sense for Latin script — Arabic writes
    // short vowels as diacritics, so a perfectly good Arabic title has none.
    (!isArabicText && value.length <= 5 && !/[aeiouAEIOU]/.test(value))
  if (!looksJunk) return value
  const isArabicUi = document.documentElement.lang === 'ar'
  const stamp = new Date().toLocaleDateString(
    isArabicUi ? 'ar-u-ca-gregory-nu-latn' : 'en-GB',
    { day: 'numeric', month: 'short' },
  )
  return isArabicUi ? `محادثة ${stamp}` : `Chat – ${stamp}`
}

// ── Backend LLM call ──────────────────────────────────────────────────────────

/**
 * Calls POST /api/chat-history/threads/{chatId}/title.
 * The backend applies the Cohere prompt, persists the result, and returns it.
 *
 * @param {string} chatId
 * @param {string} firstUserMessage
 * @param {string|null} precomputedTitle  Pass when a shortcut was applied.
 * @returns {Promise<string>}
 */
async function callBackendTitleApi(chatId, firstUserMessage, precomputedTitle = null) {
  const token = getStoredToken()
  if (!token) throw new Error('Not authenticated')

  const res = await fetch(
    `${BASE}/chat-history/threads/${encodeURIComponent(chatId)}/title`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        first_user_message: firstUserMessage,
        precomputed_title: precomputedTitle ?? null,
      }),
    },
  )

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? `HTTP ${res.status}`)
  }

  const data = await res.json()
  return data.title ?? truncationFallback(firstUserMessage)
}

// ── Set of chatIds already processed — ensures we never overwrite ─────────────
const _titledChats = new Set()

/**
 * Fire-and-forget title generation.
 *
 * Call this ONCE, after the first AI reply arrives. Subsequent calls for the
 * same chatId are silently ignored so the title is locked after first write.
 *
 * The `onTitle` callback receives the final title string and is responsible
 * for persisting it (e.g. via updateChatThreadMeta).
 *
 * @param {string}            chatId           Backend / localStorage thread ID.
 * @param {string}            firstUserMessage The first message the user sent.
 * @param {(title: string) => void} onTitle    Called with the generated title.
 */
export function triggerTitleGeneration(chatId, firstUserMessage, onTitle) {
  if (!chatId || !firstUserMessage) return
  if (_titledChats.has(chatId)) return  // already generated — never overwrite

  _titledChats.add(chatId)

    // Don't await — run entirely in the background so it never blocks the chat.
    ; (async () => {
      const stripped = firstUserMessage.trim()
      const shortcut = ruleBasedTitle(stripped)

      try {
        if (shortcut !== null) {
          // Short / long message: pass the precomputed title so the backend
          // skips the LLM and just persists it.
          const title = await callBackendTitleApi(chatId, stripped, shortcut)
          onTitle(ensurePresentableTitle(title))
        } else {
          // Normal message: let the backend fire the Cohere LLM call.
          const title = await callBackendTitleApi(chatId, stripped, null)
          onTitle(ensurePresentableTitle(title))
        }
      } catch {
        // LLM or network failure → apply client-side truncation fallback.
        const fallback = truncationFallback(stripped)
        onTitle(ensurePresentableTitle(fallback))
      }
    })()
}
