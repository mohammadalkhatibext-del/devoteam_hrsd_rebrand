import { Component } from 'react'
import styles from './RouteErrorBoundary.module.css'

/**
 * Catches render-time failures inside the routed area.
 *
 * The case that motivated it (BUG-U16): a production deploy replaces the hashed
 * chunks under anyone who already has the app open, so their next lazy import
 * 404s. Without a boundary the resulting TypeError unmounts the whole React
 * tree — blank white page, no message, recoverable only by a manual reload.
 *
 * A chunk-load failure is specifically recoverable by reloading (the reload
 * fetches the current index and its current chunk names), so it gets its own
 * copy and a primary "Reload" action. Anything else falls back to a generic
 * message with the same escape hatch.
 *
 * Class component by necessity — React exposes error boundaries only through
 * the class lifecycle.
 */

// Vite/Rollup surface a missing chunk with these shapes across browsers.
const CHUNK_ERROR_PATTERNS = [
  /failed to fetch dynamically imported module/i,
  /error loading dynamically imported module/i,
  /importing a module script failed/i,
  /loading chunk \d+ failed/i,
  /'text\/html' is not a valid javascript mime type/i,
]

function isChunkLoadError(error) {
  const text = `${error?.name ?? ''} ${error?.message ?? ''}`
  return CHUNK_ERROR_PATTERNS.some((re) => re.test(text))
}

export default class RouteErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    // Keep the real stack in the console — the user-facing copy deliberately
    // says nothing about modules or chunks.
    console.error('[route] render failed:', error, info?.componentStack)
  }

  componentDidUpdate(prevProps) {
    // A boundary that stays tripped after the user navigates elsewhere would
    // strand them on the error card. Reset when the route key changes.
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null })
    }
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children

    const { strings } = this.props
    const stale = isChunkLoadError(error)

    return (
      <div className={styles.wrap} role="alert">
        <div className={styles.card}>
          <i className={`fas fa-triangle-exclamation ${styles.icon}`} aria-hidden="true" />
          <h1 className={styles.title}>
            {stale
              ? (strings?.routeStaleTitle ?? 'A new version is available')
              : (strings?.routeErrorTitle ?? 'Something went wrong')}
          </h1>
          <p className={styles.message}>
            {stale
              ? (strings?.routeStaleBody ?? 'This page could not be loaded because the app was updated. Reload to get the latest version.')
              : (strings?.routeErrorBody ?? 'This page could not be displayed. Reloading usually fixes it.')}
          </p>
          <button
            type="button"
            className={styles.action}
            onClick={() => window.location.reload()}
          >
            <i className="fas fa-rotate-right" aria-hidden="true" />
            {strings?.routeErrorReload ?? 'Reload'}
          </button>
        </div>
      </div>
    )
  }
}
