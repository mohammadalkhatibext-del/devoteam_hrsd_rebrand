import { useMemo, useState } from 'react'
import styles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import TimePicker from '@/components/calendar/TimePicker'

function toTwelveHour(value) {
  if (!value) return ''
  const [hoursRaw = '09', minutes = '00'] = String(value).split(':')
  let hours = Number.parseInt(hoursRaw, 10)
  if (!Number.isFinite(hours)) hours = 9

  const period = hours >= 12 ? 'PM' : 'AM'
  const normalized = ((hours + 11) % 12) + 1
  return `${String(normalized).padStart(2, '0')}:${minutes} ${period}`
}

function toMinutes(t24) {
  if (!t24) return null
  const [hRaw, mRaw] = String(t24).split(':')
  const h = Number.parseInt(hRaw, 10)
  const m = Number.parseInt(mRaw, 10)
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null
  return h * 60 + m
}

export default function TaskCreateModal({ day, onClose, onCreate }) {
  const { strings } = useLanguage()
  const [title, setTitle] = useState('')
  const [priority, setPriority] = useState('medium')
  const [hasTime, setHasTime] = useState(false)
  const [time, setTime] = useState('')
  const [endTime, setEndTime] = useState('')
  const [location, setLocation] = useState('')
  const [description, setDescription] = useState('')

  const dayLabel = useMemo(() => day.toLocaleDateString(strings.calLocale, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  }), [day, strings.calLocale])

  const timeError = hasTime && time && endTime && toMinutes(endTime) <= toMinutes(time)
  const canCreate = title.trim().length > 0 && (!hasTime || !!time) && !timeError

  const [confirmDraft, setConfirmDraft] = useState(null)
  const [submitError, setSubmitError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const handleCreate = (e) => {
    e.preventDefault()
    if (!canCreate) return
    setSubmitError('')
    setConfirmDraft({
      date: day,
      title: title.trim(),
      type: 'meeting',
      priority,
      status: 'todo',
      time: hasTime && time ? toTwelveHour(time) : '',
      endTime: hasTime && endTime ? toTwelveHour(endTime) : '',
      location: location.trim(),
      description: description.trim(),
      details: description.trim(),
    })
  }

  const handleConfirmCreate = async () => {
    if (isSubmitting) return
    setSubmitError('')
    setIsSubmitting(true)
    try {
      // onCreate is async; awaiting lets us detect failure so the modal stays
      // open with the user's data intact instead of closing on an error they
      // never see (TC-08-01).
      await onCreate(confirmDraft)
      onClose()
    } catch (err) {
      setSubmitError(
        strings.calCreateFailed
          ?? (strings.calLocale?.startsWith('ar')
            ? 'تعذّر إنشاء المهمة. يُرجى المحاولة مرة أخرى.'
            : 'Failed to create task. Please try again.')
      )
      // Drop back to the form (out of the confirm step) so the user can edit
      // and re-submit without a second click on Cancel.
      setConfirmDraft(null)
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div className={styles.overlay} onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal}>
        <div className={styles.modalHeader}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <h2 className={styles.modalTitle}>{strings.calAddTask}</h2>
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

          {/* Priority selector */}
          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldPriority}</span>
            <div className={styles.prioritySelector}>
              {['high', 'medium', 'low'].map(p => (
                <button
                  key={p}
                  type="button"
                  className={`${styles.priorityOption} ${priority === p ? styles.priorityOptionActive : ''}`}
                  onClick={() => setPriority(p)}
                >
                  <span className={`${styles.priorityDot} ${styles[`priority${p.charAt(0).toUpperCase() + p.slice(1)}`]}`} />
                  {p === 'high' ? strings.calPriorityHigh : p === 'medium' ? strings.calPriorityMedium : strings.calPriorityLow}
                </button>
              ))}
            </div>
          </label>

          <label className={styles.eventField}>
            <span className={styles.eventLabel}>{strings.calFieldDescription}</span>
            <textarea
              className={styles.eventTextarea}
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder={strings.calPlaceholderDescription}
            />
          </label>

          {/* Time toggle */}
          <div className={styles.timeToggleRow}>
            <label className={styles.toggleLabel}>
              <input
                type="checkbox"
                checked={hasTime}
                onChange={(e) => setHasTime(e.target.checked)}
                className={styles.toggleCheckbox}
              />
              <span className={styles.toggleSwitch} />
              <span>{strings.calTimeOptional}</span>
            </label>
          </div>

          {hasTime && (
            <>
              <div className={styles.eventTimeGrid}>
                <label className={styles.eventField}>
                  <span className={styles.eventLabel}>{strings.calFieldStart}</span>
                  <TimePicker value={time} onChange={setTime} ariaLabel={strings.calFieldStart} />
                </label>
                <label className={styles.eventField}>
                  <span className={styles.eventLabel}>{strings.calFieldEnd}</span>
                  <TimePicker value={endTime} onChange={setEndTime} ariaLabel={strings.calFieldEnd} />
                </label>
              </div>
              {timeError && (
                <p style={{ margin: '4px 0 0', fontSize: 'var(--text-sm)', color: 'var(--color-error)' }}>
                  {strings.calEndTimeError}
                </p>
              )}
            </>
          )}

          {hasTime && (
            <label className={styles.eventField}>
              <span className={styles.eventLabel}>{strings.calFieldLocation}</span>
              <input
                className={styles.eventInput}
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder={strings.calPlaceholderLocation}
              />
            </label>
          )}

          {submitError && (
            <p
              role="alert"
              style={{
                margin: '4px 0 0',
                fontSize: 'var(--text-sm)',
                color: 'var(--color-error)',
              }}
            >
              {submitError}
            </p>
          )}

          <div className={styles.eventFormActions}>
            {confirmDraft ? (
              <>
                <span style={{ flex: 1, fontSize: 'var(--text-sm)', color: 'var(--color-ink-muted)', alignSelf: 'center' }}>
                  {strings.calConfirmAddQuestion.replace('{title}', confirmDraft.title)}
                </span>
                <button type="button" className={styles.modalGhostBtn} onClick={onClose} disabled={isSubmitting}>
                  {strings.calConfirmNo}
                </button>
                <button type="button" className={styles.modalPrimaryBtn} onClick={handleConfirmCreate} disabled={isSubmitting}>
                  <i className={`fas ${isSubmitting ? 'fa-spinner fa-spin' : 'fa-check'}`} aria-hidden="true" /> {strings.calConfirmYesAdd}
                </button>
              </>
            ) : (
              <>
                <button type="button" className={styles.modalGhostBtn} onClick={onClose}>{strings.cancel}</button>
                <button type="submit" className={styles.modalPrimaryBtn} disabled={!canCreate || isSubmitting}>
                  <i className="fas fa-plus" aria-hidden="true" />
                  {strings.calAddTask}
                </button>
              </>
            )}
          </div>
        </form>
      </div>
    </div>
  )
}
