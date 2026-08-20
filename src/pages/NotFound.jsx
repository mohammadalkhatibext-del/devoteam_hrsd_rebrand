import { Link } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import AnimatedWordText from '@/components/common/AnimatedWordText'
import styles from './NotFound.module.css'

export default function NotFoundPage() {
  const { language, strings } = useLanguage()
  const isArabic = language === 'ar'

  const title = isArabic ? 'الصفحة غير موجودة' : 'Page Not Found'
  const description = isArabic
    ? 'عذراً، لم نتمكن من العثور على الصفحة التي تبحث عنها. ربما تم نقلها أو حذفها.'
    : "Sorry, we couldn't find the page you're looking for. It might have been moved or deleted."
  const buttonText = isArabic ? 'العودة للصفحة الرئيسية' : 'Back to Home'

  return (
    <div className={styles.page}>
      {/* Same shell as the Assistant and Consultation heroes: recessed sand
          gutter outside, white rounded pane inside, poppy bloom behind the
          content. A 404 should look like part of the product, not a separate
          error screen. */}
      <div className={styles.pane}>
        <div className={styles.glow} aria-hidden="true" />

        <div className={styles.topBar}>
          <Link
            to="/assistant"
            className={styles.logoLink}
            aria-label={strings.navAssistant ?? strings.brandName ?? 'Home'}
            title={strings.navAssistant ?? strings.brandName ?? 'Home'}
          >
            <img
              src="/images/logo/devoteam-primary.svg"
              alt={strings.brandName ?? 'Devoteam'}
              width={1118}
              height={330}
              fetchPriority="high"
              decoding="async"
              draggable={false}
              className={styles.logo}
            />
          </Link>
        </div>

        <div className={styles.content}>
          <h1 className={styles.title}>
            <AnimatedWordText text={title} />
          </h1>
          <p className={styles.description}>{description}</p>
          <Link to="/assistant" className={styles.button}>
            <i
              className={`fa-solid ${isArabic ? 'fa-arrow-right' : 'fa-arrow-left'}`}
              aria-hidden="true"
            />
            {buttonText}
          </Link>
        </div>
      </div>
    </div>
  )
}
