import { useState, useCallback, useEffect, useRef } from 'react'
import {
  listTasks      as apiListTasks,
  createTask     as apiCreateTask,
  updateTask     as apiUpdateTask,
  updateTaskStatus as apiUpdateTaskStatus,
  deleteTask     as apiDeleteTask,
} from '@/services/api'

// â”€â”€ Date helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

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

// Convert "HH:MM" (24-hour) â†’ "HH:MM AM/PM" for display and sorting.
function to12Hour(t) {
  if (!t) return ''
  if (/AM|PM/i.test(t)) return t
  const [hStr, mStr = '00'] = t.split(':')
  let hours = Number.parseInt(hStr, 10)
  if (!Number.isFinite(hours)) return t
  const period = hours >= 12 ? 'PM' : 'AM'
  const h12    = ((hours + 11) % 12) + 1
  return `${String(h12).padStart(2, '0')}:${mStr} ${period}`
}

// Convert "HH:MM AM/PM" â†’ "HH:MM" (24-hour) for backend storage.
function to24Hour(t12) {
  if (!t12) return ''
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

// â”€â”€ Sorting â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export function sortEventsByTime(events) {
  return [...events].sort((a, b) => {
    const aT = a.time || 'ZZ:ZZ'
    const bT = b.time || 'ZZ:ZZ'
    const a24 = to24Hour(aT)
    const b24 = to24Hour(bT)
    return a24.localeCompare(b24)
  })
}

// â”€â”€ Grid builders â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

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

function buildWeekDays(weekStart) {
  return Array.from({ length: 7 }, (_, i) => addDays(weekStart, i))
}

function buildMonthGrid(firstOfMonth) {
  const year = firstOfMonth.getFullYear()
  const month = firstOfMonth.getMonth()
  const firstDay = new Date(year, month, 1).getDay()
  const daysInMonth = new Date(year, month + 1, 0).getDate()
  const grid = []
  let day = 1 - firstDay
  for (let row = 0; row < 6 && day <= daysInMonth; row++) {
    for (let col = 0; col < 7; col++, day++) {
      grid.push(new Date(year, month, day))
    }
  }
  return grid
}

function getEventsForDate(events, date) {
  const ds = toDateStr(date)
  return events.filter(e => e.date === ds)
}

// Normalize a backend task row into the shape the calendar components expect.
function normalizeBackendTask(task) {
  return {
    id:          task.id,
    title:       task.title || '(No title)',
    date:        task.date,
    time:        to12Hour(task.time || ''),
    endTime:     to12Hour(task.endTime || ''),
    location:    task.location  || '',
    details:     task.details   || task.description || '',
    description: task.description || task.details || '',
    type:        'meeting',
    priority:    task.priority  || 'medium',
    status:      task.status    || 'todo',
  }
}

