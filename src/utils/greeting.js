/**
 * Time-of-day greeting for the Assistant and Consultation hero screens.
 *
 * Both pages used to carry their own copy of this function. When the Arabic
 * afternoon tier was added it was added to one copy only, so at 2pm the
 * Assistant said "نهارك سعيد" and Consultation said "مساء الخير" for the same
 * clock time. One implementation, imported by both, is the only way that stays
 * fixed.
 *
 * Arabic needs its own afternoon phrase to match English's three tiers —
 * مساء الخير reads as "good evening" and must not cover the afternoon too.
 *
 * @param {string} language — 'ar' for Arabic, anything else for English
 * @returns {string}
 */
export function getTimeGreeting(language) {
  const h = new Date().getHours()
  if (language === 'ar') {
    if (h < 12) return 'صباح الخير'
    if (h < 17) return 'نهارك سعيد'
    return 'مساء الخير'
  }
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

// Seeded / demo accounts are literally named "User", "User Two", etc. Showing
// "Good afternoon, User" reads as an un-replaced placeholder, so treat these
// generic names as "no name" and fall back to the plain greeting.
const GENERIC_FIRST_NAMES = new Set(['user', 'admin', 'guest', 'test', 'demo'])

/**
 * Personal address line: "Good morning, Omar" / "صباح الخير، عمر".
 *
 * Falls back to the bare greeting when the account has no usable first name.
 *
 * @param {string} language
 * @param {string} [username] — full name; only the first token is used
 * @returns {string}
 */
export function buildGreetingLine(language, username) {
  const greeting = getTimeGreeting(language)
  const rawFirstName = String(username || '').trim().split(/\s+/)[0] || ''
  const firstName = rawFirstName && !GENERIC_FIRST_NAMES.has(rawFirstName.toLowerCase())
    ? rawFirstName
    : ''
  return firstName
    ? `${greeting}${language === 'ar' ? '،' : ','} ${firstName}`
    : greeting
}
