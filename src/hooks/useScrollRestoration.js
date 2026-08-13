import { useEffect, useRef } from 'react'
import { useLocation, useNavigationType } from 'react-router-dom'

// Each page renders a single scrollable wrapper inside <main>. We snapshot the
// scrollTop of every scrollable descendant on scroll, keyed by the React Router
// location key, and replay it on POP (browser back/forward) so the user lands
// where they left off.
function findScrollables() {
  const root = document.querySelector('main')
  if (!root) return []
  const out = []
  for (const el of root.querySelectorAll('*')) {
    const style = window.getComputedStyle(el)
    const oy = style.overflowY
    if ((oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight + 1) {
      out.push(el)
    }
  }
  return out
}

export function useScrollRestoration() {
  const location = useLocation()
  const navType = useNavigationType()
  const prevKeyRef = useRef(null)

  useEffect(() => {
    const storageKey = `dvt_scroll:${location.key}`
    const isPop = navType === 'POP'
    const isNewKey = prevKeyRef.current !== location.key
    prevKeyRef.current = location.key

    let scrollables = []
    let handler = null
    let raf = 0
    let alive = true

    const saveSnapshot = () => {
      try {
        sessionStorage.setItem(
          storageKey,
          JSON.stringify(scrollables.map((el) => el.scrollTop)),
        )
      } catch { /* storage unavailable — non-critical */ }
    }

    const attach = () => {
      if (!alive) return
      scrollables = findScrollables()
      if (scrollables.length === 0) {
        raf = window.requestAnimationFrame(attach)
        return
      }

      if (isPop) {
        try {
          const saved = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
          if (Array.isArray(saved)) {
            scrollables.forEach((el, i) => {
              if (typeof saved[i] === 'number') el.scrollTop = saved[i]
            })
          }
        } catch { /* malformed entry — ignore */ }
      } else if (isNewKey) {
        scrollables.forEach((el) => { el.scrollTop = 0 })
      }

      handler = () => saveSnapshot()
      scrollables.forEach((el) => el.addEventListener('scroll', handler, { passive: true }))
    }

    // Defer the first pass to the next frame. findScrollables() runs
    // getComputedStyle + layout reads over the whole <main> subtree; running
    // it synchronously inside the effect (right after the route's DOM mounts,
    // while styles are freshly invalidated) forces a costly synchronous
    // reflow. rAF lets the browser flush layout once first, then our reads hit
    // a clean tree. It still fires before paint, so POP scroll restoration
    // lands in the same frame with no visible jump.
    raf = window.requestAnimationFrame(attach)

    return () => {
      alive = false
      if (raf) window.cancelAnimationFrame(raf)
      if (handler) {
        saveSnapshot()
        scrollables.forEach((el) => el.removeEventListener('scroll', handler))
      }
    }
  }, [location.key, navType])
}
