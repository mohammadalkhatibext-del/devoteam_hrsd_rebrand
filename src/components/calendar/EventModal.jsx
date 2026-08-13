import { useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import { taskDescriptionToText } from '@/utils/taskDescription'

// Old name kept; the helper now also unwraps the block-editor JSON shape.
function stripHtml(raw) {
  return taskDescriptionToText(raw)
}

function to24Hour(t12) {
  if (!t12) return '09:00'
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
  const [hStr, mStr = '00'] = String(t24 || '09:00').split(':')
  let h = parseInt(hStr, 10)
  if (!isFinite(h)) h = 9
  const period = h >= 12 ? 'PM' : 'AM'
  const h12 = ((h + 11) % 12) + 1
  return `${String(h12).padStart(2, '0')}:${mStr} ${period}`
}

function parseDate(value) {
  const [year, month, day] = String(value || '').split('-').map(Number)
  if (!year || !month || !day) return null
  return new Date(year, month - 1, day)
}

function timeToMinutes(value) {
  const [hours = '00', minutes = '00'] = String(value || '').split(':')
  const h = Number.parseInt(hours, 10)
  const m = Number.parseInt(minutes, 10)
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null
  return h * 60 + m
}

function minutesToTime(totalMinutes) {
  const normalized = ((totalMinutes % 1440) + 1440) % 1440
  const hours = Math.floor(normalized / 60)
  const minutes = normalized % 60
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`
}

function addMinutes(value, minutes) {
  const base = timeToMinutes(value)
  if (base == null) return value
  return minutesToTime(base + minutes)
}

export default function EventModal({ event, onClose, onDeleteEvent, onUpdateEvent }) {
  const { strings } = useLanguage()
  const typeLabel = event.type === 'meeting' ? strings.calTypeMeeting : strings.calTypeMilestone

  const [confirmDelete, setConfirmDelete] = useState(false)
  const [isEditing, setIsEditing]         = useState(false)
  const [confirmUpdate, setConfirmUpdate] = useState(false)
  const [saveError, setSaveError]         = useState('')

  const [editTitle, setEditTitle]         = useState(event.title)
  const [editDate, setEditDate]           = useState(event.date)
  const [editType, setEditType]           = useState(event.type)
  const [editTime, setEditTime]           = useState(to24Hour(event.time))
  const [editEndTime, setEditEndTime]     = useState(to24Hour(event.endTime))
  const [editLocation, setEditLocation]   = useState(event.location || '')
  const [editAttendees, setEditAttendees] = useState((event.attendees || []).join(', '))
  const [editDetails, setEditDetails]     = useState(stripHtml(event.details))

  const canUpdate = editTitle.trim().length > 0 && editTime && editEndTime

  function startEdit() {
    setSaveError('')
    setEditTitle(event.title)
    setEditDate(event.date)
    setEditType(event.type)
    setEditTime(to24Hour(event.time))
    setEditEndTime(to24Hour(event.endTime))
    setEditLocation(event.location || '')
    setEditAttendees((event.attendees || []).join(', '))
    setEditDetails(stripHtml(event.details))
    setConfirmDelete(false)
    setIsEditing(true)
  }

  async function handleUpdateConfirm() {
    const attendeeList = editAttendees.split(',').map(s => s.trim()).filter(Boolean)
    if (!parseDate(editDate)) {
      setSaveError(strings.calUpdateFailed)
      return
    }
    try {
      await onUpdateEvent(event.id, {
        title:     editTitle.trim(),
        time:      to12Hour(editTime),
        endTime:   to12Hour(editEndTime),
        location:  editLocation.trim(),
        attendees: attendeeList,
        details:   editDetails.trim(),
        date:      editDate,
        type:      editType,
      })
      setIsEditing(false)
      setConfirmUpdate(false)
      onClose()
    } catch (err) {
      setSaveError(err?.message || strings.calUpdateFailed)
      setConfirmUpdate(false)
    }
  }

  return (
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal}>

        {/* ── Header ── */}
        <div className={styles.modalHeader}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, flex: 1, minWidth: 0 }}>
            <span className={`${styles.badge} ${styles[event.type]}`}>
              <i className={`fas fa-${event.type === 'meeting' ? 'handshake' : 'flag'}`} />
              {typeLabel}
            </span>
            {isEditing ? (
              <input
                className={styles.eventInput}
                value={editTitle}
                onChange={e => setEditTitle(e.target.value)}
                placeholder="Event title"
                style={{ fontSize: 'var(--text-base)' }}
              />
            ) : (
              <h2 className={styles.modalTitle}>{event.title}</h2>
            )}
          </div>
          <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
            {!isEditing && (
              <button className={styles.closeBtn} type="button" onClick={startEdit} title="Edit event" aria-label="Edit event">
                <i className="fas fa-pencil" aria-hidden="true" />
              </button>
            )}
            <button className={styles.closeBtn} onClick={onClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}><i className="fas fa-xmark" aria-hidden="true" /></button>
          </div>
        </div>

        {/* ── Edit form / View details ── */}
        {isEditing ? (
          <div className={styles.eventForm}>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldDate}</span>
              <input className={styles.eventInput} type="date" value={editDate} onChange={e => setEditDate(e.target.value)} />
            </label>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldType}</span>
              <select className={styles.eventInput} value={editType} onChange={e => setEditType(e.target.value)}>
                <option value="meeting">{strings.calTypeMeeting}</option>
                <option value="milestone">{strings.calTypeMilestone}</option>
              </select>
            </label>
            <div className={styles.eventTimeGrid}>
              <label className={styles.eventField}>
                <span className={styles.eventLabel}>{strings.calFieldStart}</span>
                <input
                  className={styles.eventInput}
                  type="time"
                  value={editTime}
                  onChange={e => {
                    setEditTime(e.target.value)
                    setSaveError('')
                  }}
                />
              </label>
              <label className={styles.eventField}>
                <span className={styles.eventLabel}>{strings.calFieldEnd}</span>
                <input
                  className={styles.eventInput}
                  type="time"
                  value={editEndTime}
                  onChange={e => {
                    const next = e.target.value
                    setEditEndTime(next)
                    setSaveError('')
                  }}
                />
              </label>
            </div>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldLocation}</span>
              <input className={styles.eventInput} value={editLocation} onChange={e => setEditLocation(e.target.value)} placeholder={strings.calPlaceholderLocation} />
            </label>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldAttendees}</span>
              <input className={styles.eventInput} value={editAttendees} onChange={e => setEditAttendees(e.target.value)} placeholder={strings.calPlaceholderAttendees} />
            </label>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldDetails}</span>
              <textarea className={styles.eventTextarea} rows={3} value={editDetails} onChange={e => setEditDetails(e.target.value)} placeholder={strings.calPlaceholderDetails} />
            </label>
          </div>
        ) : (
          <>
            <div className={styles.infoRow}>
              <i className="fas fa-clock" aria-hidden="true" />
              <span>{event.time} &ndash; {event.endTime}</span>
            </div>
            <div className={styles.infoRow}>
              <i className="fas fa-location-dot" aria-hidden="true" />
              <span>{event.location}</span>
            </div>
            {event.attendees?.length > 0 && (
              <div className={styles.infoRow}>
                <i className="fas fa-users" aria-hidden="true" />
                <div className={styles.attendeeList}>
                  {event.attendees.map((a, i) => (
                    <span key={i} className={styles.attendeePill}>{a}</span>
                  ))}
                </div>
              </div>
            )}
            {event.details && (
              <div className={styles.detailsText}>{stripHtml(event.details)}</div>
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
              {saveError && (
                <span style={{ flexBasis: '100%', color: 'var(--color-error)', fontSize: 'var(--text-xs, 0.75rem)' }}>
                  {saveError}
                </span>
              )}
              <button className={styles.modalGhostBtn} type="button" onClick={() => { setIsEditing(false); setConfirmUpdate(false) }}>
                {strings.cancel}
              </button>
              <button className={styles.modalPrimaryBtn} type="button" disabled={!canUpdate} onClick={() => setConfirmUpdate(true)}>
                <i className="fas fa-floppy-disk" aria-hidden="true" /> Update Event
              </button>
            </div>
          )
        ) : (
          confirmDelete ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span style={{ flex: 1, minWidth: 140, fontSize: 'var(--text-sm)', color: 'var(--color-ink-muted)' }}>
                Permanently delete &ldquo;{event.title}&rdquo;?
              </span>
              <button className={styles.modalGhostBtn} type="button" onClick={() => setConfirmDelete(false)}>No</button>
              <button className={styles.modalDeleteBtn} type="button" onClick={() => { onDeleteEvent(event.id); onClose() }}>Yes, Delete</button>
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
