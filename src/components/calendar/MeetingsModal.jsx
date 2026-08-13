import styles from '@/app/calendar/page.module.css'

export default function MeetingsModal({ events, today, isSameDay, onClose, onEventClick }) {
  const sorted = [...events].sort((a, b) => a.date.localeCompare(b.date))

  const formatDate = (dateStr) => {
    const d = new Date(dateStr + 'T00:00:00')
    return d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
  }

  const isToday = (dateStr) => {
    const d = new Date(dateStr + 'T00:00:00')
    return isSameDay(d, today)
  }

  return (
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal}>
        <div className={styles.modalHeader}>
          <h2 className={styles.modalTitle}>All Meetings & Milestones</h2>
          <button className={styles.closeBtn} onClick={onClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}><i className="fas fa-xmark" aria-hidden="true" /></button>
        </div>

        <div className={styles.meetingsList}>
          {sorted.map(evt => (
            <div
              key={evt.id}
              className={styles.meetingItem}
              onClick={() => { onEventClick(evt); onClose() }}
            >
              <div className={`${styles.meetingDot} ${styles[evt.type]}`} />
              <div className={styles.meetingInfo}>
                <div className={styles.meetingTitle}>{evt.title}</div>
                <div className={styles.meetingMeta}>
                  {isToday(evt.date) ? '📅 Today' : formatDate(evt.date)} · {evt.time}
                </div>
              </div>
              <i className="fas fa-chevron-right" style={{ color: 'var(--color-ink-faint)', fontSize: '0.75rem' }} />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
