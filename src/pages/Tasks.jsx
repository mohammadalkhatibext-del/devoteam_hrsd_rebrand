import { useCallback, useState } from 'react'
import { Link } from 'react-router-dom'
import styles from '@/app/calendar/page.module.css'
import { useTasksCalendar } from '@/hooks/useTasksCalendar'
import { useErrorToast } from '@/hooks/useErrorToast'
import { useLanguage } from '@/context/LanguageContext'
import ErrorToast from '@/components/common/ErrorToast'
import TaskTodayView  from '@/components/calendar/TaskTodayView'
import WeekView       from '@/components/calendar/WeekView'
import MonthView      from '@/components/calendar/MonthView'
import BoardView      from '@/components/calendar/BoardView'
import TaskPage       from '@/components/calendar/TaskPage'
import DayActionModal from '@/components/calendar/DayActionModal'
import TaskCreateModal from '@/components/calendar/TaskCreateModal'
import TasksChatBubble from '@/components/calendar/TasksChatBubble'

function getTitle(view, viewDay, weekStart, currentMonth, locale) {
  if (view === 'today' || view === 'board') {
    return viewDay.toLocaleDateString(locale, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
  }
  if (view === 'week') {
    const weekEnd = new Date(weekStart)
    weekEnd.setDate(weekEnd.getDate() + 6)
    const s = weekStart.toLocaleDateString(locale, { month: 'short', day: 'numeric' })
    const e = weekEnd.toLocaleDateString(locale, { month: 'short', day: 'numeric', year: 'numeric' })
    return `${s} – ${e}`
  }
  return currentMonth.toLocaleDateString(locale, { month: 'long', year: 'numeric' })
}

export default function TasksPage() {
  const { strings, isArabic } = useLanguage()
  const {
    today, currentView, weekStart, currentMonth,
    selectedDay, openModal,
    events, eventsLoading,
    navigate, navigateDay, setView, viewDay,
    openDayModal, openCreateModal, closeModal,
    addEvent, deleteEvent, updateEvent, updateTaskStatus,
    isSameDay, getEventsForDate, getWeekDays, getMonthGrid,
  } = useTasksCalendar()

  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()

  // Status writes are optimistic with rollback inside the hook. The rollback on
  // its own is indistinguishable from a drag that never registered, so the user
  // retries against a failing backend (BUG-T11). Wrapping every caller here
  // covers the board drag and the Today-view checkbox in one place.
  const handleUpdateTaskStatus = useCallback(async (taskId, status) => {
    try {
      await updateTaskStatus(taskId, status)
    } catch (err) {
      showToast(err, strings.calStatusUpdateFailed)
    }
  }, [updateTaskStatus, showToast, strings])

  // Show the loader only for the initial fetch (no events yet). Subsequent
  // re-fetches happen in the background — the visible cards already reflect
  // last known state, so popping a loader on top would cause visible churn.
  const showLoader = eventsLoading && events.length === 0

  const [taskPageEvent, setTaskPageEvent] = useState(null)

  function handleOpenTask(event) {
    setTaskPageEvent(event)
  }

  function handleCloseTask() {
    setTaskPageEvent(null)
  }

  async function handleUpdateTask(eventId, patch) {
    await updateEvent(eventId, patch)
    setTaskPageEvent(prev => prev?.id === eventId ? { ...prev, ...patch } : prev)
  }

  const VIEWS = [
    { id: 'today', label: strings.calViewToday, icon: 'fa-calendar-day' },
    { id: 'week',  label: strings.calViewWeekShort  ?? strings.calViewWeek,  icon: 'fa-calendar-week' },
    { id: 'month', label: strings.calViewMonthShort ?? strings.calViewMonth, icon: 'fa-calendar-alt' },
    { id: 'board', label: strings.calViewBoard, icon: 'fa-columns' },
  ]

  const title     = getTitle(currentView, viewDay, weekStart, currentMonth, strings.calLocale)
  const weekDays  = getWeekDays()
  const monthGrid = getMonthGrid()

  return (
    <div className={styles.page}>

      {/* ── Header bar ── */}
      <div className={`${styles.calHeader} ${styles.calHeaderTasks}`}>
        {/* Brand lockup: enlarged brand mark. */}
        <div className={styles.brandLockup}>
          <Link to="/assistant" className={styles.brandLogoLink} aria-label={strings.navAssistant ?? strings.brandName} title={strings.navAssistant ?? strings.brandName}>
            <img src="/images/logo/devoteam-primary.svg" alt={strings.brandName} width={1118} height={330} fetchPriority="high" decoding="async" draggable={false} className={`${styles.brandLogo} ${styles.brandLogoLg}`} />
          </Link>
          {/* Section indicator. The header showed only the date, so with the
              sidebar collapsed to the icon rail there was no cue at all to which
              workspace was active (BUG-N09). .brandTextCentered already existed
              for this slot — the markup for it was simply never added. */}
          <span className={styles.brandRule} aria-hidden="true" />
          <span className={`${styles.brandText} ${styles.brandTextCentered}`}>
            <span className={styles.brandTitle}>{strings.navTasks}</span>
          </span>
        </div>

        {/* Centered date navigator — prev · date · next grouped as one pill. */}
        <div className={styles.dateNav}>
          <button
            className={styles.dateNavBtn}
            onClick={() => currentView === 'month'
              ? navigate(-1, 'month')
              : currentView === 'today' || currentView === 'board'
                ? navigateDay(-1)
                : navigate(-1, 'week')}
            aria-label={isArabic ? 'السابق' : 'Previous'}
            title={isArabic ? 'السابق' : 'Previous'}
          >
            <i className="fas fa-chevron-left" />
          </button>
          <h1 className={styles.calTitle}>{title}</h1>
          <button
            className={styles.dateNavBtn}
            onClick={() => currentView === 'month'
              ? navigate(1, 'month')
              : currentView === 'today' || currentView === 'board'
                ? navigateDay(1)
                : navigate(1, 'week')}
            aria-label={isArabic ? 'التالي' : 'Next'}
            title={isArabic ? 'التالي' : 'Next'}
          >
            <i className="fas fa-chevron-right" />
          </button>
        </div>

        <div className={styles.rightControls}>
          <div className={styles.viewToggle}>
            {VIEWS.map(v => (
              <button
                key={v.id}
                className={`${styles.viewBtn} ${currentView === v.id ? styles.viewBtnActive : ''}`}
                onClick={() => { setView(v.id); setTaskPageEvent(null) }}
              >
                <i className={`fas ${v.icon}`} />
                <span>{v.label}</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* ── View content ── */}
      <div className={styles.viewArea}>
        {taskPageEvent ? (
          <TaskPage
            event={taskPageEvent}
            onBack={handleCloseTask}
            onUpdate={handleUpdateTask}
            onDelete={deleteEvent}
          />
        ) : showLoader ? (
          <div className={styles.tasksLoadingShell} role="status" aria-live="polite">
            <span className={styles.tasksLoadingDot} />
            <span className={styles.tasksLoadingDot} />
            <span className={styles.tasksLoadingDot} />
            <span className="sr-only">
              {isArabic ? 'جارٍ تحميل المهام…' : 'Loading tasks…'}
            </span>
          </div>
        ) : (
          <>
            {currentView === 'today' && (
              <TaskTodayView
                viewDay={viewDay}
                events={events}
                onEventClick={handleOpenTask}
                onAddEvent={openCreateModal}
                onDeleteEvent={deleteEvent}
                updateTaskStatus={handleUpdateTaskStatus}
              />
            )}
            {currentView === 'week' && (
              <WeekView
                weekDays={weekDays}
                today={today}
                getEventsForDate={getEventsForDate}
                isSameDay={isSameDay}
                onEventClick={handleOpenTask}
                onDayClick={openDayModal}
                onAddEvent={openCreateModal}
                onDeleteEvent={deleteEvent}
              />
            )}
            {currentView === 'month' && (
              <MonthView
                monthGrid={monthGrid}
                currentMonth={currentMonth}
                today={today}
                getEventsForDate={getEventsForDate}
                isSameDay={isSameDay}
                onDayClick={openDayModal}
                onEventClick={handleOpenTask}
              />
            )}
            {currentView === 'board' && (
              <BoardView
                events={events}
                onEventClick={handleOpenTask}
                updateTaskStatus={handleUpdateTaskStatus}
                onDeleteEvent={deleteEvent}
              />
            )}
          </>
        )}
      </div>

      <TasksChatBubble />

      <ErrorToast
        message={toastMessage}
        onClose={clearToast}
        title={strings.calStatusUpdateError ?? 'Error'}
      />

      {/* ── Modals ── */}
      {openModal === 'dayAction' && selectedDay && (
        <DayActionModal
          day={selectedDay}
          events={events}
          onClose={closeModal}
          onEventClick={handleOpenTask}
          onAddEvent={openCreateModal}
          onDeleteEvent={deleteEvent}
        />
      )}

      {openModal === 'createEvent' && selectedDay && (
        <TaskCreateModal
          day={selectedDay}
          onClose={closeModal}
          onCreate={addEvent}
        />
      )}
    </div>
  )
}
