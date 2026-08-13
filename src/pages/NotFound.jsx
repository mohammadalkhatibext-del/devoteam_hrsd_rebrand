import { Link } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import AnimatedWordText from '@/components/common/AnimatedWordText'
import styles from './NotFound.module.css'

export default function NotFoundPage() {
  const { language } = useLanguage()
  const isArabic = language === 'ar'

  const title = isArabic ? 'الصفحة غير موجودة' : 'Page Not Found'
  const description = isArabic
    ? 'عذراً، لم نتمكن من العثور على الصفحة التي تبحث عنها. ربما تم نقلها أو حذفها.'
    : "Sorry, we couldn't find the page you're looking for. It might have been moved or deleted."
  const buttonText = isArabic ? 'العودة للصفحة الرئيسية' : 'Back to Home'

  return (
    <div className={styles.page}>
      <div className={styles.content}>
        <i className={`fa-solid fa-map-location-dot ${styles.icon}`} />
        <h1 className={styles.errorCode}>404</h1>
        <div className={styles.divider} />
        <h2 className={styles.title}>
          <AnimatedWordText text={title} />
        </h2>
        <p className={styles.description}>{description}</p>
        <Link to="/assistant" className={styles.button}>
          <i className={`fa-solid ${isArabic ? 'fa-arrow-right' : 'fa-arrow-left'}`} />
          {buttonText}
        </Link>
      </div>
    </div>
  )
}
