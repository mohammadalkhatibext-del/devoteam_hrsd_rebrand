import { useState, useEffect, useMemo } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import { taskDescriptionPreview } from '@/utils/taskDescription'
import { getPriorityClass, getPriorityLabel } from '@/utils/priority'

const COLUMNS = ['todo', 'done']
const BOARD_ORDER_STORAGE_KEY = 'dvt_board_order'
const BOARD_FILTER_STORAGE_KEY = 'dvt_board_filter'

// Filter modes for the board view. `all` keeps the legacy "every task ever"
// behaviour. The others scope the visible cards to the matching window.
const FILTER_OPTIONS = [
  { key: 'all',   labelKey: 'calBoardFilterAll'   },
  { key: 'today', labelKey: 'calBoardFilterToday' },
  { key: 'week',  labelKey: 'calBoardFilterWeek'  },
  { key: 'month', labelKey: 'calBoardFilterMonth' },
]

function readPersistedOrders() {
  try {
    const raw = localStorage.getItem(BOARD_ORDER_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) : null
    if (!parsed || typeof parsed !== 'object') return { todo: [], done: [] }
    return {
      todo: Array.isArray(parsed.todo) ? parsed.todo : [],
      done: Array.isArray(parsed.done) ? parsed.done : [],
    }
  } catch {
    return { todo: [], done: [] }
  }
}

function writePersistedOrders(orders) {
  try {
    localStorage.setItem(BOARD_ORDER_STORAGE_KEY, JSON.stringify(orders))
  } catch { /* storage unavailable — non-critical */ }
}

function readPersistedFilter() {
  try {
    const raw = localStorage.getItem(BOARD_FILTER_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) : null
    if (!parsed || typeof parsed !== 'object') return null
    if (!FILTER_OPTIONS.some(opt => opt.key === parsed.mode)) return null
    return parsed
  } catch {
    return null
  }
}

function writePersistedFilter(filter) {
  try {
    localStorage.setItem(BOARD_FILTER_STORAGE_KEY, JSON.stringify(filter))
  } catch { /* non-critical */ }
}

