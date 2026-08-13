import { useEffect, useState } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import styles from './ConnectionBanner.module.css'

export default function ConnectionBanner() {
  const { strings } = useLanguage()
  const [online, setOnline] = useState(() =>
    typeof navigator === 'undefined' ? true : navigator.onLine,
  )
  const [dismissed, setDismissed] = useState(false)

  useEffect(() => {
    const goOnline = () => setOnline(true)
    // Reset the dismissed flag on a fresh offline transition so the user
    // sees the banner each time the connection drops, not just once per session.
    const goOffline = () => {
      setDismissed(false)
      setOnline(false)
    }
    window.addEventListener('online', goOnline)
    window.addEventListener('offline', goOffline)
    return () => {
      window.removeEventListener('online', goOnline)
      window.removeEventListener('offline', goOffline)
    }
  }, [])

  if (online || dismissed) return null

  return (
    <div className={styles.banner} role="alert" aria-live="assertive">
      <i className={`fas fa-triangle-exclamation ${styles.icon}`} />
      <span>{strings.connectionLost}</span>
      <button
        type="button"
        className={styles.closeBtn}
        onClick={() => setDismissed(true)}
        aria-label={strings.cancel ?? 'Close'}
      >
        <i className="fas fa-xmark" aria-hidden="true" />
      </button>
    </div>
  )
}
