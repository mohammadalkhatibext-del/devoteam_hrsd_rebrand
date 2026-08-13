import { useCallback, useEffect, useState } from 'react'
import { getApiErrorMessage } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'

export function useErrorToast() {
  const [message, setMessage] = useState('')
  const { language } = useLanguage()

  const showError = useCallback((error, fallback) => {
    setMessage(getApiErrorMessage(error, fallback))
  }, [])

  const clearError = useCallback(() => {
    setMessage('')
  }, [])

  useEffect(() => {
    if (!message) return undefined
    const timer = window.setTimeout(() => setMessage(''), 4500)
    return () => window.clearTimeout(timer)
  }, [message])

  // Error strings are captured in the active language at the moment they're
  // shown. Clear them on language change so the user never sees a toast in
  // the previous language after toggling EN/AR.
  useEffect(() => {
    setMessage('')
  }, [language])

  return { message, showError, clearError }
}
