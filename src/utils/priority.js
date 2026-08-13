import styles from '@/app/calendar/page.module.css'

export function getPriorityClass(p) {
  if (p === 'high') return styles.priorityHigh
  if (p === 'low')  return styles.priorityLow
  return styles.priorityMedium
}

export function getPriorityLabel(p, strings) {
  if (p === 'high') return strings.calPriorityHigh
  if (p === 'low')  return strings.calPriorityLow
  return strings.calPriorityMedium
}

export function getPriorityDotClassName(p) {
  return `${styles.priorityDot} ${getPriorityClass(p)}`
}
