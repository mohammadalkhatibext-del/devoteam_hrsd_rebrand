import { useState, useEffect } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import styles from './AttachmentBar.module.css'

/**
 * AttachmentBar — the green "documents attached to this chat" strip that sits
 * directly above the composer. Lifted out of the AI Assistant page so the
 * Consultation Agent renders the exact same affordance when a source is added
 * to the chat (via upload or "add to chat"), instead of only surfacing it in
 * the side sources rail.
 *
 * Items are normalized by the caller into a shared shape so each agent can map
 * its own progress model onto one visual:
 *   { id, name, status: 'uploading' | 'done' | 'error', progress (0–100),
 *     errorMessage?, canOpen? }
 *
 * The latest item is the always-visible bar; earlier items collapse into an
 * expandable "+N" panel — identical to the assistant's behaviour.
 */
export default function AttachmentBar({ items = [], onRemove, onOpen }) {
  const { strings } = useLanguage()
  const [showPanel, setShowPanel] = useState(false)

  const latest = items[items.length - 1] || null
  const hasMore = items.length > 1

  // Collapse the overflow panel automatically once it would be empty.
  useEffect(() => {
    if (items.length <= 1 && showPanel) setShowPanel(false)
  }, [items.length, showPanel])

  if (!latest) return null

  const iconClass = (status) =>
    status === 'done' ? 'fa-circle-check' : status === 'error' ? 'fa-circle-xmark' : 'fa-spinner fa-spin'

  const fillClass = (status) =>
    status === 'done' ? styles.uploadBarFillDone : status === 'error' ? styles.uploadBarFillError : ''

  return (
    <div className={styles.uploadBarArea} role="status" aria-live="polite">
      {showPanel && hasMore && (
        <div className={styles.uploadPanel}>
          {items.slice(0, -1).reverse().map((item, index) => (
            <div
              key={item.id}
              className={styles.uploadPanelRow}
              style={{ '--entry-index': index }}
            >
              <i
                className={`fas ${iconClass(item.status)} ${styles.uploadPanelRowIcon} ${
                  item.status === 'done'
                    ? styles.uploadPanelRowIconDone
                    : item.status === 'error'
                      ? styles.uploadPanelRowIconError
                      : ''
                }`}
              />
              <div
                className={`${styles.uploadPanelRowName} ${item.canOpen ? styles.uploadRowClickable : ''}`}
                title={item.canOpen ? `${strings.myDocsView ?? 'Open'} ${item.name}` : item.name}
                role={item.canOpen ? 'button' : undefined}
                tabIndex={item.canOpen ? 0 : undefined}
                onClick={(e) => {
                  if (!item.canOpen) return
                  e.stopPropagation()
                  onOpen?.(item)
                }}
                onKeyDown={(e) => {
                  if (!item.canOpen) return
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onOpen?.(item)
                  }
                }}
              >
                <span className={styles.uploadPanelRowFilename}>{item.name}</span>
                {item.errorMessage && <span className={styles.uploadPanelRowErrorText}> — {item.errorMessage}</span>}
              </div>
              <button
                type="button"
                className={styles.uploadPanelRowRemove}
                aria-label={strings.sourcesRemove ?? 'Remove'}
                title={strings.sourcesRemove ?? 'Remove'}
                onClick={(e) => {
                  e.stopPropagation()
                  onRemove?.(item.id)
                }}
              >
                <i className="fas fa-xmark" aria-hidden="true" />
              </button>
              <div className={styles.uploadPanelRowTrack}>
                <div
                  className={`${styles.uploadBarFill} ${fillClass(item.status)}`}
                  style={{ width: `${item.progress}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}

      <button
        type="button"
        className={`${styles.uploadBar} ${hasMore ? styles.uploadBarClickable : ''} ${showPanel ? styles.uploadBarOpen : ''}`}
        onClick={() => {
          if (hasMore) setShowPanel((prev) => !prev)
        }}
      >
        <i
          className={`fas ${iconClass(latest.status)} ${styles.uploadBarIcon} ${
            latest.status === 'done'
              ? styles.uploadBarIconDone
              : latest.status === 'error'
                ? styles.uploadBarIconError
                : ''
          }`}
        />
        <div
          className={`${styles.uploadBarName} ${latest.canOpen ? styles.uploadRowClickable : ''}`}
          title={latest.canOpen ? `${strings.myDocsView ?? 'Open'} ${latest.name}` : latest.name}
          role={latest.canOpen ? 'button' : undefined}
          tabIndex={latest.canOpen ? 0 : undefined}
          onClick={(e) => {
            if (!latest.canOpen) return
            e.stopPropagation()
            onOpen?.(latest)
          }}
          onKeyDown={(e) => {
            if (!latest.canOpen) return
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault()
              onOpen?.(latest)
            }
          }}
        >
          <span className={styles.uploadBarFilename}>{latest.name}</span>
          {latest.errorMessage && <span className={styles.uploadBarErrorText}> — {latest.errorMessage}</span>}
        </div>

        {hasMore && (
          <>
            <span className={styles.uploadBarCount}>+{items.length - 1}</span>
            <i className={`fas ${showPanel ? 'fa-chevron-down' : 'fa-chevron-right'} ${styles.uploadBarChevron}`} />
          </>
        )}

        <button
          type="button"
          className={styles.uploadBarRemove}
          aria-label={strings.sourcesRemove ?? 'Remove'}
          title={strings.sourcesRemove ?? 'Remove'}
          onClick={(e) => {
            e.stopPropagation()
            onRemove?.(latest.id)
          }}
        >
          <i className="fas fa-xmark" aria-hidden="true" />
        </button>

        <div className={styles.uploadBarTrack}>
          <div
            className={`${styles.uploadBarFill} ${fillClass(latest.status)}`}
            style={{ width: `${latest.progress}%` }}
          />
        </div>
      </button>
    </div>
  )
}
