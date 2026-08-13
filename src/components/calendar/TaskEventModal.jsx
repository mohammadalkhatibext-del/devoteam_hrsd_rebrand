import { useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import TimePicker from '@/components/calendar/TimePicker'
import { taskDescriptionToText } from '@/utils/taskDescription'
import { getPriorityClass, getPriorityLabel } from '@/utils/priority'

// Kept name for minimal call-site churn — the modern implementation also
// handles the block-editor JSON shape so newer tasks don't render as raw
// `[{"id":"b...","type":"paragraph","content":"","checked":false}]`.
function stripHtml(raw) {
  return taskDescriptionToText(raw)
}

function to24Hour(t12) {
  if (!t12) return ''
  if (!/AM|PM/i.test(t12)) return String(t12).slice(0, 5)
  const match = t12.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i)
  if (!match) return '09:00'
  let h = parseInt(match[1], 10)
  const m = match[2]
  const period = match[3].toUpperCase()
  if (period === 'PM' && h !== 12) h += 12
  if (period === 'AM' && h === 12) h = 0
  return `${String(h).padStart(2, '0')}:${m}`
}

function to12Hour(t24) {
  if (!t24) return ''
  const [hStr, mStr = '00'] = String(t24).split(':')
  let h = parseInt(hStr, 10)
  if (!isFinite(h)) h = 9
  const period = h >= 12 ? 'PM' : 'AM'
  const h12 = ((h + 11) % 12) + 1
  return `${String(h12).padStart(2, '0')}:${mStr} ${period}`
}

function toMinutes(t24) {
  if (!t24) return null
  const [hRaw, mRaw] = String(t24).split(':')
  const h = parseInt(hRaw, 10)
  const m = parseInt(mRaw, 10)
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null
  return h * 60 + m
}