// â”€â”€ Hook â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export function useTasksCalendar() {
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

  const fetchedWindowRef = useRef({ start: null, end: null })
  // Monotonically-increasing counter — incremented before each fetch.
  // The response handler only applies its result if the counter hasn't changed
  // since the fetch started, discarding stale responses from concurrent calls.
  const fetchGenRef = useRef(0)

  // Loads the three-month window centred on `anchor`. The anchor is whatever
  // date the visible view is currently showing, not necessarily `currentMonth`.
  const fetchTasksAround = useCallback(async (anchor) => {
    const start = new Date(anchor.getFullYear(), anchor.getMonth() - 1, 1)
    const end   = new Date(anchor.getFullYear(), anchor.getMonth() + 2, 0)
    const startStr = toDateStr(start)
    const endStr   = toDateStr(end)

    const w = fetchedWindowRef.current
    if (w.start && w.start <= startStr && w.end >= endStr) return

    // Claim this generation — any in-flight fetch with a smaller generation
    // will see a mismatch on completion and discard its result.
    fetchGenRef.current += 1
    const myGen = fetchGenRef.current

    setEventsLoading(true)
    try {
      const res  = await apiListTasks(startStr, endStr)
      // Only apply the result if no newer fetch has started since we began.
      if (myGen !== fetchGenRef.current) return
      const raw  = res.data ?? []
      setEvents(sortEventsByTime(raw.map(normalizeBackendTask)))
      fetchedWindowRef.current = { start: startStr, end: endStr }
    } catch (err) {
      console.error('[Calendar] Failed to fetch tasks:', err)
    } finally {
      if (myGen === fetchGenRef.current) setEventsLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchedWindowRef.current = { start: null, end: null }
    fetchTasksAround(currentMonth)
  }, [currentMonth, fetchTasksAround])

  // Only Month view is anchored on `currentMonth`. Week view walks `weekStart`
  // and Today/Board walk `viewDay`, neither of which re-ran the fetch above,
  // so stepping past the window loaded at mount showed empty days for tasks
  // that exist and are visible in Month view (BUG-T03).
  const visibleAnchor =
    currentView === 'week'  ? weekStart :
    currentView === 'month' ? currentMonth :
    viewDay

  useEffect(() => {
    // Same month as `currentMonth` means the effect above already loaded a
    // window that covers this anchor - skip so mount does not fire twice.
    if (visibleAnchor.getFullYear() === currentMonth.getFullYear()
        && visibleAnchor.getMonth() === currentMonth.getMonth()) return
    // No window reset here: fetchTasksAround already no-ops when the requested
    // range is inside what is loaded, so returning to a visited week is free.
    fetchTasksAround(visibleAnchor)
  }, [visibleAnchor, currentMonth, fetchTasksAround])

  useEffect(() => {
    const handleRefresh = () => {
      fetchedWindowRef.current = { start: null, end: null }
      fetchTasksAround(currentMonth)
    }
    window.addEventListener('calendar:refresh', handleRefresh)
    return () => window.removeEventListener('calendar:refresh', handleRefresh)
  }, [currentMonth, fetchTasksAround])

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

  // â”€â”€ Create â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  const addEvent = useCallback(async (draft) => {
    const date    = draft?.date instanceof Date ? draft.date : today
    const dateStr = toDateStr(date)

    const tempId = buildEventId()
    const next = {
      id:          tempId,
      title:       String(draft?.title || 'Untitled task').trim(),
      date:        dateStr,
      time:        draft?.time    || '',
      endTime:     draft?.endTime || draft?.time || '',
      location:    String(draft?.location || '').trim(),
      details:     String(draft?.details || '').trim(),
      description: String(draft?.description || draft?.details || '').trim(),
      type:        draft?.type || 'meeting',
      priority:    draft?.priority || 'medium',
      status:      draft?.status   || 'todo',
    }
    setEvents(prev => sortEventsByTime([...prev, next]))

    try {
      const res = await apiCreateTask({
        title:       next.title,
        description: next.description,
        task_date:   dateStr,
        start_time:  to24Hour(next.time) || null,
        end_time:    to24Hour(next.endTime) || null,
        location:    next.location,
        priority:    next.priority,
        status:      next.status,
      })
      const realId = res.data?.id
      if (realId) {
        setEvents(prev => prev.map(e => e.id === tempId ? { ...e, id: realId } : e))
      }
      return next
    } catch (err) {
      console.error('[Calendar] Failed to create task:', err)
      setEvents(prev => prev.filter(e => e.id !== tempId))
      // Re-throw so the caller (TaskCreateModal) can keep its modal open and
      // surface a retry hint instead of silently dismissing the form.
      throw err
    }
  }, [today])

  // â”€â”€ Delete â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  const deleteEvent = useCallback(async (eventId) => {
    setEvents(prev => prev.filter(e => e.id !== eventId))
    setSelectedEvent(prev => {
      if (prev?.id !== eventId) return prev
      setOpenModal(modal => (modal === 'event' ? null : modal))
      return null
    })

    try {
      await apiDeleteTask(eventId)
    } catch (err) {
      console.error('[Calendar] Failed to delete task:', err)
      fetchedWindowRef.current = { start: null, end: null }
      fetchTasksAround(currentMonth)
    }
  }, [currentMonth, fetchTasksAround])

  // â”€â”€ Update â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  const updateEvent = useCallback(async (eventId, { title, time, endTime, location, details, date, priority }) => {
    setEvents(prev => sortEventsByTime(prev.map(e =>
      e.id === eventId
        ? {
            ...e,
            title,
            time: time || '',
            endTime: endTime || '',
            location,
            details,
            // The modal reads `event.description || event.details`, so mirroring
            // details into description here is what makes a saved description
            // edit show up without a page refresh.
            description: details,
            priority: priority || e.priority,
          }
        : e
    )))

    try {
      await apiUpdateTask(eventId, {
        title,
        description:  details,
        task_date:    date,
        start_time:   to24Hour(time) || '',
        end_time:     to24Hour(endTime) || '',
        location,
        priority:     priority || undefined,
      })
    } catch (err) {
      console.error('[Calendar] Failed to update task:', err)
      fetchedWindowRef.current = { start: null, end: null }
      fetchTasksAround(currentMonth)
    }
  }, [currentMonth, fetchTasksAround])

  // â”€â”€ Status update (board drag) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  const updateTaskStatus = useCallback(async (taskId, newStatus) => {
    // Snapshot the previous status so we can roll back precisely on failure —
    // a full refetch works but visibly delays the snap-back; restoring the
    // single field is instantaneous.
    let prevStatus = null
    setEvents(prev => prev.map(e => {
      if (e.id === taskId) {
        prevStatus = e.status
        return { ...e, status: newStatus }
      }
      return e
    }))

    try {
      await apiUpdateTaskStatus(taskId, newStatus)
    } catch (err) {
      console.error('[Calendar] Failed to update task status:', err)
      setEvents(prev => prev.map(e =>
        e.id === taskId ? { ...e, status: prevStatus ?? e.status } : e
      ))
      throw err
    }
  }, [])

  // â”€â”€ Modal management â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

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
    addEvent, deleteEvent, updateEvent, updateTaskStatus,
    viewDay,
    isSameDay,
    getEventsForDate: (date) => sortEventsByTime(getEventsForDate(events, date)),
    getWeekDays:  () => buildWeekDays(weekStart),
    getMonthGrid: () => buildMonthGrid(currentMonth),
  }
}
