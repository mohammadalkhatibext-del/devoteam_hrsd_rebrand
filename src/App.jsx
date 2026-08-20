import { useState, useCallback, useEffect, lazy, Suspense } from 'react'
import { Routes, Route, Navigate, useLocation } from 'react-router-dom'
import Sidebar from '@/components/layout/Sidebar'
import CommandPalette from '@/components/common/CommandPalette'
import RouteErrorBoundary from '@/components/common/RouteErrorBoundary'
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
  const location = useLocation()
  useScrollRestoration()

  // Two separate things, previously conflated (BUG-U09): `pinned` is the user's
  // persisted intent and only an explicit toggle may write it; `collapsedForViewport`
  // is a transient dismissal the layout imposes on narrow screens. Folding the
  // second into the first meant briefly narrowing the window — or opening the app
  // once on a small screen — silently destroyed the preference for every later
  // session.
  const [pinned, setPinned] = useState(() => {
    try { return localStorage.getItem('dvt_sidebar_pinned') === '1' } catch { return false }
  })
  const [collapsedForViewport, setCollapsedForViewport] = useState(false)

  const togglePin = useCallback(() => {
    setPinned((prev) => {
      const next = !prev
      try { localStorage.setItem('dvt_sidebar_pinned', next ? '1' : '0') } catch { /* non-critical */ }
      return next
    })
    // An explicit toggle is intent, and it outranks any responsive dismissal.
    setCollapsedForViewport(false)
  }, [])

  // Responsive/navigation dismissal only — deliberately does NOT persist.
  const closeSidebar = useCallback(() => {
    setCollapsedForViewport(true)
  }, [])

  // Once there is room again, honour the stored preference rather than leaving
  // the sidebar collapsed at 1600px because it was once opened at 768px.
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const mql = window.matchMedia('(max-width: 768px)')
    const sync = (e) => { if (!e.matches) setCollapsedForViewport(false) }
    sync(mql)
    mql.addEventListener('change', sync)
    return () => mql.removeEventListener('change', sync)
  }, [])

  const sidebarOpen = pinned && !collapsedForViewport
  // Keep these in sync with .sidebar / .pinnedOpen in Sidebar.module.css.
  // (floating bubble: 56px pill + 12px gaps, 296px panel + 12px gaps)
  const sidebarWidth = sidebarOpen ? 320 : 80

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
          pinned={sidebarOpen}
          onTogglePin={togglePin}
          onClose={closeSidebar}
        />

        <main className={styles.mainContent}>
          <div className={styles.routeViewport}>
            {/* Catches a route that fails to render at all — most often a lazy
                chunk 404 after a deploy replaced the bundle under an open tab.
                Keyed on the path so navigating away clears a tripped boundary
                instead of stranding the user on the error card (BUG-U16). */}
            <RouteErrorBoundary resetKey={location.pathname} strings={strings}>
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
                {/* The 404 screen has its own address. Rendering it in place
                    left the bad path in the address bar, so a shared or
                    bookmarked broken link kept its misleading URL (BUG-N08).
                    `replace` keeps the dead path out of history, so Back
                    returns where the user actually came from. */}
                <Route path="/404-page" element={<NotFoundPage />} />
                <Route path="*"         element={<Navigate to="/404-page" replace />} />
              </Routes>
            </Suspense>
            </RouteErrorBoundary>
          </div>
        </main>
      </div>

      {/* Ctrl/Cmd+K — jump anywhere, run quick actions */}
      <CommandPalette />
    </div>
  )
}
