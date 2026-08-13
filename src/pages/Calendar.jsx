import styles from '@/app/calendar/page.module.css'
import { Link } from 'react-router-dom'
import { useCalendar } from '@/hooks/useCalendar'
import { useLanguage } from '@/context/LanguageContext'
import TodayView      from '@/components/calendar/TodayView'
import WeekView       from '@/components/calendar/WeekView'
import MonthView      from '@/components/calendar/MonthView'
import EventModal     from '@/components/calendar/EventModal'
import DayActionModal from '@/components/calendar/DayActionModal'
import CreateEventModal from '@/components/calendar/CreateEventModal'
import CalendarChatBubble from '@/components/calendar/CalendarChatBubble'

function getTitle(view, viewDay, weekStart, currentMonth, locale) {
  if (view === 'today') {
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

export default function CalendarPage() {
  const { strings, isArabic } = useLanguage()
  const {
    today, currentView, weekStart, currentMonth,
    selectedEvent, selectedDay, openModal,
    events, navigate, navigateDay, setView, viewDay,
    openEventModal, openDayModal, openCreateModal, closeModal,
    addEvent, deleteEvent, updateEvent,
    isSameDay, getEventsForDate, getWeekDays, getMonthGrid,
  } = useCalendar()

  const VIEWS = [
    { id: 'today', label: strings.calViewToday, icon: 'fa-calendar-day' },
    { id: 'week',  label: strings.calViewWeek,  icon: 'fa-calendar-week' },
    { id: 'month', label: strings.calViewMonth, icon: 'fa-calendar-alt' },
  ]

  const title     = getTitle(currentView, viewDay, weekStart, currentMonth, strings.calLocale)
  const weekDays  = getWeekDays()
  const monthGrid = getMonthGrid()

  return (
    <div className={styles.page}>

      {/* ── Header bar ── */}
      <div className={styles.calHeader}>
        {/* Brand lockup: brand mark · accent rule · page identity. */}
        <div className={styles.brandLockup}>
          <Link to="/assistant" className={styles.brandLogoLink} aria-label={strings.navAssistant ?? strings.brandName} title={strings.navAssistant ?? strings.brandName}>
            <img src="/images/logo/devoteam-primary.svg" alt={strings.brandName} width={1118} height={330} fetchPriority="high" decoding="async" draggable={false} className={styles.brandLogo} />
          </Link>
          <span className={styles.brandRule} aria-hidden="true" />
          <span className={styles.brandText}>
            <span className={styles.brandEyebrow}>{strings.brandName}</span>
            <span className={styles.brandTitle}>{strings.navCalendar}</span>
          </span>
        </div>

        {/* Centered date navigator — prev · date · next grouped as one pill.
            Chevrons mirror per direction so "back in time" always points to the
            leading edge. */}
        <div className={styles.dateNav}>
          <button
            className={styles.dateNavBtn}
            onClick={() => currentView === 'month'
              ? navigate(-1, 'month')
              : currentView === 'today'
                ? navigateDay(-1)
                : navigate(-1, 'week')}
            aria-label={isArabic ? 'السابق' : 'Previous'}
            title={isArabic ? 'السابق' : 'Previous'}
          >
            <i className={`fas fa-chevron-left`} />
          </button>
          <h1 className={styles.calTitle}>{title}</h1>
          <button
            className={styles.dateNavBtn}
            onClick={() => currentView === 'month'
              ? navigate(1, 'month')
              : currentView === 'today'
                ? navigateDay(1)
                : navigate(1, 'week')}
            aria-label={isArabic ? 'التالي' : 'Next'}
            title={isArabic ? 'التالي' : 'Next'}
          >
            <i className={`fas fa-chevron-right`} />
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
            viewDay={viewDay}
            events={events}
            onEventClick={openEventModal}
            onAddEvent={openCreateModal}
            onDeleteEvent={deleteEvent}
          />
        )}
        {currentView === 'week'  && (
          <WeekView
            weekDays={weekDays}
            today={today}
            getEventsForDate={getEventsForDate}
            isSameDay={isSameDay}
            onEventClick={openEventModal}
            onDayClick={openDayModal}
            onAddEvent={openCreateModal}
            onDeleteEvent={deleteEvent}
          />
        )}
        {currentView === 'month' && (
          <MonthView monthGrid={monthGrid} currentMonth={currentMonth} today={today} getEventsForDate={getEventsForDate} isSameDay={isSameDay} onDayClick={openDayModal} onEventClick={openEventModal} />
        )}
      </div>

      <CalendarChatBubble />

      {/* ── Modals ── */}
      {openModal === 'event' && selectedEvent && (
        <EventModal
          event={selectedEvent}
          onClose={closeModal}
          onDeleteEvent={deleteEvent}
          onUpdateEvent={updateEvent}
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
