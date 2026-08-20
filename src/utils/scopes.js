/**
 * The CEO role and document scope.
 *
 * The UI says "CEO"; the deployed backend stores and returns "minister" (and
 * every JWT already issued carries it). Both spellings are accepted so the app
 * works against a backend of either vintage during a rolling deploy — see
 * backend/auth/scopes.py for the matching server-side contract (BUG-C11).
 */

export const CEO_SCOPE = 'ceo'
export const STORED_CEO_SCOPE = 'minister'

const CEO_ALIASES = new Set([CEO_SCOPE, STORED_CEO_SCOPE])

/** True when the user holds the CEO role under either spelling. */
export function isCeoRole(role) {
  return CEO_ALIASES.has(String(role || '').trim().toLowerCase())
}

/** True when the value names the CEO document scope under either spelling. */
export function isCeoScope(scope) {
  return CEO_ALIASES.has(String(scope || '').trim().toLowerCase())
}
