import { createContext, useContext, useState } from 'react'

// localStorage so the session survives a page refresh / new tab.
// Keys are namespaced under dvt_ to avoid collisions with other apps on
// localhost during dev.
const TOKEN_KEY = 'dvt_auth_token'
const USER_KEY  = 'dvt_auth_user'

// Long enough for the indicator to register as feedback, short enough not to
// feel like a stall. Signing out is instantaneous otherwise.
const LOGOUT_TRANSITION_MS = 450

const AuthContext = createContext(null)

function readStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    if (!raw) return null
    return JSON.parse(raw)
  } catch {
    return null
  }
}

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) || '')
  const [user, setUser]   = useState(() => readStoredUser())

  const isAuthenticated = !!token && !!user

  const login = async (username, password) => {
    let res
    try {
      res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      })
    } catch (err) {
      // Network/connection failure — let the UI translate via errorKey.
      return { success: false, errorKey: 'loginNetworkError' }
    }

    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      return { success: false, error: body.detail || 'Invalid username or password' }
    }

    const data = await res.json()
    localStorage.setItem(TOKEN_KEY, data.access_token)
    localStorage.setItem(USER_KEY,  JSON.stringify(data.user))
    setToken(data.access_token)
    setUser(data.user)
    return { success: true }
  }

  // Logout used to clear storage and swap the tree in under 600ms with no
  // acknowledgement at all — no indicator, no URL change (BUG-N11). The brief
  // flag gives the action a visible response; Root redirects to /login once the
  // session is gone, which also stops a post-logout reload from landing on a
  // protected path that silently renders the sign-in form.
  const [isLoggingOut, setIsLoggingOut] = useState(false)

  const logout = () => {
    setIsLoggingOut(true)
    window.setTimeout(() => {
      localStorage.removeItem(TOKEN_KEY)
      localStorage.removeItem(USER_KEY)
      setToken('')
      setUser(null)
      setIsLoggingOut(false)
    }, LOGOUT_TRANSITION_MS)
  }

  // Display name shown in the sidebar / header. Falls back to the SSO-style
  // identifier so the UI still has something readable if display_name is missing.
  const username = user?.display_name || user?.sso_subject || ''

  return (
    <AuthContext.Provider value={{ isAuthenticated, token, user, username, login, logout, isLoggingOut }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}

// Read the token outside React (e.g. from api.js). Mirrors what the live state
// holds — they share the same storage key, so they cannot drift.
export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}