export default function TaskEventModal({ event, onClose, onDeleteEvent, onUpdateEvent }) {
  const { strings } = useLanguage()

  const [confirmDelete, setConfirmDelete] = useState(false)
  const [isEditing, setIsEditing]         = useState(false)
  const [confirmUpdate, setConfirmUpdate] = useState(false)

  const [editTitle, setEditTitle]         = useState(event.title)
  const [editTime, setEditTime]           = useState(to24Hour(event.time))
  const [editEndTime, setEditEndTime]     = useState(to24Hour(event.endTime))
  const [editLocation, setEditLocation]   = useState(event.location || '')
  const [editDetails, setEditDetails]     = useState(stripHtml(event.description || event.details))
  const [editPriority, setEditPriority]   = useState(event.priority || 'medium')
  const [editHasTime, setEditHasTime]     = useState(!!(event.time && event.time.trim()))

  const editTimeError = editHasTime && editTime && editEndTime && toMinutes(editEndTime) <= toMinutes(editTime)
  const canUpdate = editTitle.trim().length > 0 && (!editHasTime || !!editTime) && !editTimeError

  function startEdit() {
    setEditTitle(event.title)
    setEditTime(to24Hour(event.time))
    setEditEndTime(to24Hour(event.endTime))
    setEditLocation(event.location || '')
    setEditDetails(stripHtml(event.description || event.details))
    setEditPriority(event.priority || 'medium')
    setEditHasTime(!!(event.time && event.time.trim()))
    setConfirmDelete(false)
    setIsEditing(true)
  }

  function handleUpdateConfirm() {
    onUpdateEvent(event.id, {
      title:     editTitle.trim(),
      time:      editHasTime && editTime ? to12Hour(editTime) : '',
      endTime:   editHasTime && editEndTime ? to12Hour(editEndTime) : '',
      location:  editLocation.trim(),
      details:   editDetails.trim(),
      date:      event.date,
      priority:  editPriority,
    })
    setIsEditing(false)
    setConfirmUpdate(false)
    onClose()
  }

  const hasTimed = event.time && event.time.trim()

  return (
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal}>

        {/* ── Header ── */}
        <div className={styles.modalHeader}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, flex: 1, minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className={`${styles.priorityBadge} ${getPriorityClass(event.priority)}`}>
                <span className={`${styles.priorityDot} ${getPriorityClass(event.priority)}`} />
                {getPriorityLabel(event.priority, strings)}
              </span>
            </div>
            {isEditing ? (
              <input
                className={styles.eventInput}
                value={editTitle}
                onChange={e => setEditTitle(e.target.value)}
                placeholder="Task title"
                style={{ fontSize: 'var(--text-base)' }}
              />
            ) : (
              <h2 className={styles.modalTitle}>{event.title}</h2>
            )}
          </div>
          <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
            {!isEditing && (
              <button className={styles.closeBtn} type="button" onClick={startEdit} title="Edit" aria-label="Edit task">
                <i className="fas fa-pencil" aria-hidden="true" />
              </button>
            )}
            <button className={styles.closeBtn} onClick={onClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}><i className="fas fa-xmark" aria-hidden="true" /></button>
          </div>
        </div>

        {/* ── Edit form / View details ── */}
        {isEditing ? (
          <div className={styles.eventForm}>
            {/* Priority */}
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldPriority}</span>
              <div className={styles.prioritySelector}>
                {['high', 'medium', 'low'].map(p => (
                  <button
                    key={p}
                    type="button"
                    className={`${styles.priorityOption} ${editPriority === p ? styles.priorityOptionActive : ''}`}
                    onClick={() => setEditPriority(p)}
                  >
                    <span className={`${styles.priorityDot} ${styles[`priority${p.charAt(0).toUpperCase() + p.slice(1)}`]}`} />
                    {p === 'high' ? strings.calPriorityHigh : p === 'medium' ? strings.calPriorityMedium : strings.calPriorityLow}
                  </button>
                ))}
              </div>
            </label>

            {/* Time toggle */}
            <div className={styles.timeToggleRow}>
              <label className={styles.toggleLabel}>
                <input type="checkbox" checked={editHasTime} onChange={e => setEditHasTime(e.target.checked)} className={styles.toggleCheckbox} />
                <span className={styles.toggleSwitch} />
                <span>{strings.calTimeOptional}</span>
              </label>
            </div>

            {editHasTime && (
              <>
                <div className={styles.eventTimeGrid}>
                  <label className={styles.eventField}>
                    <span className={styles.eventLabel}>{strings.calFieldStart}</span>
                    <TimePicker value={editTime} onChange={setEditTime} ariaLabel={strings.calFieldStart} />
                  </label>
                  <label className={styles.eventField}>
                    <span className={styles.eventLabel}>{strings.calFieldEnd}</span>
                    <TimePicker value={editEndTime} onChange={setEditEndTime} ariaLabel={strings.calFieldEnd} />
                  </label>
                </div>
                {editTimeError && (
                  <p style={{ margin: '4px 0 0', fontSize: 'var(--text-sm)', color: 'var(--color-error)' }}>
                    {strings.calEndTimeError}
                  </p>
                )}
              </>
            )}

            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldLocation}</span>
              <input className={styles.eventInput} value={editLocation} onChange={e => setEditLocation(e.target.value)} placeholder={strings.calPlaceholderLocation} />
            </label>

            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldDescription}</span>
              <textarea className={styles.eventTextarea} rows={3} value={editDetails} onChange={e => setEditDetails(e.target.value)} placeholder={strings.calPlaceholderDescription} />
            </label>
          </div>
        ) : (
          <>
            {hasTimed && (
              <div className={styles.infoRow}>
                <i className="fas fa-clock" aria-hidden="true" />
                <span>{event.time} &ndash; {event.endTime}</span>
              </div>
            )}
            {!hasTimed && (
              <div className={styles.infoRow}>
                <i className="fas fa-calendar" aria-hidden="true" />
                <span>{strings.calAllDay}</span>
              </div>
            )}
            {event.location && (
              <div className={styles.infoRow}>
                <i className="fas fa-location-dot" aria-hidden="true" />
                <span>{event.location}</span>
              </div>
            )}

            {(event.description || event.details) && (
              <div className={styles.detailsText}>{stripHtml(event.description || event.details)}</div>
            )}
          </>
        )}

        {/* ── Actions ── */}
        {isEditing ? (
          confirmUpdate ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span style={{ flex: 1, minWidth: 140, fontSize: 'var(--text-sm)', color: 'var(--color-ink-muted)' }}>
                Apply changes to &ldquo;{editTitle}&rdquo;?
              </span>
              <button className={styles.modalGhostBtn} type="button" onClick={() => setConfirmUpdate(false)}>No</button>
              <button className={styles.modalPrimaryBtn} type="button" onClick={handleUpdateConfirm}>Yes, Update</button>
            </div>
          ) : (
            <div className={styles.eventFormActions}>
              <button className={styles.modalGhostBtn} type="button" onClick={() => { setIsEditing(false); setConfirmUpdate(false) }}>
                {strings.cancel}
              </button>
              <button className={styles.modalPrimaryBtn} type="button" disabled={!canUpdate} onClick={() => setConfirmUpdate(true)}>
                <i className="fas fa-floppy-disk" aria-hidden="true" /> Update
              </button>
            </div>
          )
        ) : (
          confirmDelete ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span style={{ flex: 1, minWidth: 140, fontSize: 'var(--text-sm)', color: 'var(--color-ink-muted)' }}>
                {strings.calDeleteConfirmPrompt
                  ? strings.calDeleteConfirmPrompt.replace('{title}', event.title)
                  : <>Delete &ldquo;{event.title}&rdquo;? This cannot be undone.</>}
              </span>
              <button
                className={styles.modalGhostBtn}
                type="button"
                onClick={() => setConfirmDelete(false)}
              >
                {strings.cancel ?? 'Cancel'}
              </button>
              <button
                className={styles.modalDeleteBtn}
                type="button"
                onClick={() => { setConfirmDelete(false); onDeleteEvent(event.id); onClose() }}
              >
                <i className="fas fa-trash" aria-hidden="true" /> {strings.calDeleteConfirmYes ?? 'Yes, delete'}
              </button>
            </div>
          ) : (
            <div className={styles.modalActionsRow}>
              <button className={styles.modalDeleteBtn} type="button" onClick={() => setConfirmDelete(true)}>
                <i className="fas fa-trash" aria-hidden="true" />
                {strings.calDeleteEvent}
              </button>
            </div>
          )
        )}

      </div>
    </div>
  )
}
