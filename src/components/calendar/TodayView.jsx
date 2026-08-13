import { useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { sortEventsByTime } from '@/hooks/useCalendar'
import { useLanguage } from '@/context/LanguageContext'

export default function TodayView({ viewDay, events, onEventClick, onAddEvent, onDeleteEvent }) {
  const { strings } = useLanguage()
  const [confirmId, setConfirmId] = useState(null)
  const toDateStr = (d) => {
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    return `${y}-${m}-${day}`
  }

  const viewDayStr = toDateStr(viewDay)
  const todayEvts  = events.filter(e => e.date === viewDayStr && e.type === 'meeting')
  const meetings   = sortEventsByTime(todayEvts)

  return (
    <div className={styles.todayOutlookShell}>
      <div className={styles.todayCard}>
        <div className={styles.todayCardTitleRow}>
          <div className={styles.todayCardTitle}>
            <i className="fas fa-calendar-check" aria-hidden="true" />
            {strings.calTodayAgenda}
            <span className={styles.countPill}>{meetings.length}</span>
          </div>

          <button
            className={styles.addEventBtn}
            type="button"
            onClick={() => onAddEvent(viewDay)}
          >
            <i className="fas fa-plus" aria-hidden="true" />
            {strings.calAdd}
          </button>
        </div>

        <div className={styles.todayEvents}>
          {meetings.length === 0 && (
            <div className={styles.emptyStateBox}>
              <svg viewBox="0 0 120 92" className={styles.emptyArt} aria-hidden="true">
                <rect x="22" y="18" width="76" height="60" rx="9" fill="none" stroke="var(--color-teal)" strokeOpacity="0.34" strokeWidth="2" />
                <line x1="22" y1="35" x2="98" y2="35" stroke="var(--color-teal)" strokeOpacity="0.34" strokeWidth="2" />
                <line x1="40" y1="11" x2="40" y2="24" stroke="var(--color-teal)" strokeOpacity="0.5" strokeWidth="2.5" strokeLinecap="round" />
                <line x1="80" y1="11" x2="80" y2="24" stroke="var(--color-teal)" strokeOpacity="0.5" strokeWidth="2.5" strokeLinecap="round" />
                <path d="M60 44.5l3.6 7.4 8.2 1.1-6 5.7 1.5 8.1-7.3-3.9-7.3 3.9 1.5-8.1-6-5.7 8.2-1.1z" fill="var(--color-gold)" fillOpacity="0.85" />
              </svg>
              <p className={styles.emptyTitle}>{strings.emptyAgendaTitle ?? strings.calNoMeetings}</p>
              <p className={styles.noEvents}>{strings.calNoMeetings}</p>
              <button
                type="button"
                className={styles.emptyCta}
                onClick={() => window.dispatchEvent(new CustomEvent('app:open-scheduler-chat'))}
              >
                <i className="fas fa-comment-dots" aria-hidden="true" />
                {strings.emptyAgendaCta ?? strings.calAdd}
              </button>
            </div>
          )}
          {meetings.map(evt => (
            <div
              key={evt.id}
              className={`${styles.todayEvent} ${styles.meeting}`}
              onClick={() => confirmId === evt.id ? null : onEventClick(evt)}
            >
              {/* Top row: title first, delete pinned to the trailing edge —
                  same shape as the Tasks page card so the two views stay
                  visually consistent. */}
              <div className={styles.todayEventTop}>
                {confirmId === evt.id ? (
                  <>
                    <span style={{ flex: 1, fontSize: 'var(--text-xs)', color: 'var(--color-ink)' }}>
                      Delete &ldquo;{evt.title}&rdquo;?
                    </span>
                    <button
                      className={styles.eventActionBtn}
                      type="button"
                      title="No"
                      onClick={(e) => { e.stopPropagation(); setConfirmId(null) }}
                    >
                      <i className="fas fa-xmark" aria-hidden="true" />
                    </button>
                    <button
                      className={styles.eventActionBtn}
                      type="button"
                      title="Yes, delete"
                      style={{ color: 'var(--color-error)' }}
                      onClick={(e) => { e.stopPropagation(); setConfirmId(null); onDeleteEvent(evt.id) }}
                    >
                      <i className="fas fa-check" aria-hidden="true" />
                    </button>
                  </>
                ) : (
                  <>
                    <span className={styles.todayEventTitle}>{evt.title}</span>
                    <button
                      className={styles.eventActionBtn}
                      type="button"
                      title="Delete"
                      onClick={(e) => {
                        e.stopPropagation()
                        setConfirmId(evt.id)
                      }}
                    >
                      <i className="fas fa-trash" aria-hidden="true" />
                    </button>
                  </>
                )}
              </div>

              {/* Labels row: time pill + location, matching the Tasks card.
                  paddingInlineStart override zeros the 30px "past-the-
                  checkbox" indent that the shared class uses on Tasks —
                  Calendar events have no checkbox so the labels should
                  start flush with the title. */}
              <div className={styles.todayEventLabels} style={{ paddingInlineStart: 0 }}>
                <span className={styles.todayEventTime} dir="ltr">
                  {evt.time}{evt.endTime ? <> &ndash; {evt.endTime}</> : null}
                </span>
                {evt.location && (
                  <span className={styles.todayEventLocation}>
                    <i className="fas fa-location-dot" aria-hidden="true" />{evt.location}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
