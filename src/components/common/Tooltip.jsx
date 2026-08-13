import { Children, cloneElement, useCallback, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import styles from './Tooltip.module.css'

/**
 * Lightweight, on-brand hover tooltip.
 *
 * Renders into a body-level portal with fixed positioning so it escapes the
 * sidebar `.surface` (which clips overflow). Clones its single child rather
 * than wrapping it, so the trigger stays a direct flex/grid item and the DOM
 * structure is untouched.
 *
 * Placement is auto-flipped under RTL for the horizontal directions.
 */
export default function Tooltip({
  label,
  placement = 'right',
  delay = 110,
  disabled = false,
  children,
}) {
  const child = Children.only(children)
  const triggerRef = useRef(null)
  const tipRef = useRef(null)
  const timerRef = useRef(null)
  const [rect, setRect] = useState(null)
  const [pos, setPos] = useState(null)

  const isRtl = typeof document !== 'undefined' && document.dir === 'rtl'
  const place = isRtl
    ? placement === 'right' ? 'left' : placement === 'left' ? 'right' : placement
    : placement

  const show = useCallback(() => {
    const el = triggerRef.current
    if (!el || disabled || !label) return
    clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => {
      setRect(el.getBoundingClientRect())
    }, delay)
  }, [disabled, label, delay])

  const hide = useCallback(() => {
    clearTimeout(timerRef.current)
    setRect(null)
    setPos(null)
  }, [])

  // If the tooltip is disabled while visible, hide it immediately so it
  // doesn't visually overlap interactive menus that may have opened.
  useLayoutEffect(() => {
    if (disabled) {
      clearTimeout(timerRef.current)
      setRect(null)
      setPos(null)
    }
  }, [disabled])

  // Measure the tooltip once it's in the DOM, then place it relative to the
  // trigger. Done in a layout effect so there's no visible jump.
  useLayoutEffect(() => {
    if (!rect || !tipRef.current) return
    const gap = 10
    const tip = tipRef.current.getBoundingClientRect()
    let top = 0
    let left = 0
    switch (place) {
      case 'left':
        top = rect.top + rect.height / 2 - tip.height / 2
        left = rect.left - gap - tip.width
        break
      case 'bottom':
        top = rect.bottom + gap
        left = rect.left + rect.width / 2 - tip.width / 2
        break
      case 'top':
        top = rect.top - gap - tip.height
        left = rect.left + rect.width / 2 - tip.width / 2
        break
      case 'right':
      default:
        top = rect.top + rect.height / 2 - tip.height / 2
        left = rect.right + gap
    }
    // Keep it on-screen with a small viewport margin.
    const m = 8
    left = Math.max(m, Math.min(left, window.innerWidth - tip.width - m))
    top = Math.max(m, Math.min(top, window.innerHeight - tip.height - m))
    setPos({ top, left })
  }, [rect, place])

  const setTriggerRef = useCallback((node) => {
    triggerRef.current = node
    const { ref } = child
    if (typeof ref === 'function') ref(node)
    else if (ref && typeof ref === 'object') ref.current = node
  }, [child])

  const chain = (own, mine) => (e) => {
    if (typeof own === 'function') own(e)
    mine(e)
  }

  const trigger = cloneElement(child, {
    ref: setTriggerRef,
    onMouseEnter: chain(child.props.onMouseEnter, show),
    onMouseLeave: chain(child.props.onMouseLeave, hide),
    onFocus: chain(child.props.onFocus, show),
    onBlur: chain(child.props.onBlur, hide),
  })

  return (
    <>
      {trigger}
      {rect && label && createPortal(
        <div
          ref={tipRef}
          role="tooltip"
          className={`${styles.tooltip} ${styles[place]}`}
          style={pos ? { top: pos.top, left: pos.left, opacity: 1 } : { top: -9999, left: -9999, opacity: 0 }}
        >
          {label}
        </div>,
        document.body,
      )}
    </>
  )
}
