import { useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import { getPriorityDotClassName, getPriorityLabel } from '@/utils/priority'

export default function WeekView({ weekDays, today, getEventsForDate, isSameDay, onEventClick, onDayClick, onAddEvent, onDeleteEvent }) {
  const { strings } = useLanguage()
  const [confirmId, setConfirmId] = useState(null)
  const DAY_NAMES = strings.calDayNames
  return (
    <div className={styles.weekGrid}>
      {weekDays.map((day, i) => {
        const evts = getEventsForDate(day)
        const isToday = isSameDay(day, today)
        return (
          <div
            key={i}
            className={`${styles.weekDay} ${isToday ? styles.today : ''}`}
            onClick={() => onDayClick(day)}
          >
            <div className={styles.weekDayHead}>
              <div>
                <div className={styles.weekDayName}>{DAY_NAMES[day.getDay()]}</div>
                <div className={styles.weekDayNum}>{day.getDate()}</div>
              </div>
              <button
                className={styles.weekAddBtn}
                type="button"
                title="Add event"
                onClick={(e) => {
                  e.stopPropagation()
                  onAddEvent(day)
                }}
              >
                <i className="fas fa-plus" aria-hidden="true" />
              </button>
            </div>
            <div className={styles.weekEvents}>
              {evts.map(evt => (
                <div
                  key={evt.id}
                  className={`${styles.weekEvent} ${styles[evt.type] || ''} ${evt.status === 'done' ? styles.statusDone : ''}`}
                  onClick={e => { e.stopPropagation(); if (confirmId !== evt.id) onEventClick(evt) }}
                  title={evt.title}
                >
                  <div className={styles.weekEventTitleRow}>
                    {confirmId === evt.id ? (
                      <>
                        <span style={{ flex: 1, fontSize: '0.65rem', color: 'var(--color-ink)' }}>Delete?</span>
                        <button
                          className={styles.weekDeleteBtn}
                          type="button"
                          title="No"
                          onClick={(e) => { e.stopPropagation(); setConfirmId(null) }}
                        >
                          <i className="fas fa-xmark" aria-hidden="true" />
                        </button>
                        <button
                          className={styles.weekDeleteBtn}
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
                        <span
                          className={getPriorityDotClassName(evt.priority)}
                          title={getPriorityLabel(evt.priority, strings)}
                          aria-label={getPriorityLabel(evt.priority, strings)}
                        />
                        <span className={styles.weekEventTime} dir="ltr">{evt.time}</span>
                        <button
                          className={styles.weekDeleteBtn}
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
                  <div>{evt.title}</div>
                </div>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}
