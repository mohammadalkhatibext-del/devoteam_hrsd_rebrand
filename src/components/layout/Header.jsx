import { Link, useLocation } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import styles from './Header.module.css'

const NAV_ITEMS = [
  { href: '/assistant',           key: 'navAssistant' },
  { href: '/consultation-agent', key: 'navConsultationAgent' },
  { href: '/calendar',            key: 'navCalendar' },
  { href: '/agents',              key: 'navAgents' },
  { href: '/tasks',              key: 'navTasks' },
]

export default function Header({ onToggleSidebar }) {
  const { pathname } = useLocation()
  const { language, isArabic, strings, toggleLanguage } = useLanguage()

  return (
    <header className={styles.header} dir={isArabic ? 'rtl' : 'ltr'}>
      {/* Left — Sidebar toggle + Language */}
      <div className={styles.left}>
        <button
          className={styles.sidebarToggleBtn}
          type="button"
          onClick={onToggleSidebar}
          title={strings.sidebarToggle}
          aria-label={strings.sidebarToggle}
        >
          <i className="fas fa-bars" aria-hidden="true" />
        </button>

        <button
          className={styles.langBtn}
          onClick={toggleLanguage}
          title={strings.langToggleTitle}
          aria-label={strings.langToggleTitle}
        >
          <i className="fas fa-globe" aria-hidden="true" />
          <span translate="no">{language === 'en' ? 'AR' : 'EN'}</span>
        </button>
      </div>

      {/* Center — Navigation */}
      <nav className={styles.nav} aria-label="Main navigation">
        {NAV_ITEMS.map(({ href, key }) => {
          const isActive = pathname === href
          return (
            <Link
              key={href}
              to={href}
              className={`${styles.navLink} ${isActive ? styles.navLinkActive : ''}`}
              aria-current={isActive ? 'page' : undefined}
            >
              <span>{strings[key]}</span>
              {isActive && <span className={styles.navIndicator} />}
            </Link>
          )
        })}
      </nav>

      {/* Logo */}
      <div className={styles.right} translate="no">
        <Link to="/assistant" className={styles.logoShell} aria-label={strings.brandName}>
          <img
            src="/images/logo/devoteam-white-wordmark.svg"
            alt=""
            width={217}
            height={64}
            fetchPriority="high"
            decoding="async"
            draggable={false}
            className={styles.logoImg}
          />
        </Link>
      </div>
    </header>
  )
}
