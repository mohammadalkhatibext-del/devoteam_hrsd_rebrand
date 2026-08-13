import styles from './ErrorToast.module.css'

export default function ErrorToast({ message, onClose, title = 'Error' }) {
  if (!message) return null

  return (
    <div className={styles.toast} role="alert" aria-live="assertive">
      <div className={styles.icon} aria-hidden="true">
        <i className="fas fa-triangle-exclamation" aria-hidden="true" />
      </div>
      <div className={styles.content}>
        <div className={styles.title}>{title}</div>
        <p className={styles.message}>{message}</p>
      </div>
      <button type="button" className={styles.close} onClick={onClose} aria-label="Dismiss error">
        <i className="fas fa-xmark" aria-hidden="true" />
      </button>
    </div>
  )
}
