/**
 * Parse a timestamp coming from the backend.
 *
 * chat_history rows return naive ISO strings — "2026-08-16T23:46:51.316090",
 * no trailing Z and no offset — but the value IS UTC. `new Date(s)` on a
 * date-time string with no timezone designator parses it as LOCAL time, so a
 * message written at 23:46 UTC rendered as "11:46 PM" for a UTC+3 viewer
 * instead of the correct "2:46 AM". Messages that had never left the browser
 * carried real local Dates, so the same conversation could show two different
 * times for the same message depending on which path hydrated it.
 *
 * Anything already carrying a zone (Z or ±HH:MM) is passed through untouched.
 *
 * @param {string|number|Date|null|undefined} value
 * @returns {Date} the parsed date, or the current time when value is absent
 */
export function parseBackendDate(value) {
  if (value === null || value === undefined || value === '') return new Date()
  if (value instanceof Date) return value
  if (typeof value === 'number') return new Date(value)

  // Normalise "YYYY-MM-DD HH:MM:SS" (space separator) to the ISO 'T' form —
  // the space variant is not required to parse in every engine.
  const text = String(value).trim().replace(' ', 'T')
  const hasTimezone = /(?:[zZ]|[+-]\d{2}:?\d{2})$/.test(text)
  const parsed = new Date(hasTimezone ? text : `${text}Z`)

  // Never hand back an Invalid Date — a bad string should degrade to "now"
  // rather than render as "NaN:NaN" in the bubble.
  return Number.isNaN(parsed.getTime()) ? new Date() : parsed
}