function toDateStr(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function getColumnLabel(col, strings) {
  if (col === 'todo') return strings.calBoardTodo
  return strings.calBoardDone
}

function getColumnIcon(col) {
  if (col === 'todo') return 'fa-circle'
  return 'fa-circle-check'
}

function taskCol(task) {
  return task.status === 'done' ? 'done' : 'todo'
}

// After removing the dragged item at fromIdx, compute where to splice it in.
function computeInsertIndex(fromIdx, toIdx, position) {
  const shifted = fromIdx < toIdx ? toIdx - 1 : toIdx
  return position === 'after' ? shifted + 1 : shifted
}

// Build the [startStr, endStr] inclusive date-string window for a given
// filter mode. Returns null for `all` (= no filter). The week window uses a
// Sunday → Saturday span to match the rest of the Tasks UI.
function rangeForMode(mode) {
  if (mode === 'all') return null
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  if (mode === 'today') {
    const d = toDateStr(today)
    return [d, d]
  }
  if (mode === 'week') {
    const sunday = new Date(today)
    sunday.setDate(today.getDate() - today.getDay())
    const saturday = new Date(sunday)
    saturday.setDate(sunday.getDate() + 6)
    return [toDateStr(sunday), toDateStr(saturday)]
  }
  if (mode === 'month') {
    const first = new Date(today.getFullYear(), today.getMonth(), 1)
    const last = new Date(today.getFullYear(), today.getMonth() + 1, 0)
    return [toDateStr(first), toDateStr(last)]
  }
  return null
}

export default function BoardView({ events, onEventClick, updateTaskStatus, onDeleteEvent }) {
  const { strings, isArabic } = useLanguage()
  const [dragId, setDragId] = useState(null)
  // { id, position: 'before' | 'after' } - which card and which half the cursor is on
  const [dragOverInfo, setDragOverInfo] = useState(null)
  const [colOrders, setColOrders] = useState(() => readPersistedOrders())
  // Track the user's currently-confirmed-delete card so the click toggles
  // between "show confirm" and "actually delete" — matches TaskTodayView.
  const [confirmId, setConfirmId] = useState(null)

  // Filter state — restored from localStorage so the user's choice survives
  // navigations and reloads.
  const persistedFilter = useMemo(() => readPersistedFilter(), [])
  const [filterMode, setFilterMode] = useState(persistedFilter?.mode ?? 'all')

  useEffect(() => {
    writePersistedFilter({ mode: filterMode })
  }, [filterMode])

  // Apply the filter window before any rendering / ordering logic so the
  // board column counts reflect only what the user is looking at.
  const filteredEvents = useMemo(() => {
    const range = rangeForMode(filterMode)
    if (!range) return events
    const [startStr, endStr] = range
    return events.filter((t) => {
      const d = String(t.date || '')
      return d && d >= startStr && d <= endStr
    })
  }, [events, filterMode])

  // Keep persisted column orders aligned with the live task list: drop ids that
  // no longer exist (deleted / moved between columns) and append any newcomers.
  // The merged result is written back to localStorage so the order survives
  // reloads — addresses the "Reorder cards within a column" persistence bug.
  useEffect(() => {
    setColOrders(prev => {
      const result = {}
      let changed = false
      for (const col of COLUMNS) {
        const colIds = filteredEvents.filter(t => taskCol(t) === col).map(t => t.id)
        const kept   = (prev[col] || []).filter(id => colIds.includes(id))
        const added  = colIds.filter(id => !kept.includes(id))
        result[col]  = [...kept, ...added]
        if (
          result[col].length !== (prev[col] || []).length ||
          result[col].some((id, i) => id !== prev[col]?.[i])
        ) {
          changed = true
        }
      }
      if (changed) writePersistedOrders(result)
      return result
    })
  }, [filteredEvents])

  function getOrderedTasks(col) {
    const filtered = filteredEvents.filter(t => taskCol(t) === col)
    const order    = colOrders[col] || []
    return [...filtered].sort((a, b) => {
      const ai = order.indexOf(a.id)
      const bi = order.indexOf(b.id)
      if (ai === -1 && bi === -1) return 0
      if (ai === -1) return 1
      if (bi === -1) return -1
      return ai - bi
    })
  }

  const handleDragStart = (e, id) => {
    setDragId(id)
    e.dataTransfer.effectAllowed = 'move'
  }

  const handleDragOver = (e) => {
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
  }

  const handleDragOverCard = (e, id) => {
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
    const rect     = e.currentTarget.getBoundingClientRect()
    const position = e.clientY < rect.top + rect.height / 2 ? 'before' : 'after'
    setDragOverInfo(prev =>
      prev?.id === id && prev?.position === position ? prev : { id, position }
    )
  }

  const handleDragLeaveCard = (e) => {
    if (!e.currentTarget.contains(e.relatedTarget)) {
      setDragOverInfo(null)
    }
  }

  const handleDropOnCard = (e, targetId, col) => {
    e.preventDefault()
    e.stopPropagation()
    const info = dragOverInfo
    setDragOverInfo(null)

    if (!dragId || dragId === targetId) { setDragId(null); return }

    const draggedTask = filteredEvents.find(t => t.id === dragId)
    if (!draggedTask) { setDragId(null); return }

    if (taskCol(draggedTask) === col) {
      const orderedIds = getOrderedTasks(col).map(t => t.id)
      const fromIdx    = orderedIds.indexOf(dragId)
      const toIdx      = orderedIds.indexOf(targetId)
      if (fromIdx !== -1 && toIdx !== -1) {
        const insertIdx = computeInsertIndex(fromIdx, toIdx, info?.position ?? 'before')
        if (insertIdx !== fromIdx) {
          const newIds = [...orderedIds]
          newIds.splice(fromIdx, 1)
          newIds.splice(insertIdx, 0, dragId)
          setColOrders(prev => {
            const next = { ...prev, [col]: newIds }
            writePersistedOrders(next)
            return next
          })
        }
      }
    } else {
      // updateTaskStatus is now optimistic-with-rollback inside useTasksCalendar
      // — catch the rejection here so a backend 500 doesn't surface as an
      // unhandled promise. The hook already snaps the visible status back.
      Promise.resolve(updateTaskStatus(dragId, col)).catch(() => { /* hook handles UI rollback */ })
    }

    setDragId(null)
  }

  const handleDrop = (e, column) => {
    e.preventDefault()
    setDragOverInfo(null)
    if (!dragId) return
    const draggedTask = filteredEvents.find(t => t.id === dragId)
    if (draggedTask && taskCol(draggedTask) !== column) {
      Promise.resolve(updateTaskStatus(dragId, column)).catch(() => { /* hook handles UI rollback */ })
    }
    setDragId(null)
  }

  return (
    <>
      {/* ── Filter toolbar ─────────────────────────────────────────────
         The board defaults to "All" tasks. The user can scope to today's
         tasks, this week's, or this month's — the choice is persisted in
         localStorage so it survives navigation. */}
      <div className={styles.boardFilterBar} dir={isArabic ? 'rtl' : 'ltr'}>
        {FILTER_OPTIONS.map((opt) => (
          <button
            key={opt.key}
            type="button"
            className={`${styles.boardFilterBtn} ${filterMode === opt.key ? styles.boardFilterBtnActive : ''}`}
            onClick={() => setFilterMode(opt.key)}
          >
            <span>{strings[opt.labelKey] ?? opt.key}</span>
          </button>
        ))}
      </div>

      <div className={styles.boardGrid}>
        {COLUMNS.map(col => {
          const colTasks = getOrderedTasks(col)
          return (
            <div
              key={col}
              className={styles.boardColumn}
              onDragOver={handleDragOver}
              onDrop={(e) => handleDrop(e, col)}
            >
              <div className={`${styles.boardColumnHeader} ${styles[`boardCol_${col}`]}`}>
                <span className={styles.boardColumnIcon}>
                  <i className={`fas ${getColumnIcon(col)}`} />
                </span>
                <span className={styles.boardColumnLabel}>{getColumnLabel(col, strings)}</span>
                <span className={styles.boardColumnCount}>{colTasks.length}</span>
              </div>

              <div className={styles.boardColumnBody}>
                {colTasks.length === 0 && (
                  <p className={styles.boardEmpty}>{strings.calNoTasks}</p>
                )}
                {colTasks.map(task => {
                  const isOver = dragOverInfo?.id === task.id
                  const cardClass = [
                    styles.boardCard,
                    isOver && dragOverInfo.position === 'before' ? styles.boardCardDragBefore : '',
                    isOver && dragOverInfo.position === 'after'  ? styles.boardCardDragAfter  : '',
                  ].filter(Boolean).join(' ')

                  return (
                    <div
                      key={task.id}
                      className={cardClass}
                      draggable
                      onDragStart={(e) => handleDragStart(e, task.id)}
                      onDragOver={(e) => handleDragOverCard(e, task.id)}
                      onDragLeave={handleDragLeaveCard}
                      onDrop={(e) => handleDropOnCard(e, task.id, col)}
                      onClick={() => confirmId === task.id ? null : onEventClick(task)}
                    >
                      <div className={styles.boardCardTop}>
                        <span className={`${styles.priorityDot} ${getPriorityClass(task.priority)}`} />
                        <span className={styles.boardCardPriority}>
                          {getPriorityLabel(task.priority, strings)}
                        </span>

                        {/* Delete control — same two-step confirm pattern as
                            TaskTodayView so a misclick doesn't drop a task. */}
                        {onDeleteEvent && (
                          confirmId === task.id ? (
                            <span className={styles.boardCardConfirmRow}>
                              <button
                                type="button"
                                className={styles.boardCardActionBtn}
                                title={isArabic ? 'إلغاء' : 'Cancel'}
                                onClick={(e) => { e.stopPropagation(); setConfirmId(null) }}
                              >
                                <i className="fas fa-xmark" aria-hidden="true" />
                              </button>
                              <button
                                type="button"
                                className={styles.boardCardActionBtn}
                                title={isArabic ? 'تأكيد الحذف' : 'Confirm delete'}
                                style={{ color: 'var(--color-error)' }}
                                onClick={(e) => {
                                  e.stopPropagation()
                                  setConfirmId(null)
                                  onDeleteEvent(task.id)
                                }}
                              >
                                <i className="fas fa-check" aria-hidden="true" />
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              className={styles.boardCardActionBtn}
                              title={isArabic ? 'حذف' : 'Delete'}
                              onClick={(e) => { e.stopPropagation(); setConfirmId(task.id) }}
                            >
                              <i className="fas fa-trash" aria-hidden="true" />
                            </button>
                          )
                        )}
                      </div>
                      <div className={styles.boardCardTitle}>{task.title}</div>
                      {(() => {
                        const preview = taskDescriptionPreview(task.description, 80)
                        return preview ? <div className={styles.boardCardDesc}>{preview}</div> : null
                      })()}

                      {/* Bottom meta row — both time and location now sit
                          together so the card has a single info strip
                          instead of split top/bottom labels. */}
                      {(task.time || task.location) && (
                        <div className={styles.boardCardMeta}>
                          {task.time && (
                            <span className={styles.boardCardTimePill} dir="ltr">
                              <i className="fas fa-clock" aria-hidden="true" /> {task.time}
                            </span>
                          )}
                          {task.location && (
                            <span className={styles.boardCardLocation}>
                              <i className="fas fa-location-dot" aria-hidden="true" /> {task.location}
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
    </>
  )
}
