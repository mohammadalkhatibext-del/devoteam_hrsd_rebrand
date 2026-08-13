import { useState, useCallback, useEffect, useRef } from 'react'
import { getSchedulerEvents, createSchedulerEvent, deleteSchedulerEvent, updateSchedulerEvent, getApiErrorMessage } from '@/services/api'

// ── Date helpers ──────────────────────────────────────────────────────────────

export function isSameDay(a, b) {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth()    === b.getMonth()    &&
    a.getDate()     === b.getDate()
  )
}

function toDateStr(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function buildEventId() {
  return `evt-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

// Convert "HH:MM" (24-hour) → "HH:MM AM/PM" for display and sorting.
// Already-converted strings pass through unchanged.
function to12Hour(t) {
  if (!t) return ''
  if (/AM|PM/i.test(t)) return t
  const [hStr, mStr = '00'] = t.split(':')
  const h = parseInt(hStr, 10)
  if (isNaN(h)) return t
  const period = h < 12 ? 'AM' : 'PM'
  const h12 = h % 12 || 12
  return `${String(h12).padStart(2, '0')}:${mStr} ${period}`
}

// Convert "HH:MM AM/PM" → "HH:MM" (24-hour) for ISO datetime construction.
function to24Hour(t12) {
  if (!t12) return '00:00'
  if (!/AM|PM/i.test(t12)) return t12
  const match = t12.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i)
  if (!match) return t12
  let h = parseInt(match[1], 10)
  const m = match[2]
  const period = match[3].toUpperCase()
  if (period === 'PM' && h !== 12) h += 12
  if (period === 'AM' && h === 12) h = 0
  return `${String(h).padStart(2, '0')}:${m}`
}

export function timeLabelToMinutes(label) {
  const value = String(label || '').trim()
  if (!value) return Number.POSITIVE_INFINITY

  // 12-hour format: "09:00 AM"
  const match12 = value.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i)
  if (match12) {
    let hours = parseInt(match12[1], 10)
    const minutes = parseInt(match12[2], 10)
    const period = match12[3].toUpperCase()
    if (period === 'PM' && hours !== 12) hours += 12
    if (period === 'AM' && hours === 12) hours = 0
    return hours * 60 + minutes
  }

  // 24-hour format: "09:00"
  const match24 = value.match(/^(\d{1,2}):(\d{2})$/)
  if (match24) {
    return parseInt(match24[1], 10) * 60 + parseInt(match24[2], 10)
  }

  return Number.POSITIVE_INFINITY
}

export function sortEventsByTime(items) {
  return [...items].sort((a, b) => {
    const diff = timeLabelToMinutes(a.time) - timeLabelToMinutes(b.time)
    if (diff !== 0) return diff
    return String(a.title || '').localeCompare(String(b.title || ''))
  })
}

function getEventsForDate(events, date) {
  const str = toDateStr(date)
  return events.filter(e => e.date === str)
}

function getWeekStart(date) {
  const d = new Date(date)
  d.setDate(d.getDate() - d.getDay())
  d.setHours(0, 0, 0, 0)
  return d
}

function addDays(date, n) {
  const d = new Date(date)
  d.setDate(d.getDate() + n)
  return d
}

function addMonths(date, n) {
  return new Date(date.getFullYear(), date.getMonth() + n, 1)
}

export function buildWeekDays(weekStart) {
  return Array.from({ length: 7 }, (_, i) => addDays(weekStart, i))
}

export function buildMonthGrid(monthDate) {
  const year  = monthDate.getFullYear()
  const month = monthDate.getMonth()
  const firstDay = new Date(year, month, 1)
  const lastDay  = new Date(year, month + 1, 0)

  const gridStart = new Date(firstDay)
  gridStart.setDate(1 - firstDay.getDay())

  const gridEnd = new Date(lastDay)
  gridEnd.setDate(lastDay.getDate() + (6 - lastDay.getDay()))

  const days = []
  const cur = new Date(gridStart)
  while (cur <= gridEnd) {
    days.push(new Date(cur))
    cur.setDate(cur.getDate() + 1)
  }
  return days
}

// Normalize a backend event (from /schedulingagent/api/events) into the
// shape the calendar components expect.
function normalizeBackendEvent(ev) {
  return {
    id:        ev.id,
    title:     ev.title || '(No title)',
    date:      ev.date,               // already "YYYY-MM-DD"
    time:      to12Hour(ev.time),     // backend sends "HH:MM" 24-hour
    endTime:   to12Hour(ev.endTime),
    location:  ev.location  || '',
    attendees: ev.attendees || [],
    details:   ev.details   || '',
    type:      ev.isAllDay  ? 'milestone' : 'meeting',
  }
}

// ── Hook ─────────────────────────────────────────────────────────────────────

export function useCalendar() {
  const today = new Date()
  today.setHours(0, 0, 0, 0)

  const [currentView, setCurrentView]     = useState('today')
  const [weekStart, setWeekStart]         = useState(() => getWeekStart(today))
  const [currentMonth, setCurrentMonth]   = useState(() => new Date(today.getFullYear(), today.getMonth(), 1))
  const [selectedEvent, setSelectedEvent] = useState(null)
  const [selectedDay, setSelectedDay]     = useState(null)
  const [openModal, setOpenModal]         = useState(null)
  const [events, setEvents]               = useState([])
  const [eventsLoading, setEventsLoading] = useState(true)
  const [viewDay, setViewDay]             = useState(() => { const d = new Date(); d.setHours(0,0,0,0); return d })

  // Tracks the already-fetched window so we don't re-request the same range.
  const fetchedWindowRef = useRef({ start: null, end: null })

  const fetchEventsForMonth = useCallback(async (month) => {
    // Fetch prev month + current month + next month to cover navigation.
    const start = new Date(month.getFullYear(), month.getMonth() - 1, 1)
    const end   = new Date(month.getFullYear(), month.getMonth() + 2, 0) // last day of next month
    const startStr = toDateStr(start)
    const endStr   = toDateStr(end)

    const w = fetchedWindowRef.current
    if (w.start && w.start <= startStr && w.end >= endStr) return

    setEventsLoading(true)
    try {
      const res  = await getSchedulerEvents(startStr, endStr)
      const raw  = res.data ?? []
      setEvents(sortEventsByTime(raw.map(normalizeBackendEvent)))
      fetchedWindowRef.current = { start: startStr, end: endStr }
    } catch (err) {
      console.error('[Calendar] Failed to fetch events:', err)
    } finally {
      setEventsLoading(false)
    }
  }, [])

  // Refetch whenever the visible month changes.
  useEffect(() => {
    fetchedWindowRef.current = { start: null, end: null } // force refetch on month change
    fetchEventsForMonth(currentMonth)
  }, [currentMonth, fetchEventsForMonth])

  // Reactive refresh: re-fetch when the scheduler agent mutates the calendar.
  useEffect(() => {
    const handleRefresh = () => {
      fetchedWindowRef.current = { start: null, end: null }
      fetchEventsForMonth(currentMonth)
    }
    window.addEventListener('calendar:refresh', handleRefresh)
    return () => window.removeEventListener('calendar:refresh', handleRefresh)
  }, [currentMonth, fetchEventsForMonth])

  const navigate = useCallback((direction, unit) => {
    if (unit === 'week') {
      setWeekStart(prev => addDays(prev, direction * 7))
    } else {
      setCurrentMonth(prev => addMonths(prev, direction))
    }
  }, [])

  const navigateDay = useCallback((direction) => {
    setViewDay(prev => {
      const next = new Date(prev)
      next.setDate(next.getDate() + direction)
      next.setHours(0, 0, 0, 0)
      return next
    })
  }, [])

  const setView = useCallback((view) => {
    setCurrentView(view)
    if (view === 'today') {
      const d = new Date(); d.setHours(0, 0, 0, 0)
      setViewDay(d)
      setCurrentMonth(new Date(d.getFullYear(), d.getMonth(), 1))
    }
  }, [])

  const openEventModal    = useCallback((event) => { setSelectedEvent(event); setOpenModal('event') }, [])
  const openDayModal      = useCallback((day)   => { setSelectedDay(day);     setOpenModal('dayAction') }, [])
  const openCreateModal   = useCallback((day)   => { setSelectedDay(day);     setOpenModal('createEvent') }, [])
  const openMeetingsModal = useCallback(() => setOpenModal('meetings'), [])

  const addEvent = useCallback(async (draft) => {
    const date    = draft?.date instanceof Date ? draft.date : today
    const dateStr = toDateStr(date)

    // Optimistically add to the UI with a temp id.
    const tempId = buildEventId()
    const next = {
      id:        tempId,
      title:     String(draft?.title || 'Untitled meeting').trim(),
      date:      dateStr,
      time:      draft?.time    || '09:00 AM',
      endTime:   draft?.endTime || draft?.time || '09:30 AM',
      location:  String(draft?.location || '').trim(),
      attendees: Array.isArray(draft?.attendees) ? draft.attendees : [],
      details:   String(draft?.details || '').trim(),
      type:      draft?.type === 'milestone' ? 'milestone' : 'meeting',
    }
    setEvents(prev => sortEventsByTime([...prev, next]))

    // Persist to backend.
    const startIso = `${dateStr}T${to24Hour(next.time)}:00`
    const endIso   = `${dateStr}T${to24Hour(next.endTime)}:00`
    try {
      const res    = await createSchedulerEvent(next.title, startIso, endIso, next.details || '', next.attendees, next.location)
      const realId = res.data?.id
      if (realId) {
        setEvents(prev => prev.map(e => e.id === tempId ? { ...e, id: realId } : e))
      }
    } catch (err) {
      console.error('[Calendar] Failed to create event:', err)
      setEvents(prev => prev.filter(e => e.id !== tempId))
      throw new Error(getApiErrorMessage(err, 'Could not create the event. Please try again.'))
    }

    return next
  }, [today])

  const deleteEvent = useCallback(async (eventId) => {
    // Optimistic removal.
    setEvents(prev => prev.filter(e => e.id !== eventId))
    setSelectedEvent(prev => {
      if (prev?.id !== eventId) return prev
      setOpenModal(modal => (modal === 'event' ? null : modal))
      return null
    })

    // Persist to backend.
    try {
      await deleteSchedulerEvent(eventId)
    } catch (err) {
      console.error('[Calendar] Failed to delete event:', err)
      // On failure, refetch so the UI stays consistent with the server.
      fetchedWindowRef.current = { start: null, end: null }
      fetchEventsForMonth(currentMonth)
    }
  }, [currentMonth, fetchEventsForMonth])

  const updateEvent = useCallback(async (eventId, { title, time, endTime, location, attendees, details, date, type }) => {
    const targetDate = date || events.find(e => e.id === eventId)?.date
    const startIso = time !== undefined && targetDate ? `${targetDate}T${to24Hour(time)}:00` : undefined
    const endIso   = endTime !== undefined && targetDate ? `${targetDate}T${to24Hour(endTime)}:00` : undefined
    setEvents(prev => sortEventsByTime(prev.map(e =>
      e.id === eventId ? { ...e, title, time, endTime, location, attendees, details, date: targetDate || e.date, type: type || e.type } : e
    )))
    try {
      await updateSchedulerEvent(eventId, {
        summary: title,
        startTime: startIso,
        endTime: endIso,
        location,
        attendees,
        description: details,
      })
      window.dispatchEvent(new CustomEvent('calendar:refresh'))
    } catch (err) {
      console.error('[Calendar] Failed to update event:', err)
      fetchedWindowRef.current = { start: null, end: null }
      fetchEventsForMonth(currentMonth)
      throw new Error(getApiErrorMessage(err, 'Could not save your event changes. Please try again.'))
    }
  }, [currentMonth, events, fetchEventsForMonth])

  const closeModal = useCallback(() => {
    setOpenModal(null)
    setSelectedEvent(null)
    setSelectedDay(null)
  }, [])

  return {
    today, currentView, weekStart, currentMonth,
    selectedEvent, selectedDay, openModal,
    events, eventsLoading,
    navigate, navigateDay, setView,
    openEventModal, openDayModal, openCreateModal, openMeetingsModal, closeModal,
    addEvent, deleteEvent, updateEvent,
    viewDay,
    isSameDay,
    getEventsForDate: (date) => sortEventsByTime(getEventsForDate(events, date)),
    getWeekDays:  () => buildWeekDays(weekStart),
    getMonthGrid: () => buildMonthGrid(currentMonth),
  }
}
