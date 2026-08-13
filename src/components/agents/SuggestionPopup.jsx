import { useState } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import styles from '@/app/agents/page.module.css'

export default function SuggestionPopup({ suggestion, onAccept, onReject, onDismiss }) {
  const { strings, isArabic } = useLanguage()
  const [edited, setEdited] = useState(suggestion)

  // The popup is closed only by an explicit Accept / Reject / X click.
  // Backdrop clicks are intentionally ignored — accidental outside clicks
  // must NOT make the suggestion disappear.
  const handleX = onDismiss ?? (() => {})

  return (
    <div className={`${styles.overlay} ${styles.suggestionOverlay}`}>
      <div
        className={`${styles.modal} ${styles.suggestionModal}`}
        dir={isArabic ? 'rtl' : 'ltr'}
      >
        {/* Header */}
        <div className={styles.modalHeader}>
          <div>
            <div className={styles.modalTitle}>
              <i className="fas fa-wand-magic-sparkles" style={{ marginInlineEnd: 8, color: 'var(--color-teal)' }} />
              {strings.suggestionTitle}
            </div>
            <div className={styles.modalSub}>{strings.suggestionSub}</div>
          </div>
          <button className={styles.closeBtn} onClick={handleX} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}>
            <i className="fas fa-xmark" aria-hidden="true" />
          </button>
        </div>

        {/* Suggestion text — editable */}
        <textarea
          className={styles.suggestionText}
          rows={6}
          value={edited}
          onChange={e => setEdited(e.target.value)}
        />

        {/* Actions */}
        <div className={styles.actions}>
          <button className={styles.cancelBtn} onClick={onReject}>
            {strings.suggestionReject}
          </button>
          <button className={styles.saveBtn} onClick={() => onAccept(edited)}>
            <i className="fas fa-check" style={{ marginInlineEnd: 6 }} />
            {strings.suggestionAccept}
          </button>
        </div>
      </div>
    </div>
  )
}
