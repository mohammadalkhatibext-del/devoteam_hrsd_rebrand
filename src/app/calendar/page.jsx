'use client'
import styles from './page.module.css'
import { useCalendar } from '@/hooks/useCalendar'
import TodayView     from '@/components/calendar/TodayView'
import WeekView      from '@/components/calendar/WeekView'
import MonthView     from '@/components/calendar/MonthView'
import EventModal    from '@/components/calendar/EventModal'
import DayActionModal from '@/components/calendar/DayActionModal'
import CreateEventModal from '@/components/calendar/CreateEventModal'
import CalendarChatBubble from '@/components/calendar/CalendarChatBubble'

const VIEWS = [
  { id: 'today', label: 'Today',      icon: 'fa-calendar-day' },
  { id: 'week',  label: 'This Week',  icon: 'fa-calendar-week' },
  { id: 'month', label: 'This Month', icon: 'fa-calendar-alt' },
]

function getTitle(view, today, weekStart, currentMonth) {
  if (view === 'today') {
    return today.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
  }
  if (view === 'week') {
    const weekEnd = new Date(weekStart)
    weekEnd.setDate(weekEnd.getDate() + 6)
    const s = weekStart.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
    const e = weekEnd.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
    return `${s} – ${e}`
  }
  return currentMonth.toLocaleDateString('en-US', { month: 'long', year: 'numeric' })
}

export default function CalendarPage() {
  const {
    today, currentView, weekStart, currentMonth,
    selectedEvent, selectedDay, openModal,
    events, navigate, setView,
    openEventModal, openDayModal, openCreateModal, closeModal,
    addEvent, deleteEvent,
    isSameDay, getEventsForDate, getWeekDays, getMonthGrid,
  } = useCalendar()

  const title     = getTitle(currentView, today, weekStart, currentMonth)
  const weekDays  = getWeekDays()
  const monthGrid = getMonthGrid()

  return (
    <div className={styles.page}>
      <div className={styles.calHeader}>
        <div className={styles.navGroup}>
          <button
            className={styles.navBtn}
            onClick={() => navigate(-1, 'month')}
            disabled={currentView === 'today'}
            title="Previous month"
          >
            <i className="fas fa-angle-double-left" aria-hidden="true" />
          </button>
          <button
            className={styles.navBtn}
            onClick={() => navigate(-1, 'week')}
            disabled={currentView !== 'week'}
            title="Previous week"
          >
            <i className="fas fa-chevron-left" aria-hidden="true" />
          </button>
        </div>

        <h1 className={styles.calTitle}>{title}</h1>

        <div className={styles.navGroup}>
          <button
            className={styles.navBtn}
            onClick={() => navigate(1, 'week')}
            disabled={currentView !== 'week'}
            title="Next week"
          >
            <i className="fas fa-chevron-right" aria-hidden="true" />
          </button>
          <button
            className={styles.navBtn}
            onClick={() => navigate(1, 'month')}
            disabled={currentView === 'today'}
            title="Next month"
          >
            <i className="fas fa-angle-double-right" aria-hidden="true" />
          </button>
        </div>

        <div className={styles.rightControls}>
          <div className={styles.viewToggle}>
            {VIEWS.map(v => (
              <button
                key={v.id}
                className={`${styles.viewBtn} ${currentView === v.id ? styles.viewBtnActive : ''}`}
                onClick={() => setView(v.id)}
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
        {currentView === 'today' && (
          <TodayView
            today={today}
            events={events}
            onEventClick={openEventModal}
            onAddEvent={openCreateModal}
            onDeleteEvent={deleteEvent}
          />
        )}
        {currentView === 'week' && (
          <WeekView
            weekDays={weekDays} today={today}
            getEventsForDate={getEventsForDate} isSameDay={isSameDay}
            onEventClick={openEventModal}
            onDayClick={openDayModal}
            onAddEvent={openCreateModal}
            onDeleteEvent={deleteEvent}
          />
        )}
        {currentView === 'month' && (
          <MonthView
            monthGrid={monthGrid} currentMonth={currentMonth} today={today}
            getEventsForDate={getEventsForDate} isSameDay={isSameDay}
            onDayClick={openDayModal} onEventClick={openEventModal}
          />
        )}
      </div>

      <CalendarChatBubble />

      {/* ── Modals ── */}
      {openModal === 'event' && selectedEvent && (
        <EventModal
          event={selectedEvent}
          onClose={closeModal}
          onDeleteEvent={deleteEvent}
        />
      )}

      {openModal === 'dayAction' && selectedDay && (
        <DayActionModal
          day={selectedDay}
          events={events}
          onClose={closeModal}
          onEventClick={openEventModal}
          onAddEvent={openCreateModal}
          onDeleteEvent={deleteEvent}
        />
      )}

      {openModal === 'createEvent' && selectedDay && (
        <CreateEventModal
          day={selectedDay}
          onClose={closeModal}
          onCreate={addEvent}
        />
      )}
    </div>
  )
}
