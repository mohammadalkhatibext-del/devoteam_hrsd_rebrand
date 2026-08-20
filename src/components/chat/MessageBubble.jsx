import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { useLanguage } from '@/context/LanguageContext'
import styles from './MessageBubble.module.css'

// Map orchestrator redirect targets → in-app routes.
const REDIRECT_ROUTES = {
  rag:       '/consultation-agent',
  scheduler: '/calendar',
  tasks:     '/tasks',
}

const REDIRECT_LABELS = {
  rag: {
    en: 'Open Consultation Agent',
    ar: 'فتح وكيل الاستشارات',
    icon: 'fa-book-open',
  },
  scheduler: {
    en: 'Open Scheduler',
    ar: 'فتح وكيل الجدولة',
    icon: 'fa-calendar-days',
  },
  tasks: {
    en: 'Open My Tasks',
    ar: 'فتح المهام',
    icon: 'fa-list-check',
  },
}

if (marked?.setOptions) {
  marked.setOptions({ breaks: true, gfm: true })
}

// Defense-in-depth XSS hardening for AI-generated markdown:
// - USE_PROFILES.html keeps the safe HTML element set (already excludes <script>).
// - FORCE_BODY normalizes parsing so stray <style>/<head>-context tags can't
//   slip through fragment parsing quirks.
// - FORBID_TAGS / FORBID_ATTR explicitly drop active-content vectors and inline
//   style/event handlers that the HTML profile would otherwise allow.
// - ALLOW_DATA_ATTR off — we never read data-* off rendered output.
const SANITIZE_CONFIG = {
  USE_PROFILES: { html: true },
  FORCE_BODY: true,
  FORBID_TAGS: ['style', 'iframe', 'object', 'embed', 'form', 'input', 'meta', 'link'],
  FORBID_ATTR: ['style', 'onerror', 'onload', 'onclick', 'onmouseover', 'onfocus', 'onblur'],
  ALLOW_DATA_ATTR: false,
}

function renderMarkdown(text) {
  try {
    const raw = marked.parse(text)
    return DOMPurify.sanitize(String(raw), SANITIZE_CONFIG)
  } catch {
    return text
  }
}

