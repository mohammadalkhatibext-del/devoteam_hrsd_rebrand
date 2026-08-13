import { useMemo, useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'

function toTwelveHour(value) {
  const [hoursRaw = '09', minutes = '00'] = String(value || '09:00').split(':')
  let hours = Number.parseInt(hoursRaw, 10)
  if (!Number.isFinite(hours)) hours = 9

  const period = hours >= 12 ? 'PM' : 'AM'
  const normalized = ((hours + 11) % 12) + 1
  return `${String(normalized).padStart(2, '0')}:${minutes} ${period}`
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function parseAttendees(raw) {
  return raw.split(',').map(s => s.trim()).filter(Boolean)
}

function attendeesValid(raw) {
  const list = parseAttendees(raw)
  return list.length === 0 || list.every(e => EMAIL_RE.test(e))
}

export default function CreateEventModal({ day, onClose, onCreate }) {
  const { strings } = useLanguage()
  const [title, setTitle] = useState('')
  const [type, setType] = useState('meeting')
  const [time, setTime] = useState('09:00')
  const [endTime, setEndTime] = useState('09:30')
  const [location, setLocation] = useState('')
  const [attendees, setAttendees] = useState('')
  const [details, setDetails] = useState('')
  const [submitError, setSubmitError] = useState('')

  const dayLabel = useMemo(() => day.toLocaleDateString(strings.calLocale, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  }), [day, strings.calLocale])

  const attendeesOk = attendeesValid(attendees)
  const canCreate = title.trim().length > 0 && time && endTime && attendeesOk

  const [confirmDraft, setConfirmDraft] = useState(null)

  const handleCreate = (e) => {
    e.preventDefault()
    if (!canCreate) return
    setSubmitError('')
    setConfirmDraft({
      date: day,
      title: title.trim(),
      type,
      time: toTwelveHour(time),
      endTime: toTwelveHour(endTime),
      location: location.trim(),
      details: details.trim(),
      attendees: parseAttendees(attendees),
    })
  }

  const handleConfirmCreate = async () => {
    if (!confirmDraft) return
    try {
      await onCreate(confirmDraft)
      setConfirmDraft(null)
      onClose()
    } catch (err) {
      setSubmitError(err?.message || strings.calCreateFailed)
      setConfirmDraft(null)
    }
  }

  return (
    <div className={styles.overlay} onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal}>
        <div className={styles.modalHeader}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <h2 className={styles.modalTitle}>{strings.calAddEvent}</h2>
            <span className={styles.meetingMeta}>{dayLabel}</span>
          </div>
          <button className={styles.closeBtn} onClick={onClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}><i className="fas fa-xmark" aria-hidden="true" /></button>
        </div>

        <form className={styles.eventForm} onSubmit={handleCreate}>
          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldTitle}</span>
            <input
              className={styles.eventInput}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={strings.calPlaceholderTitle}
            />
          </label>

          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldType}</span>
            <select className={styles.eventInput} value={type} onChange={(e) => setType(e.target.value)}>
              <option value="meeting">{strings.calTypeMeeting}</option>
              <option value="milestone">{strings.calTypeMilestone}</option>
            </select>
          </label>

          <div className={styles.eventTimeGrid}>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldStart}</span>
              <input className={styles.eventInput} type="time" value={time} onChange={(e) => setTime(e.target.value)} />
            </label>
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldEnd}</span>
              <input className={styles.eventInput} type="time" value={endTime} onChange={(e) => setEndTime(e.target.value)} />
            </label>
          </div>

          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldLocation}</span>
            <input
              className={styles.eventInput}
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder={strings.calPlaceholderLocation}
            />
          </label>

          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldAttendees}</span>
            <input
              className={styles.eventInput}
              value={attendees}
              onChange={(e) => setAttendees(e.target.value)}
              placeholder={strings.calPlaceholderAttendees}
            />
            {attendees && !attendeesOk && (
              <span style={{ color: 'var(--color-error)', fontSize: 'var(--text-xs, 0.75rem)', marginTop: 4 }}>
                {strings.calAttendeesError}
              </span>
            )}
          </label>

          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldDetails}</span>
            <textarea
              className={styles.eventTextarea}
              rows={4}
              value={details}
              onChange={(e) => setDetails(e.target.value)}
              placeholder={strings.calPlaceholderDetails}
            />
          </label>

          <div className={styles.eventFormActions}>
            {submitError && (
              <span style={{ flexBasis: '100%', color: 'var(--color-error)', fontSize: 'var(--text-xs, 0.75rem)' }}>
                {submitError}
              </span>
            )}
            {confirmDraft ? (
              <>
                <span style={{ flex: 1, fontSize: 'var(--text-sm)', color: 'var(--color-ink-muted)', alignSelf: 'center' }}>
                  {strings.calConfirmAddQuestion.replace('{title}', confirmDraft.title)}
                </span>
                <button type="button" className={styles.modalGhostBtn} onClick={onClose}>{strings.calConfirmNo}</button>
                <button type="button" className={styles.modalPrimaryBtn} onClick={handleConfirmCreate}>
                  <i className="fas fa-check" aria-hidden="true" /> {strings.calConfirmYesAdd}
                </button>
              </>
            ) : (
              <>
                <button type="button" className={styles.modalGhostBtn} onClick={onClose}>{strings.cancel}</button>
                <button type="submit" className={styles.modalPrimaryBtn} disabled={!canCreate}>
                  <i className="fas fa-plus" aria-hidden="true" />
                  {strings.calAddEvent}
                </button>
              </>
            )}
          </div>
        </form>
      </div>
    </div>
  )
}
