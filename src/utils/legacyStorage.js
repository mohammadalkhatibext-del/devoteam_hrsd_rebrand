// One-time cleanup of pre-rebrand browser storage.
//
// The app used to namespace its localStorage under `hrsd_*`; everything it
// writes today uses `dvt_*`. Nothing in src/ reads or writes the old keys any
// more, so anyone who used the product before the Devoteam rebrand is just
// carrying dead entries around — stale auth-adjacent values that show up in
const LEGACY_PREFIX = 'hrsd_'

export function purgeLegacyBrandStorage() {
  if (typeof localStorage === 'undefined') return 0

  let removed = 0
  try {
    // Collect first, delete after: removing during the index walk reshuffles
    // localStorage and silently skips every other key.
    const stale = []
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i)
      if (key && key.startsWith(LEGACY_PREFIX)) stale.push(key)
    }
    for (const key of stale) {
      localStorage.removeItem(key)
      removed += 1
    }
  } catch {
    // Storage unavailable (private mode, sandboxed iframe, quota) — the
    // cleanup is best-effort and never worth breaking startup over.
    return removed
  }
  return removed
}
