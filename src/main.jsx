import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import App from './App'
import LoginPage from '@/pages/Login'
import { LanguageProvider, useLanguage } from '@/context/LanguageContext'
import { AuthProvider, useAuth } from '@/context/AuthContext'
import ConnectionBanner from '@/components/layout/ConnectionBanner'
import { purgeLegacyBrandStorage } from '@/utils/legacyStorage'
import './app/globals.css'
import './app/icons.css'

// Drop leftover pre-rebrand `hrsd_*` localStorage entries before the tree
// mounts, so nothing reads a stale value on its first render.
purgeLegacyBrandStorage()

function Root() {
  const { isAuthenticated, isLoggingOut } = useAuth()
  return (
    <>
      <ConnectionBanner />
      {/* BrowserRouter wraps BOTH branches. It used to wrap only the
          authenticated tree, so signing out could not change the URL at all —
          the address bar stayed on the protected path the user was last on, and
          reloading it silently rendered the sign-in form under that path
          (BUG-N11). */}
      <BrowserRouter>
        {isAuthenticated ? (
          <App />
        ) : (
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            {/* replace: a signed-out session should not be able to go Back into
                the app shell. */}
            <Route path="*" element={<Navigate to="/login" replace />} />
          </Routes>
        )}
      </BrowserRouter>
      {isLoggingOut && <LogoutOverlay />}
    </>
  )
}

// Brief, deliberate acknowledgement that signing out registered.
function LogoutOverlay() {
  const { strings } = useLanguage()
  return (
    <div className="logoutOverlay" role="status" aria-live="polite">
      <span className="logoutSpinner" aria-hidden="true" />
      <span>{strings?.loggingOut ?? 'Logging out…'}</span>
    </div>
  )
}

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AuthProvider>
      <LanguageProvider>
        <Root />
      </LanguageProvider>
    </AuthProvider>
  </React.StrictMode>
)
