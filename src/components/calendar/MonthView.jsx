import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import { getPriorityLabel } from '@/utils/priority'

function priorityBarClass(p) {
  if (p === 'high')   return styles.monthEventPriorityHigh
  if (p === 'low')    return styles.monthEventPriorityLow
  return styles.monthEventPriorityMedium
}

export default function MonthView({ monthGrid, currentMonth, today, getEventsForDate, isSameDay, onDayClick, onEventClick }) {
  const { strings } = useLanguage()
  const DAY_NAMES = strings.calDayNames
  return (
    <div className={styles.monthGrid}>
      {DAY_NAMES.map(d => (
        <div key={d} className={styles.monthDayName}>{d}</div>
      ))}
      {monthGrid.map((day, i) => {
        const evts = getEventsForDate(day)
        const isToday = isSameDay(day, today)
        const isOther = day.getMonth() !== currentMonth.getMonth()
        return (
          <div
            key={i}
            className={`${styles.monthDay} ${isToday ? styles.today : ''} ${isOther ? styles.otherMonth : ''}`}
            onClick={() => onDayClick(day)}
          >
            <div className={styles.monthDayNum}>{day.getDate()}</div>
            <div className={styles.monthEvents}>
              {evts.slice(0, 3).map(evt => (
                <div
                  key={evt.id}
                  className={`${styles.monthEvent} ${priorityBarClass(evt.priority)} ${evt.status === 'done' ? styles.statusDone : ''}`}
                  onClick={e => { e.stopPropagation(); onEventClick(evt) }}
                  title={`${evt.title} — ${getPriorityLabel(evt.priority, strings)}`}
                >
                  <span className={styles.monthEventTitle} dir="auto">{evt.title}</span>
                </div>
              ))}
              {evts.length > 3 && (
                <div className={styles.monthMore}>+{evts.length - 3}</div>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
