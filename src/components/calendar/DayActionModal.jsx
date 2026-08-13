import { useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'

export default function DayActionModal({ day, events, onClose, onEventClick, onAddEvent, onDeleteEvent }) {
  const { strings } = useLanguage()
  const [confirmId, setConfirmId] = useState(null)
  const toDateStr = (d) => {
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    const dd = String(d.getDate()).padStart(2, '0')
    return `${y}-${m}-${dd}`
  }

  const dayStr  = toDateStr(day)
  const dayEvts = events.filter(e => e.date === dayStr)
  const label   = day.toLocaleDateString(strings.calLocale, { weekday: 'long', month: 'long', day: 'numeric' })

  return (
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal}>
        <div className={styles.modalHeader}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h2 className={styles.modalTitle}>{label}</h2>
            <button
              className={styles.addEventBtn}
              type="button"
              onClick={() => {
                onClose()
                onAddEvent(day)
              }}
            >
              <i className="fas fa-plus" aria-hidden="true" />
              {strings.calAddEvent}
            </button>
          </div>
          <button className={styles.closeBtn} onClick={onClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}><i className="fas fa-xmark" aria-hidden="true" /></button>
        </div>

        {dayEvts.length === 0 ? (
          <p style={{ color: 'var(--color-ink-faint)', fontSize: 'var(--text-sm)', textAlign: 'center', padding: '20px 0' }}>
            {strings.calNoEvents}
          </p>
        ) : (
          <div className={styles.meetingsList}>
            {dayEvts.map(evt => (
              <div
                key={evt.id}
                className={styles.meetingItem}
                onClick={() => { if (confirmId !== evt.id) { onEventClick(evt); onClose() } }}
              >
                <div className={`${styles.meetingDot} ${styles[evt.type]}`} />
                <div className={styles.meetingInfo}>
                  <div className={styles.meetingTitle}>{evt.title}</div>
                  <div className={styles.meetingMeta}>{evt.time} &ndash; {evt.endTime} &middot; {evt.location}</div>
                </div>
                {confirmId === evt.id ? (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-ink-muted)', whiteSpace: 'nowrap' }}>Delete?</span>
                    <button
                      className={styles.listDeleteBtn}
                      type="button"
                      title="No"
                      onClick={(e) => { e.stopPropagation(); setConfirmId(null) }}
                    >
                      <i className="fas fa-xmark" aria-hidden="true" />
                    </button>
                    <button
                      className={styles.listDeleteBtn}
                      type="button"
                      title="Yes, delete"
                      style={{ color: 'var(--color-error)' }}
                      onClick={(e) => { e.stopPropagation(); setConfirmId(null); onDeleteEvent(evt.id) }}
                    >
                      <i className="fas fa-check" aria-hidden="true" />
                    </button>
                  </div>
                ) : (
                  <button
                    className={styles.listDeleteBtn}
                    type="button"
                    title="Delete"
                    onClick={(e) => {
                      e.stopPropagation()
                      setConfirmId(evt.id)
                    }}
                  >
                    <i className="fas fa-trash" aria-hidden="true" />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
