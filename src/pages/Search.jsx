import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import { readAllChatThreads, readDeletedTombstones, subscribeChatHistory } from '@/services/chatHistory'
import { listChatThreads } from '@/services/api'
import styles from '@/app/search/page.module.css'

function agentIdFromBackend(thread) {
  if (thread.agent_type === 'agent' && thread.agent_id) return String(thread.agent_id)
  if (thread.agent_type === 'rag') return 'consultation'
  if (thread.agent_type === 'scheduler') return 'scheduler'
  if (thread.agent_type === 'task-manager') return 'task-manager'
  return 'assistant'
}

function backendSummaryToThreadRecord(thread) {
  const ts = thread.last_message_at || new Date().toISOString()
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

export default function SearchPage() {
  const { strings, isArabic } = useLanguage()
  const [chatThreads, setChatThreads] = useState(() => readAllChatThreads())
  const [query, setQuery] = useState('')
  const searchTerm = useMemo(() => query.replace(/\s+/g, ' ').trim(), [query])
  const hasSearch = searchTerm.length > 0

  useEffect(() => {
    return subscribeChatHistory(() => {
      setChatThreads((prev) => {
        const fromStorage = readAllChatThreads()
        // Preserve backend-only entries that aren't in localStorage so a
        // storage sync event doesn't wipe them from the search recents.
        const next = { ...fromStorage }
        for (const [id, record] of Object.entries(prev)) {
          if (!next[id]) next[id] = record
        }
        return next
      })
    })
  }, [])

  // Merge backend-owned chat threads into the local view so the search page
  // reflects the same recents the sidebar shows — without this, users whose
  // chats live only in the DB see an empty list.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const remote = await listChatThreads()
        if (cancelled || !Array.isArray(remote)) return
        const tombstones = readDeletedTombstones()
        setChatThreads((prev) => {
          const next = { ...prev }
          for (const thread of remote) {
            if (!thread?.chat_id || tombstones.has(thread.chat_id)) continue
            if (!next[thread.chat_id]) {
              next[thread.chat_id] = backendSummaryToThreadRecord(thread)
            } else if (!next[thread.chat_id].title && thread.title) {
              next[thread.chat_id] = { ...next[thread.chat_id], title: thread.title }
            }
          }
          return next
        })
      } catch {
        // Unauthenticated or backend down — keep the localStorage-only view.
      }
    })()
    return () => { cancelled = true }
  }, [])

  const recentEntries = useMemo(
    () => buildSearchEntries(chatThreads, strings.sidebarUntitledChat),
    [chatThreads, strings.sidebarUntitledChat],
  )

  const filteredEntries = useMemo(() => {
    if (!hasSearch) return recentEntries
    const normalizedQuery = searchTerm.toLocaleLowerCase()
    return recentEntries.filter((entry) => entry.searchable.includes(normalizedQuery))
  }, [hasSearch, recentEntries, searchTerm])

  const resultSummary = useMemo(() => {
    if (!hasSearch) return ''
    const count = filteredEntries.length
    // Localised plural via Intl.PluralRules. Arabic has six categories
    // (zero/one/two/few/many/other); English has two (one/other).
    const locale = isArabic ? 'ar' : 'en'
    const pr = new Intl.PluralRules(locale)
    const nouns = isArabic
      ? { zero: 'نتائج', one: 'نتيجة', two: 'نتيجتان', few: 'نتائج', many: 'نتيجة', other: 'نتيجة' }
      : { one: 'result', other: 'results' }
    const noun = nouns[pr.select(count)] ?? nouns.other
    return isArabic
      ? `${count} ${noun} لـ '${searchTerm}'`
      : `${count} ${noun} for '${searchTerm}'`
  }, [filteredEntries.length, hasSearch, isArabic, searchTerm])

  return (
    <div className={styles.page} dir={isArabic ? 'rtl' : 'ltr'}>
      <div className={styles.card}>
      <div className={styles.panel}>
        {/* Header row — page identity on the leading edge, brand mark on
            the trailing edge (mirrors automatically for RTL). */}
        <div className={styles.searchHeader}>
          <h1 className={styles.title}>{strings.searchPageTitle}</h1>
          <Link
            to="/assistant"
            className={styles.brandLogoLink}
            aria-label={strings.navAssistant ?? strings.brandName}
            title={strings.navAssistant ?? strings.brandName}
          >
            <img
              src="/images/logo/devoteam-primary.svg"
              alt={strings.brandName}
              width={1118}
              height={330}
              fetchPriority="high"
              decoding="async"
              draggable={false}
              className={styles.brandLogo}
            />
          </Link>
        </div>

        <label className={styles.searchWrap}>
          <span className="sr-only">{strings.searchPageTitle}</span>
          <i className="fas fa-magnifying-glass" aria-hidden="true" />
          <input
            className={styles.searchInput}
            type="search"
            name="q"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={strings.searchPageInputPlaceholder}
            autoComplete="off"
            spellCheck={false}
            aria-label={strings.searchPageTitle}
          />
        </label>

        <div className={styles.resultsMeta} aria-live="polite">
          {hasSearch ? resultSummary : null}
        </div>

        <div className={styles.recentTitle}>{strings.searchRecentTitle}</div>
        <div className={styles.resultsBox}>
          {filteredEntries.length > 0 ? (
            <div className={styles.resultsList}>
              {filteredEntries.map((entry, index) => (
                <Link
                  key={entry.threadId}
                  to={agentRoute(entry.agentId, entry.threadId)}
                  className={styles.resultRow}
                  style={{ '--entry-index': index }}
                >
                  <span className={styles.resultIcon} aria-hidden="true">
                    <i className="fas fa-comment-dots" />
                  </span>
                  <span
                    className={`${styles.resultTitle} ${hasSearch ? styles.resultTitleStrong : ''}`}
                    dir="auto"
                  >
                    {highlightText(entry.title, searchTerm, styles.matchHighlight)}
                  </span>
                  <span className={styles.resultDate}>{formatListDate(entry.updatedAt, strings.calLocale)}</span>
                </Link>
              ))}
            </div>
          ) : (
            <p className={styles.emptyText}>
              {hasSearch ? (isArabic ? 'لا توجد محادثات مطابقة.' : 'No matching chats found.') : strings.searchEmpty}
            </p>
          )}
        </div>
      </div>
      </div>
    </div>
  )
}