function looksLikeMarkdown(text) {
  const value = String(text || '')
  return /(^|\n)\s{0,3}(#{1,6}|[-*+] |\d+\. )|\*\*|__|`{1,3}|\n-{3,}\n|\n>{1,}/.test(value)
}

function detectTextDirection(text) {
  const value = String(text || '')
  const arabicCount = (value.match(/[\u0600-\u06FF\u0750-\u08FF]/g) || []).length
  const latinCount = (value.match(/[A-Za-z]/g) || []).length

  if (arabicCount === 0 && latinCount === 0) return 'auto'
  return arabicCount > latinCount ? 'rtl' : 'ltr'
}

function getFileIcon(fileName) {
  const ext = (fileName || '').split('.').pop().toLowerCase()
  if (ext === 'pdf') return 'fa-file-pdf'
  if (ext === 'docx' || ext === 'doc') return 'fa-file-word'
  return 'fa-file-lines'
}

// Localised "N sources" using Intl.PluralRules. English has 2 plural forms
// (one/other); Arabic has six (zero/one/two/few/many/other). Keep the noun
// table inline — the bubble is a leaf and the language flag is already here.
const PLURAL_SOURCES = {
  en: { one: 'source', other: 'sources' },
  ar: { zero: 'مصادر', one: 'مصدر', two: 'مصدران', few: 'مصادر', many: 'مصدراً', other: 'مصدر' },
}

function formatSourcesCount(count, isArabic) {
  const locale = isArabic ? 'ar' : 'en'
  const pr = new Intl.PluralRules(locale)
  const dict = PLURAL_SOURCES[locale]
  const noun = dict[pr.select(count)] ?? dict.other
  return `${count} ${noun}`
}

function stripCitationMarkers(text) {
  // \d covers ASCII digits; \u0660-\u0669 covers Arabic-Indic digits (١٢٣…)
  // [,،] covers ASCII comma and Arabic comma ،
  // First pass: strip complete markers e.g. [1], [1, 2], [1، 3، 4]
  // Second pass: strip any trailing partial marker at end of string, including
  //   a lone [ (arrives before the digit token), [1, [1،, [1، 3, etc.
  //   The digit group is optional so a bare [ at end is also caught.
  return String(text || '')
    .replace(
      /\s*\[(?:\d|[\u0660-\u0669])+(?:[,،\s]+(?:\d|[\u0660-\u0669])+)*\]/g,
      '',
    )
    .replace(
      /\s*\[(?:(?:\d|[\u0660-\u0669])[,،\s\d\u0660-\u0669]*)?$/,
      '',
    )
}

// Below this, a retrieved chunk is a loose match and the card says so.
const WEAK_SOURCE_THRESHOLD = 0.6

function MessageBubble({
  message,
  shouldStream = false,
  onStreamComplete,
  onSpeak,
  onStopSpeaking,
  isSpeakingThis = false,
  onCitationClick,
  onRetry,
  canRetry = false,
}) {
  const { strings, isArabic } = useLanguage()
  const navigate = useNavigate()
  const [copied, setCopied]           = useState(false)
  const sources = message.sources ?? []
  const redirectTo = message.redirectTo ?? null
  const redirectMeta = redirectTo ? REDIRECT_LABELS[redirectTo] : null
  // The CTA belongs to the reply, not to the app chrome: an Arabic question
  // asked while the UI is in English gets an Arabic RTL answer, so the button
  // under it must read Arabic with a left-pointing arrow too. Falls back to the
  // UI language when the body has no strong script signal (dir 'auto').
  const [showSources, setShowSources] = useState(sources.length > 0)
  const isUser  = message.role === 'user'
  const isAgent = message.role === 'agent'
  const fullContent = String(message.content || '')
  const displayContent = isAgent ? stripCitationMarkers(fullContent) : fullContent
  const hasMarkdownSyntax = useMemo(() => looksLikeMarkdown(fullContent), [fullContent])
  const textDirection = useMemo(
    () => detectTextDirection(fullContent),
    [fullContent],
  )
  const redirectIsArabic = textDirection === 'rtl' || (textDirection === 'auto' && isArabic)
  const hasExplainability = isAgent && (sources.length > 0 || message.reasoning)

  // Localised "sent at" label revealed on hover (HH:MM). Falls back to empty
  // when the message carries no usable timestamp (e.g. legacy persisted rows).
  const timeLabel = useMemo(() => {
    const ts = message.timestamp ? new Date(message.timestamp) : null
    if (!ts || Number.isNaN(ts.getTime())) return ''
    try {
      // 12-hour clock with an AM/PM (ص/م in Arabic) marker so the label reads
      // as a time rather than a bare number.
      //
      // Locale comes from strings.calLocale, which is 'ar-u-ca-gregory-nu-latn'
      // — Gregorian calendar, Latin digits. A hardcoded 'ar-SA' here rendered
      // Arabic-Indic numerals ("٤:٠٨ م") while every other surface in the same
      // session showed Western digits (BUG-U11).
      return ts.toLocaleTimeString(strings.calLocale || (isArabic ? 'ar' : 'en-US'), {
        hour: 'numeric',
        minute: '2-digit',
        hour12: true,
      })
    } catch {
      return ''
    }
  }, [message.timestamp, isArabic, strings.calLocale])

  // ── Friendly error presentation ──────────────────────────────────
  // Hooks mark failures with a leading ⚠️. Raw backend payloads (headers,
  // status codes, vendor URLs) must never reach the user — show a calm,
  // localized card and keep the technical detail in the console.
  const isErrorMsg = isAgent && /^\s*⚠️/.test(fullContent)
  const looksTechnical =
    /status_code|headers:|Traceback|<html|Exception|stack:|\bat\s+\w+\.\w+/i.test(fullContent) ||
    fullContent.length > 280
  const errorBody = looksTechnical
    ? (strings.chatErrorBody ?? 'The service is temporarily unavailable. Please try again in a moment.')
    : fullContent.replace(/^\s*⚠️\s*(\*\*Error:\*\*\s*)?/, '')
  useEffect(() => {
    if (isErrorMsg && looksTechnical) {
      // Full payload for whoever is debugging; the user sees the calm version.
      console.error('[chat] backend error payload:', fullContent)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isErrorMsg, looksTechnical, message.id])

  // During SSE streaming the tokens arrive one-by-one from the server, which
  // already produces the "typing" visual. We simply render the latest content
  // directly — no client-side typewriter needed. The `isStreaming` flag is true
  // while `shouldStream` is active so we can show the blinking caret.
  const isStreaming = isAgent && shouldStream && !hasMarkdownSyntax && Boolean(displayContent)

  // Track whether this bubble was actively streaming so onStreamComplete only
  // fires on the streaming→done transition, not on initial mount.
  const wasStreamingRef = useRef(false)
  useEffect(() => {
    if (shouldStream) {
      wasStreamingRef.current = true
    } else if (wasStreamingRef.current) {
      wasStreamingRef.current = false
      if (typeof onStreamComplete === 'function') {
        onStreamComplete(message.id)
      }
    }
  }, [shouldStream, message.id, onStreamComplete])

  const handleCopy = () => {
    // User bubbles copy their raw text; agent bubbles copy the citation-stripped
    // display text so the clipboard never carries inline [1] markers.
    navigator.clipboard.writeText(isUser ? fullContent : displayContent)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const directionClass =
    textDirection === 'rtl'
      ? styles.contentRtl
      : textDirection === 'ltr'
        ? styles.contentLtr
        : styles.contentAuto

  // File-card messages are attached to user prompts as chips.
  if (message.role === 'file') return null

  return (
    <div className={`${styles.bubble} ${isUser ? styles.user : styles.agent}`}>
      <div className={styles.contentWrap}>
        {/* Message text */}
        <div className={`${styles.content} ${directionClass}`} dir={textDirection === 'auto' ? undefined : textDirection}>
          {isErrorMsg ? (
            <div className={styles.errorCard} role="alert" dir={isArabic ? 'rtl' : 'ltr'}>
              <i className={`fas fa-circle-exclamation ${styles.errorIcon}`} aria-hidden="true" />
              <div className={styles.errorText}>
                <strong>{strings.chatErrorTitle ?? "I couldn't complete that"}</strong>
                <p>{errorBody}</p>
                {looksTechnical && (
                  <span className={styles.errorMeta}>{strings.chatErrorDetails ?? ''}</span>
                )}
              </div>
            </div>
          ) : isAgent ? (
            isStreaming ? (
              <span className={styles.streamingText}>
                {displayContent}
                <span className={styles.streamCaret} />
              </span>
            ) : (
              <div
                className={styles.markdown}
                dangerouslySetInnerHTML={{ __html: renderMarkdown(displayContent) }}
              />
            )
          ) : (
            <span>{fullContent}</span>
          )}
        </div>

        {/* Redirect CTA — orchestrator declined and points the user at another agent */}
        {isAgent && redirectMeta && (
          <div className={styles.redirectRow} dir={redirectIsArabic ? 'rtl' : 'ltr'}>
            <button
              type="button"
              className={styles.redirectBtn}
              onClick={() => {
                const route = REDIRECT_ROUTES[redirectTo]
                if (route) navigate(route)
              }}
            >
              <i className={`fas ${redirectMeta.icon}`} />
              <span>{redirectIsArabic ? redirectMeta.ar : redirectMeta.en}</span>
              <i className={`fas ${redirectIsArabic ? 'fa-arrow-left' : 'fa-arrow-right'}`} />
            </button>
          </div>
        )}

        {/* File attachment chips — shown below sent user messages */}
        {isUser && message.attachedFiles && message.attachedFiles.length > 0 && (
          <div className={styles.fileChips}>
            {message.attachedFiles.map((f, i) => {
              const clickable = !!(onCitationClick && f.documentId)
              const ext = (f.fileName || '').split('.').pop().toLowerCase()
              const mimeType = ext === 'pdf'
                ? 'application/pdf'
                : 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
              return (
                <button
                  key={i}
                  type="button"
                  className={`${styles.fileChip} ${!clickable ? styles.fileChipStatic : ''}`}
                  onClick={clickable
                    ? () => onCitationClick({
                      documentId: f.documentId,
                      filename: f.fileName,
                      pageNumber: 1,
                      mimeType,
                    })
                    : undefined}
                  title={clickable ? `Open ${f.fileName}` : f.fileName}
                >
                  <i className={`fas ${getFileIcon(f.fileName)} ${styles.fileChipIcon}`} aria-hidden="true" />
                  <span className={styles.fileChipName}>{f.fileName}</span>
                  {clickable && <i className={`fas fa-arrow-up-right-from-square ${styles.fileChipOpen}`} />}
                </button>
              )
            })}
          </div>
        )}

        {/* Actions row — rendered for both user prompts and agent replies.
            Hidden until the bubble is hovered/focused (see .actions in CSS).
            Skipped while a reply is still streaming so controls don't flicker
            in before the text settles. */}
        {!shouldStream && (isUser || isAgent) && (
          <div className={`${styles.actions} ${isUser ? styles.actionsUser : ''}`}>
            {/* Copy — user prompts + non-error agent replies */}
            {(isUser || (isAgent && !isErrorMsg)) && (
              <button
                className={`${styles.actionBtn} ${copied ? styles.copied : ''}`}
                title={isUser ? strings.copyMessage : strings.copyResponse}
                onClick={handleCopy}
              >
                <i className={`fas ${copied ? 'fa-check' : 'fa-copy'}`} />
                {copied ? strings.copied : strings.copy}
              </button>
            )}

            {/* Retry — only the latest assistant reply (or a failed one). Re-runs
                the LLM on the preceding user turn and replaces this answer. */}
            {isAgent && canRetry && onRetry && (
              <button
                className={styles.actionBtn}
                title={strings.retry}
                onClick={() => onRetry()}
              >
                <i className="fas fa-rotate-right" />
                {strings.retry}
              </button>
            )}

            {/* TTS Speaker button */}
            {isAgent && !isErrorMsg && onSpeak && (
              <button
                className={`${styles.actionBtn} ${isSpeakingThis ? styles.speakingBtn : ''}`}
                title={isSpeakingThis ? strings.voiceStopSpeaking : strings.voiceSpeak}
                onClick={() => {
                  if (isSpeakingThis) {
                    onStopSpeaking?.()
                  } else {
                    onSpeak(displayContent, message.id)
                  }
                }}
                aria-label={isSpeakingThis ? strings.voiceStopSpeaking : strings.voiceSpeak}
              >
                {isSpeakingThis ? (
                  <>
                    <span className={styles.speakerWaves}>
                      <span /><span /><span />
                    </span>
                    {strings.voiceStopSpeaking}
                  </>
                ) : (
                  <>
                    <i className="fas fa-volume-up" aria-hidden="true" />
                    {strings.voiceSpeak}
                  </>
                )}
              </button>
            )}

            {hasExplainability && (
              <button
                className={styles.actionBtn}
                onClick={() => setShowSources(s => !s)}
              >
                <i className={`fas fa-${showSources ? 'chevron-up' : 'lightbulb'}`} />
                {sources.length > 0
                  ? formatSourcesCount(sources.length, isArabic)
                  : 'Reasoning'}
              </button>
            )}

            {/* Sent-time, revealed alongside the actions on hover. */}
            {timeLabel && (
              <span className={styles.timeTip} title={timeLabel}>{timeLabel}</span>
            )}
          </div>
        )}

        {/* Sources / Reasoning */}
        {showSources && (
          <div className={styles.sourcesPanel}>
            {sources.map((s, i) => {
              const clickable = !!(onCitationClick && s.documentId)
              const label = s.filename || s.source
              const metaParts = [
                s.uploadedBy ? `Uploaded by ${s.uploadedBy}` : null,
                s.uploadedAt || null,
              ].filter(Boolean)
              // Build range segments from pageLabel (e.g. "p42, p92-p95" → two bubbles).
              // Falls back to individual page numbers for callers that don't supply pageLabel.
              const pageSegments = (() => {
                if (s.pageLabel) {
                  return s.pageLabel.split(', ').map(part => {
                    const inner = part.startsWith('p') ? part.slice(1) : part
                    const firstPage = parseInt(inner.split('-')[0], 10)
                    return { label: part, firstPage }
                  }).filter(seg => Number.isFinite(seg.firstPage))
                }
                const pages = Array.isArray(s.pageNumbers) && s.pageNumbers.length > 0
                  ? Array.from(new Set(s.pageNumbers.filter(Number.isFinite))).sort((a, b) => a - b)
                  : (Number.isFinite(s.pageNumber) ? [s.pageNumber] : [])
                return pages.map(p => ({ label: `p${p}`, firstPage: p }))
              })()

              const openAt = (pageNumber) => {
                if (!clickable) return
                onCitationClick({ ...s, pageNumber })
              }

              return (
                <div
                  key={i}
                  className={`${styles.sourceRow} ${clickable ? styles.sourceRowClickable : ''}`}
                >
                  <button
                    type="button"
                    className={styles.sourceMain}
                    onClick={clickable ? () => openAt(pageSegments[0]?.firstPage ?? s.pageNumber) : undefined}
                    disabled={!clickable}
                    title={clickable ? `Open ${label} in viewer` : undefined}
                    aria-label={clickable ? `Open ${label} in document viewer` : undefined}
                  >
                    <i className="fas fa-file-lines" aria-hidden="true" />
                    <span className={styles.sourceTextCol}>
                      <span className={styles.sourceName}>{label}</span>
                      {metaParts.length > 0 && (
                        <span className={styles.sourceMeta}>{metaParts.join(' · ')}</span>
                      )}
                    </span>
                    {/* US-04 lists a confidence figure among the required citation
                        metadata. The API has always returned relevance_score; the
                        card just never rendered it (BUG-C05). Weak matches are
                        marked so a 47% source is not read with the same weight as
                        a 98% one. */}
                    {Number.isFinite(s.relevance_score) && (
                      <span
                        className={`${styles.sourceScore} ${s.relevance_score < WEAK_SOURCE_THRESHOLD ? styles.sourceScoreWeak : ''}`}
                        title={`${strings.sourceConfidence ?? 'Match confidence'}: ${(s.relevance_score * 100).toFixed(1)}%`}
                      >
                        {Math.round(s.relevance_score * 100)}%
                      </span>
                    )}
                  </button>

                  {pageSegments.length > 0 && (
                    <span className={styles.sourcePageList} role="group" aria-label="Cited pages">
                      {pageSegments.map(({ label: pageLabel, firstPage }) => (
                        <button
                          key={pageLabel}
                          type="button"
                          className={`${styles.sourcePageBadge} ${clickable ? styles.sourcePageBadgeClickable : ''}`}
                          onClick={clickable ? () => openAt(firstPage) : undefined}
                          disabled={!clickable}
                          title={clickable ? `Open ${pageLabel}` : pageLabel}
                          aria-label={clickable ? `Open ${pageLabel} of ${label}` : pageLabel}
                        >
                          {pageLabel}
                        </button>
                      ))}
                    </span>
                  )}

                  {clickable && (
                    <button
                      type="button"
                      className={styles.sourceOpenBtn}
                      onClick={() => openAt(pageSegments[0]?.firstPage ?? s.pageNumber)}
                      title={`Open ${label} in viewer`}
                      aria-label={`Open ${label}`}
                    >
                      <i className={`fas fa-arrow-up-right-from-square ${styles.sourceOpenIcon}`} />
                    </button>
                  )}
                </div>
              )
            })}
            {message.reasoning && (
              <div className={styles.reasoning}>
                <strong>Reasoning:</strong> {message.reasoning}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

// Memo so non-streaming bubbles aren't re-rendered on every token append to
// the currently-streaming bubble. The default shallow compare on `message` is
// enough — the streaming hook produces a new object only for the bubble whose
// content changed; siblings keep their object identity.
export default memo(MessageBubble)
