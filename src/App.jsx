import { useState, useCallback, useEffect, lazy, Suspense } from 'react'
import { Routes, Route, Navigate } from 'react-router-dom'
import Sidebar from '@/components/layout/Sidebar'
import CommandPalette from '@/components/common/CommandPalette'
import { useLanguage } from '@/context/LanguageContext'
import { useScrollRestoration } from '@/hooks/useScrollRestoration'
import HomePage from '@/pages/Home'
import styles from './App.module.css'

// Code-split the heavier non-default routes so the initial bundle delivered
// over 3G stays small — only the assistant home page is eagerly loaded
const ConsultationAgentPage = lazy(() => import('@/pages/ConsultationAgent'))
// Calendar & Scheduling module hidden for the client live version (develop_v11).
// Route, lazy import and warm-up disabled; component files retained for easy re-enable.
// const CalendarPage = lazy(() => import('@/pages/Calendar'))
const AgentsPage = lazy(() => import('@/pages/Agents'))
const TasksPage = lazy(() => import('@/pages/Tasks'))
const SearchPage = lazy(() => import('@/pages/Search'))
const NotFoundPage = lazy(() => import('@/pages/NotFound'))

export default function App() {
  const { strings } = useLanguage()
  useScrollRestoration()

  const [pinned, setPinned] = useState(() => {
    try { return localStorage.getItem('dvt_sidebar_pinned') === '1' } catch { return false }
  })

  const togglePin = useCallback(() => {
    setPinned((prev) => {
      const next = !prev
      try { localStorage.setItem('dvt_sidebar_pinned', next ? '1' : '0') } catch { /* non-critical */ }
      return next
    })
  }, [])
  const closeSidebar = useCallback(() => {
    setPinned(false)
    try { localStorage.setItem('dvt_sidebar_pinned', '0') } catch { /* non-critical */ }
  }, [])

  const sidebarOpen = pinned
  // Keep these in sync with .sidebar / .pinnedOpen in Sidebar.module.css.
  // (floating bubble: 56px pill + 12px gaps, 296px panel + 12px gaps)
  const sidebarWidth = pinned ? 320 : 80

  // Warm the other sidebar-mode chunks once the first paint has settled, so
  // the first click on Consultation / Tasks doesn't stall on a network
  // download of the route bundle.
  useEffect(() => {
    const t = window.setTimeout(() => {
      import('@/pages/ConsultationAgent')
      import('@/pages/Tasks')
      // Calendar warm-up removed — module hidden for client live version.
    }, 2500)
    return () => window.clearTimeout(t)
  }, [])

  return (
    <div className={styles.appShell}>
      <div
        className={styles.workspace}
        style={{
          '--sidebar-width': `${sidebarWidth}px`,
        }}
      >
        <Sidebar
          collapsed={!sidebarOpen}
          pinned={pinned}
          onTogglePin={togglePin}
          onClose={closeSidebar}
        />

        <main className={styles.mainContent}>
          <div className={styles.routeViewport}>
            <Suspense fallback={<div className={styles.routeFallback} aria-hidden="true" />}>
              <Routes>
                <Route path="/"         element={<Navigate to="/assistant" replace />} />
                <Route path="/assistant" element={<HomePage />} />
                <Route path="/consultation-agent" element={<ConsultationAgentPage />} />
                <Route path="/knowledge-based" element={<ConsultationAgentPage />} />
                <Route path="/search"   element={<SearchPage />} />
                {/* Calendar & Scheduling route hidden for client live version (develop_v11) */}
                {/* <Route path="/calendar" element={<CalendarPage />} /> */}
                <Route path="/agents"   element={<AgentsPage />} />
                <Route path="/tasks"    element={<TasksPage />} />
                <Route path="*"         element={<NotFoundPage />} />
              </Routes>
            </Suspense>
          </div>
        </main>
      </div>

      {/* Ctrl/Cmd+K — jump anywhere, run quick actions */}
      <CommandPalette />
    </div>
  )
}
