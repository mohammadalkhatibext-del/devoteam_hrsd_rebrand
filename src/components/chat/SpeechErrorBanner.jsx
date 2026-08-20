import { useEffect } from 'react'
import { useLanguage } from '@/context/LanguageContext'

// Top-center, fixed-position bilingual banner for speech-related errors
// (mic permission denied, no input device, missing TTS voice). Shared by
// every page that uses useSpeech so the user always sees the same UI.
//
// Anchored to the TOP: every consumer (assistant, consultation, agent modal,
// calendar and tasks bubbles) puts its composer at the bottom of the viewport,
// so a bottom-anchored banner was drawn straight over the input — banner text
// and the composer placeholder overlapped in the same strip. The top edge is
// free on all of them, and the z-index keeps it above the error toast layer.
export default function SpeechErrorBanner({ message, onDismiss, autoDismissMs = 10000 }) {
  const { isArabic } = useLanguage()

  // Auto-dismiss after `autoDismissMs` so the banner doesn't linger if the
  // user ignores it. Timer resets every time the message changes; cleared
  // on unmount or when the banner is dismissed/cleared externally.
  useEffect(() => {
    if (!message || !autoDismissMs) return
    const id = setTimeout(() => {
      onDismiss && onDismiss()
    }, autoDismissMs)
    return () => clearTimeout(id)
  }, [message, autoDismissMs, onDismiss])

  if (!message) return null
  return (
    <div
      role="alert"
      style={{
        position: 'fixed',
        top: 24,
        left: '50%',
        transform: 'translateX(-50%)',
        zIndex: 10030,
        maxWidth: 'min(90vw, 520px)',
        padding: '10px 14px',
        borderRadius: 8,
        background: 'var(--color-gold-light)',
        color: 'var(--color-warning-text)',
        border: '1px solid rgba(252, 195, 84, 0.45)',
        boxShadow: '0 6px 20px rgba(0, 0, 0, 0.12)',
        fontSize: 'var(--text-xs, 12px)',
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        direction: isArabic ? 'rtl' : 'ltr',
      }}
    >
      <i className="fas fa-circle-info" aria-hidden="true" />
      <span style={{ flex: 1 }}>{message}</span>
      <button
        type="button"
        onClick={onDismiss}
        title={isArabic ? 'إغلاق' : 'Dismiss'}
        aria-label={isArabic ? 'إغلاق' : 'Dismiss'}
        style={{ background: 'transparent', border: 0, cursor: 'pointer', color: 'inherit', padding: 0 }}
      >
        <i className="fas fa-xmark" aria-hidden="true" />
      </button>
    </div>
  )
}
