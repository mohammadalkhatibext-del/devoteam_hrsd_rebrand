import { useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { sortEventsByTime } from '@/hooks/useTasksCalendar'
import { useLanguage } from '@/context/LanguageContext'
import { getPriorityClass, getPriorityLabel } from '@/utils/priority'

function getStatusLabel(s, strings) {
  if (s === 'done') return strings.calStatusDone
  return strings.calStatusTodo
}

/** Strip any trailing " –", " -", "–", or "-" that may be stored in the time string */
function cleanTime(t) {
  if (!t) return t
  return String(t).replace(/\s*[\u2013\-]+\s*$/, '').trim()
}

/**
 * Extract plain-text preview from a description field.
 * The field may be:
 *   - a JSON blocks array  → join non-empty content strings
 *   - a plain string       → return as-is
 *   - empty / null         → return ''
 */
function descriptionPreview(raw) {
  if (!raw) return ''
  const str = String(raw).trim()
  if (!str) return ''
  // Looks like a JSON array?
  if (str.startsWith('[')) {
    try {
      const blocks = JSON.parse(str)
      if (Array.isArray(blocks)) {
        const text = blocks
          .map(b => (b?.content ?? '').trim())
          .filter(Boolean)
          .join(' ')
        return text
      }
    } catch {
      // fall through to plain-string return
    }
  }
  return str
}

export default function TaskTodayView({ viewDay, events, onEventClick, onAddEvent, onDeleteEvent, updateTaskStatus }) {
  const { strings } = useLanguage()
  const [confirmId, setConfirmId] = useState(null)
  const toDateStr = (d) => {
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    return `${y}-${m}-${day}`
  }

  const viewDayStr = toDateStr(viewDay)
  const allTasks   = events.filter(e => e.date === viewDayStr)

  const agendaItems = sortEventsByTime(allTasks.filter(t => t.time && t.time.trim() !== ''))
  const todoItems   = allTasks.filter(t => !t.time || t.time.trim() === '')

  const totalCount = allTasks.length

  const toggleDone = (e, task) => {
    e.stopPropagation()
    const next = task.status === 'done' ? 'todo' : 'done'
    updateTaskStatus(task.id, next)
  }

  return (
    <div className={styles.todayOutlookShell}>
      <div className={styles.todayCard}>
        {/* Header row */}
        <div className={styles.todayCardTitleRow}>
          <div className={styles.todayCardTitle}>
            <i className="fas fa-calendar-check" aria-hidden="true" />
            {strings.calTodayAgenda}
            <span className={styles.countPill}>{totalCount}</span>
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

        {/* Agenda items (with time) */}
        <div className={styles.agendaSection}>
          {agendaItems.length > 0 && (
            <div className={styles.sectionLabel}>
              <i className="fas fa-clock" aria-hidden="true" />
              {strings.calSectionAgenda ?? strings.calTodayAgenda}
              <span className={styles.sectionCount}>{agendaItems.length}</span>
            </div>
          )}
          <div className={styles.todayEvents}>
            {agendaItems.length === 0 && todoItems.length === 0 && (
              <div className={styles.emptyStateBox}>
                <svg viewBox="0 0 120 92" className={styles.emptyArt} aria-hidden="true">
                  <rect x="30" y="14" width="60" height="66" rx="9" fill="none" stroke="var(--color-teal)" strokeOpacity="0.34" strokeWidth="2" />
                  <line x1="42" y1="34" x2="78" y2="34" stroke="var(--color-teal)" strokeOpacity="0.3" strokeWidth="2.5" strokeLinecap="round" />
                  <line x1="42" y1="47" x2="70" y2="47" stroke="var(--color-teal)" strokeOpacity="0.3" strokeWidth="2.5" strokeLinecap="round" />
                  <path d="M42 62l5 5 10-11" fill="none" stroke="var(--color-gold)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                <p className={styles.emptyTitle}>{strings.emptyTasksTitle ?? strings.calNoTasks}</p>
                <p className={styles.noEvents}>{strings.calNoTasks}</p>
                <button
                  type="button"
                  className={styles.emptyCta}
                  onClick={() => window.dispatchEvent(new CustomEvent('app:open-tasks-chat'))}
                >
                  <i className="fas fa-comment-dots" aria-hidden="true" />
                  {strings.emptyTasksCta ?? strings.calAdd}
                </button>
              </div>
            )}
            {agendaItems.map(evt => {
              const agendaPreview = descriptionPreview(evt.description)
              return (
              <div
                key={evt.id}
                className={`${styles.todayEvent} ${evt.status === 'done' ? styles.todayEventDone : ''}`}
                onClick={() => confirmId === evt.id ? null : onEventClick(evt)}
              >
                {/* Top row: checkbox + title + delete */}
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
                      <button
                        className={`${styles.todoCheckbox} ${evt.status === 'done' ? styles.todoChecked : ''}`}
                        type="button"
                        onClick={(e) => toggleDone(e, evt)}
                        title={getStatusLabel(evt.status, strings)}
                      >
                        {evt.status === 'done' && <i className="fas fa-check" aria-hidden="true" />}
                      </button>

                      {/* Task name — first and prominent */}
                      <span className={`${styles.todayEventTitle} ${evt.status === 'done' ? styles.todoTitleDone : ''}`}>
                        {evt.title}
                      </span>

                      <button
                        className={styles.eventActionBtn}
                        type="button"
                        title="Delete"
                        onClick={(e) => { e.stopPropagation(); setConfirmId(evt.id) }}
                      >
                        <i className="fas fa-trash" aria-hidden="true" />
                      </button>
                    </>
                  )}
                </div>

                {/* Labels row: time + priority + location */}
                <div className={styles.todayEventLabels}>
                  {/* Force LTR so "10:30 AM – 11:30 AM" doesn't get reordered
                      under RTL into "AM – 11:30 AM 10:30". */}
                  <span className={styles.todayEventTime} dir="ltr">
                    {cleanTime(evt.time)}{evt.endTime ? <> &ndash; {cleanTime(evt.endTime)}</> : null}
                  </span>
                  <span className={`${styles.priorityBadge} ${getPriorityClass(evt.priority)}`}>
                    {getPriorityLabel(evt.priority, strings)}
                  </span>
                  {evt.location && (
                    <span className={styles.todayEventLocation}>
                      <i className="fas fa-location-dot" aria-hidden="true" />{evt.location}
                    </span>
                  )}
                </div>

                {agendaPreview && (
                  <div className={styles.todoDesc}>{agendaPreview}</div>
                )}
              </div>
              )
            })}
          </div>
        </div>

        {/* To-do tasks (no time) */}
        {todoItems.length > 0 && (
          <div className={styles.todoSection}>
            <div className={styles.sectionLabel}>
              <i className="fas fa-list-check" aria-hidden="true" />
              {strings.calSectionTodo ?? strings.calTodayTasks}
              <span className={styles.sectionCount}>{todoItems.length}</span>
            </div>
            <div className={styles.todoList}>
              {todoItems.map(task => {
                const preview = descriptionPreview(task.description)
                return (
                  <div
                    key={task.id}
                    className={`${styles.todoItem} ${task.status === 'done' ? styles.todoDone : ''}`}
                    onClick={() => confirmId === task.id ? null : onEventClick(task)}
                  >
                    <button
                      className={`${styles.todoCheckbox} ${task.status === 'done' ? styles.todoChecked : ''}`}
                      type="button"
                      onClick={(e) => toggleDone(e, task)}
                      title={getStatusLabel(task.status, strings)}
                    >
                      {task.status === 'done' && <i className="fas fa-check" aria-hidden="true" />}
                    </button>

                    <div className={styles.todoContent}>
                      <div className={styles.todoTitleRow}>
                        <span className={`${styles.todoTitle} ${task.status === 'done' ? styles.todoTitleDone : ''}`}>
                          {task.title}
                        </span>
                        <span className={`${styles.priorityBadge} ${getPriorityClass(task.priority)}`}>
                          {getPriorityLabel(task.priority, strings)}
                        </span>
                      </div>
                      {preview && (
                        <div className={styles.todoDesc}>{preview}</div>
                      )}
                    </div>

                    {confirmId === task.id ? (
                      <div className={styles.confirmInline}>
                        <button
                          className={styles.eventActionBtn}
                          type="button"
                          onClick={(e) => { e.stopPropagation(); setConfirmId(null) }}
                        ><i className="fas fa-xmark" aria-hidden="true" /></button>
                        <button
                          className={styles.eventActionBtn}
                          type="button"
                          style={{ color: 'var(--color-error)' }}
                          onClick={(e) => { e.stopPropagation(); setConfirmId(null); onDeleteEvent(task.id) }}
                        ><i className="fas fa-check" aria-hidden="true" /></button>
                      </div>
                    ) : (
                      <button
                        className={styles.eventActionBtn}
                        type="button"
                        title="Delete"
                        onClick={(e) => { e.stopPropagation(); setConfirmId(task.id) }}
                      ><i className="fas fa-trash" aria-hidden="true" /></button>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
