import { useState } from 'react'
import { useAuth } from '@/context/AuthContext'
import { useLanguage } from '@/context/LanguageContext'
import styles from '@/app/login/page.module.css'

export default function LoginPage() {
  const { login } = useAuth()
  const { strings, language, isArabic, toggleLanguage } = useLanguage()

  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError]       = useState(null)
  const [loading, setLoading]   = useState(false)

  // Prefer a translatable errorKey (e.g. network failure); fall back to a
  // server-provided message, then the generic localized credentials error.
  const resolveLoginError = (result) =>
    (result.errorKey && strings[result.errorKey]) || result.error || strings.loginError

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    const result = await login(username, password)
    if (!result.success) setError(resolveLoginError(result))
    setLoading(false)
  }

  // Until real SSO is wired up, this button signs in as the seeded user1
  // account so reviewers don't have to remember test credentials. The fields
  // are populated first so the user sees what was used.
  const handleSSO = async () => {
    const ssoUsername = 'user1'
    const ssoPassword = 'Password1!'
    setUsername(ssoUsername)
    setPassword(ssoPassword)
    setError(null)
    setLoading(true)
    const result = await login(ssoUsername, ssoPassword)
    if (!result.success) setError(resolveLoginError(result))
    setLoading(false)
  }

  return (
    <div className={styles.page} dir={isArabic ? 'rtl' : 'ltr'}>

      {/* Decorative background */}
      <div className={styles.bg}>
        <div className={`${styles.shape} ${styles.shapeCircle1}`} />
        <div className={`${styles.shape} ${styles.shapeCircle2}`} />
        <div className={`${styles.shape} ${styles.shapeCircle3}`} />
        <div className={`${styles.shape} ${styles.shapeCircle4}`} />
        <div className={`${styles.shape} ${styles.shapeBox1}`} />
        <div className={`${styles.shape} ${styles.shapeBox2}`} />
        <div className={`${styles.shape} ${styles.shapeBox3}`} />
        <div className={`${styles.shape} ${styles.shapeBox4}`} />
      </div>

      {/* Login card */}
      <div className={styles.card}>

        {/* Brand */}
        <div className={styles.brandRow}>
          <img
            src="/images/logo/devoteam-primary.svg"
            alt=""
            width={217}
            height={64}
            fetchpriority="high"
            draggable={false}
            className={styles.logo}
          />
          <h1 className={styles.brandName} translate="no">{strings.loginBrand}</h1>
          <p className={styles.brandSub}>{strings.loginBrandSub}</p>
        </div>

        {/* Form */}
        <form className={styles.form} onSubmit={handleSubmit}>
          <p className={styles.title}>{strings.loginTitle}</p>

          <label className={styles.field}>
            <span className={styles.label}>{strings.loginUsername}</span>
            <input
              className={`${styles.input} ${error ? styles.inputError : ''}`}
              type="text"
              name="username"
              autoComplete="username"
              spellCheck={false}
              placeholder={strings.loginUsernamePlaceholder}
              value={username}
              onChange={e => { setUsername(e.target.value); setError(null) }}
              disabled={loading}
            />
          </label>

          <label className={styles.field}>
            <span className={styles.label}>{strings.loginPassword}</span>
            <input
              className={`${styles.input} ${error ? styles.inputError : ''}`}
              type="password"
              name="password"
              autoComplete="current-password"
              spellCheck={false}
              placeholder={strings.loginPasswordPlaceholder}
              value={password}
              onChange={e => { setPassword(e.target.value); setError(null) }}
              disabled={loading}
            />
          </label>

          {error && <div className={styles.errorMsg} role="alert">{error}</div>}

          <button
            className={styles.loginBtn}
            type="submit"
            disabled={loading || !username.trim() || !password}
          >
            {loading ? <i className="fas fa-spinner fa-spin" aria-hidden="true" /> : strings.loginBtn}
          </button>
        </form>

        <div className={styles.divider}><span>{strings.loginOr}</span></div>

        <button
          className={styles.ssoBtn}
          type="button"
          onClick={handleSSO}
          disabled={loading}
        >
          <i className="fas fa-building-columns" aria-hidden="true" />
          {strings.loginSsoBtn}
        </button>
      </div>

      {/* Language toggle */}
      <div className={styles.langRow}>
        <button className={styles.langBtn} onClick={toggleLanguage} type="button">
          <i className="fas fa-globe" aria-hidden="true" />
          <span translate="no">{language === 'ar' ? 'EN' : 'عربي'}</span>
        </button>
      </div>

    </div>
  )
}
