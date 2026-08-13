import { useLanguage } from '@/context/LanguageContext'
import styles from '@/app/agents/page.module.css'

export default function RatingBar({ rating, isGenerating, noNewBehavior, onRate }) {
  const { strings } = useLanguage()
  const hasRated = rating !== null

  if (isGenerating) {
    return (
      <div className={styles.ratingBar}>
        <span className={styles.ratingGenerating}>
          <i className="fas fa-spinner fa-spin" aria-hidden="true" />
          {strings.feedbackGenerating}
        </span>
      </div>
    )
  }

  if (noNewBehavior) {
    return (
      <div className={styles.ratingBar}>
        <span className={styles.ratingNoNewBehavior}>
          <i className="fas fa-circle-info" aria-hidden="true" />
          {strings.feedbackNoNewBehavior}
        </span>
      </div>
    )
  }

  if (hasRated) {
    return (
      <div className={styles.ratingBar}>
        <span className={styles.ratingThankYou}>
          <i className="fas fa-circle-check" aria-hidden="true" />
          {strings.feedbackThankYou}
        </span>
      </div>
    )
  }

  return (
    <div className={styles.ratingBar}>
      <span className={styles.ratingQuestion}>{strings.feedbackQuestion}</span>
      <div className={styles.ratingBtns}>
        <button
          className={`${styles.ratingBtn} ${styles.ratingBtnPositive}`}
          type="button"
          title="Good"
          onClick={() => onRate('positive')}
        >
          <i className="fas fa-thumbs-up" aria-hidden="true" />
        </button>
        <button
          className={`${styles.ratingBtn} ${styles.ratingBtnNegative}`}
          type="button"
          title="Needs improvement"
          onClick={() => onRate('negative')}
        >
          <i className="fas fa-thumbs-down" aria-hidden="true" />
        </button>
      </div>
    </div>
  )
}
