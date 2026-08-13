import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import LoginPage from '@/pages/Login'
import { LanguageProvider } from '@/context/LanguageContext'
import { AuthProvider, useAuth } from '@/context/AuthContext'
import ConnectionBanner from '@/components/layout/ConnectionBanner'
import './app/globals.css'
import './app/icons.css'

function Root() {
  const { isAuthenticated } = useAuth()
  return (
    <>
      <ConnectionBanner />
      {isAuthenticated ? (
        <BrowserRouter>
          <App />
        </BrowserRouter>
      ) : (
        <LoginPage />
      )}
    </>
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