function buildSearchEntries(chatThreads, fallbackTitle) {
  return Object.entries(chatThreads)
    .map(([threadId, threadData]) => {
      const messages = Array.isArray(threadData?.messages) ? threadData.messages : []
      const visible = messages.filter((message) => {
        if (message?.id === 'welcome') return false
        if (typeof message?.content !== 'string') return false
        return message.content.trim().length > 0
      })

      if (visible.length === 0) return null

      const firstUserMessage = visible.find((message) => message.role === 'user')
      const customTitle = String(threadData?.title || '').trim()
      const derivedTitle =
        customTitle ||
        String(firstUserMessage?.content || '').trim() ||
        String(visible[0]?.content || '').trim() ||
        fallbackTitle

      const updatedAt = toTimestamp(
        threadData?.updatedAt ||
          visible[visible.length - 1]?.timestamp ||
          threadData?.createdAt,
      )

      return {
        threadId,
        agentId: threadData?.agentId ?? threadId,
        title: shorten(derivedTitle),
        searchable: [derivedTitle, ...visible.map((message) => String(message.content || ''))]
          .join('\n')
          .toLocaleLowerCase(),
        updatedAt,
      }
    })
    .filter(Boolean)
    .sort((a, b) => b.updatedAt - a.updatedAt)
}

function toTimestamp(value) {
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? 0 : parsed.getTime()
}

function shorten(text, max = 110) {
  const value = String(text || '').replace(/\s+/g, ' ').trim()
  if (!value) return ''
  return value.length > max ? `${value.slice(0, max - 1)}...` : value
}

function formatListDate(timestamp, locale = 'en-GB') {
  if (!timestamp) return ''
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return ''

  const formatter = new Intl.DateTimeFormat(locale, {
    day: 'numeric',
    month: 'short',
  })
  const parts = formatter.formatToParts(date)
  const day = parts.find((part) => part.type === 'day')?.value ?? ''
  const month = parts.find((part) => part.type === 'month')?.value ?? ''
  return [day, month].filter(Boolean).join(' ')
}

function highlightText(text, query, className) {
  if (!query) return text

  const safeQuery = escapeRegExp(query)
  if (!safeQuery) return text

  const segments = String(text).split(new RegExp(`(${safeQuery})`, 'ig'))
  if (segments.length === 1) return text

  return segments.map((part, index) => {
    if (index % 2 === 1) {
      return (
        <strong key={index} className={className}>
          {part}
        </strong>
      )
    }
    return <span key={index}>{part}</span>
  })
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function agentRoute(agentId, threadId) {
  // `/` redirects via <Navigate replace> which drops the query string, so the
  // assistant route must be linked explicitly. Sidebar uses the same mapping.
  if (agentId === 'assistant') return `/assistant?thread=${threadId}`
  if (agentId === 'scheduler') return `/calendar?thread=${threadId}`
  if (agentId === 'task-manager') return `/tasks?thread=${threadId}`
  if (agentId === 'consultation') return `/consultation-agent?thread=${threadId}`
  return `/agents?chat=${encodeURIComponent(agentId)}&thread=${threadId}`
}
