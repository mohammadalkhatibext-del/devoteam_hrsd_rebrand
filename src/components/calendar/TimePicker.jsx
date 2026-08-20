/**
 * TimePicker — zero-dependency wheel picker.
 *
 * Fix: AM button ignored.
 *  - emit() was a stale closure — onChange captured at render time could be
 *    outdated, and period was read from pickRef which *is* up-to-date, but
 *    a defensive explicit-period path removes all ambiguity.
 *  - onChange is now stored in a stable ref so flush() never captures a
 *    stale callback regardless of when it's invoked.
 *  - flush(overridePeriod?) accepts an optional explicit period so
 *    handlePeriod never relies on pickRef timing.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import styles from './TimePicker.module.css'

// ─── helpers ──────────────────────────────────────────────────────────────────

function to12Parts(value24) {
  if (!value24) return { hour: '9', minute: '00', period: 'AM' }
  const [hRaw = '9', mRaw = '00'] = String(value24).split(':')
  let h = parseInt(hRaw, 10)
  if (!Number.isFinite(h)) h = 9
  const period = h >= 12 ? 'PM' : 'AM'
  const hour   = ((h + 11) % 12) + 1
  return { hour: String(hour), minute: String(mRaw).padStart(2, '0'), period }
}

function to24(hour, minute, period) {
  let h = parseInt(hour, 10)
  if (period === 'PM' && h !== 12) h += 12
  if (period === 'AM' && h === 12) h = 0
  return `${String(h).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
}

const HOURS   = Array.from({ length: 12 }, (_, i) => String(i + 1))
const MINUTES = Array.from({ length: 12 }, (_, i) => String(i * 5).padStart(2, '0'))
const ITEM_H  = 36

// ─── WheelColumn ──────────────────────────────────────────────────────────────

function WheelColumn({ items, seedValue, onPick, label }) {
  const listRef   = useRef(null)
  const snapTimer = useRef(null)
  const lastPick  = useRef(seedValue)

  // Seed scroll ONCE on mount
  useLayoutEffect(() => {
    const el  = listRef.current
    if (!el) return
    const idx = items.indexOf(seedValue)
    el.scrollTop = (idx < 0 ? 0 : idx) * ITEM_H
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const settle = () => {
    const el = listRef.current
    if (!el) return
    const raw  = el.scrollTop / ITEM_H
    const idx  = Math.floor(raw + 0.45)
    const safe = Math.max(0, Math.min(idx, items.length - 1))
    el.scrollTo({ top: safe * ITEM_H, behavior: 'smooth' })
    const picked = items[safe]
    if (picked !== lastPick.current) {
      lastPick.current = picked
      onPick(picked)
    }
  }

  const handleScroll = () => {
    clearTimeout(snapTimer.current)
    snapTimer.current = setTimeout(settle, 120)
  }

  const drag = useRef({ on: false, y0: 0, s0: 0 })
  const onTouchStart = (e) => {
    clearTimeout(snapTimer.current)
    drag.current = { on: true, y0: e.touches[0].clientY, s0: listRef.current.scrollTop }
  }
  const onTouchMove = (e) => {
    if (!drag.current.on) return
    e.preventDefault()
    listRef.current.scrollTop = drag.current.s0 + (drag.current.y0 - e.touches[0].clientY)
  }
  const onTouchEnd = () => { drag.current.on = false; settle() }

  const handleClick = (item) => {
    const idx = items.indexOf(item)
    listRef.current?.scrollTo({ top: idx * ITEM_H, behavior: 'smooth' })
    lastPick.current = item
    onPick(item)
  }

  return (
    <div className={styles.column} aria-label={label}>
      <div className={styles.fadeMask} />
      <ul
        ref={listRef}
        className={styles.list}
        onScroll={handleScroll}
        onTouchStart={onTouchStart}
        onTouchMove={onTouchMove}
        onTouchEnd={onTouchEnd}
        role="listbox"
        aria-label={label}
      >
        <li className={styles.spacer} aria-hidden="true" />
        {items.map((item) => (
          <li
            key={item}
            role="option"
            aria-selected={item === lastPick.current}
            className={styles.item}
            onClick={() => handleClick(item)}
          >
            {item}
          </li>
        ))}
        <li className={styles.spacer} aria-hidden="true" />
      </ul>
      <div className={styles.selector} aria-hidden="true" />
    </div>
  )
}

// ─── TimePicker ───────────────────────────────────────────────────────────────

export default function TimePicker({ value, onChange, ariaLabel }) {
  const { strings, isArabic } = useLanguage()
  const [open, setOpen]     = useState(false)
  const [period, setPeriod] = useState(() => to12Parts(value).period)
  const seedRef     = useRef(to12Parts(value))
  const pickRef     = useRef({ ...seedRef.current })
  const wrapRef     = useRef(null)
  const onChangeRef = useRef(onChange)
  const [mountKey, setMountKey] = useState(0)

  // Keep onChange ref always current — never a stale closure
  useEffect(() => { onChangeRef.current = onChange }, [onChange])

  // flush reads from pickRef but accepts an explicit period override so
  // handlePeriod doesn't need to rely on ref-write timing.
  const flush = (overridePeriod) => {
    const { hour, minute, period: refPeriod } = pickRef.current
    const p = overridePeriod !== undefined ? overridePeriod : refPeriod
    onChangeRef.current?.(to24(hour, minute, p))
  }

  const handleOpen = () => {
    const parts = to12Parts(value)
    seedRef.current = parts
    pickRef.current = { ...parts }
    setPeriod(parts.period)
    setMountKey((k) => k + 1)
    setOpen(true)
  }

  const handleHour   = (h) => { pickRef.current.hour   = h; flush() }
  const handleMinute = (m) => { pickRef.current.minute = m; flush() }
  const handlePeriod = (p) => {
    pickRef.current.period = p
    setPeriod(p)
    flush(p) // pass p explicitly — no ref timing risk
  }

  // Done is the explicit accept gesture, so it commits whatever the wheels are
  // showing. Without this, opening the picker and pressing Done straight away
  // threw away the highlighted default (9:00 AM): the field stayed on "Select
  // time" and the disabled Add Task button gave no clue why. Touching a wheel
  // already flushes live, so this only changes the accept-the-default case.
  const handleDone = () => {
    flush()
    setOpen(false)
  }

  useEffect(() => {
    if (!open) return
    const handler = (e) => { if (!wrapRef.current?.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  useEffect(() => {
    if (!open) return
    const handler = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [open])

  const displayValue = value
    ? (() => {
      const [hoursRaw = '9', minutesRaw = '00'] = String(value).split(':')
      let hours = Number.parseInt(hoursRaw, 10)
      const minutes = String(minutesRaw).padStart(2, '0')
      if (!Number.isFinite(hours)) hours = 9
      const d = new Date()
      d.setHours(hours, Number.parseInt(minutes, 10) || 0, 0, 0)
      try {
        // hour12 is explicit: calLocale is en-GB, whose default is 24-hour, so
        // the trigger rendered "09:00" for a value the 12-hour wheels had just
        // been used to pick, dropping the AM/PM the user selected.
        return new Intl.DateTimeFormat(strings.calLocale || 'en-US', {
          hour: 'numeric',
          minute: '2-digit',
          hour12: true,
        }).format(d)
      } catch {
        return `${String(hours).padStart(2,'0')}:${minutes}`
      }
    })()
    : ''

  const seed = seedRef.current

  return (
    <div ref={wrapRef} className={styles.wrap}>
      <button
        type="button"
        className={styles.trigger}
        aria-label={ariaLabel}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={open ? () => setOpen(false) : handleOpen}
      >
        <i className="fas fa-clock" aria-hidden="true" />
        <span>{displayValue || 'Select time'}</span>
      </button>

      {open && (
        <div className={styles.popover} role="dialog" aria-label="Time picker">
          <div className={styles.wheels}>
            <WheelColumn
              key={`h-${mountKey}`}
              items={HOURS}
              seedValue={seed.hour}
              onPick={handleHour}
              label="Hour"
            />
            <div className={styles.colon} aria-hidden="true">:</div>
            <WheelColumn
              key={`m-${mountKey}`}
              items={MINUTES}
              seedValue={seed.minute}
              onPick={handleMinute}
              label="Minute"
            />
            <div
              className={styles.periodToggle}
              role="group"
              aria-label={strings.calLocale || 'AM or PM'}
            >
              {['AM', 'PM'].map((p) => (
                <button
                  key={p}
                  type="button"
                  className={`${styles.periodBtn} ${period === p ? styles.periodBtnActive : ''}`}
                  aria-pressed={period === p}
                  onClick={() => handlePeriod(p)}
                >
                  {isArabic ? (p === 'AM' ? 'ص' : 'م') : p}
                </button>
              ))}
            </div>
          </div>
          <button type="button" className={styles.doneBtn} onClick={handleDone}>
            {strings.done || 'Done'}
          </button>
        </div>
      )}
    </div>
  )
}
