import { useEffect, useRef, useState } from 'react'

function normalizeText(value) {
  return String(value || '').replace(/\s+/g, ' ').trim()
}

function toWords(value) {
  const normalized = normalizeText(value)
  return normalized ? normalized.split(' ') : []
}

export default function AnimatedWordText({
  text,
  as: Tag = 'span',
  className,
  deleteMs = 55,
  typeMs = 85,
  holdMs = 120,
}) {
  const initial = normalizeText(text)
  const [displayed, setDisplayed] = useState(initial)

  const displayedRef = useRef(initial)
  const timersRef = useRef([])
  const runIdRef = useRef(0)
  const didInitRef = useRef(false)

  const clearTimers = () => {
    for (const timerId of timersRef.current) {
      clearTimeout(timerId)
    }
    timersRef.current = []
  }

  useEffect(() => {
    return () => {
      clearTimers()
    }
  }, [])

  useEffect(() => {
    const target = normalizeText(text)

    if (!didInitRef.current) {
      didInitRef.current = true
      displayedRef.current = target
      setDisplayed(target)
      return
    }

    const current = displayedRef.current
    if (current === target) return

    clearTimers()
    runIdRef.current += 1
    const runId = runIdRef.current

    const sourceWords = toWords(current)
    const targetWords = toWords(target)

    const schedule = (fn, delay) => {
      const timerId = setTimeout(fn, delay)
      timersRef.current.push(timerId)
    }

    const typeFrom = (index) => {
      if (runIdRef.current !== runId) return
      if (index > targetWords.length) return

      const next = targetWords.slice(0, index).join(' ')
      displayedRef.current = next
      setDisplayed(next)

      if (index < targetWords.length) {
        schedule(() => typeFrom(index + 1), typeMs)
      }
    }

    const deleteFrom = (index) => {
      if (runIdRef.current !== runId) return
      if (index < 0) return

      const next = sourceWords.slice(0, index).join(' ')
      displayedRef.current = next
      setDisplayed(next)

      if (index > 0) {
        schedule(() => deleteFrom(index - 1), deleteMs)
      } else {
        schedule(() => typeFrom(1), holdMs)
      }
    }

    deleteFrom(sourceWords.length)

    return () => {
      clearTimers()
    }
  }, [deleteMs, holdMs, text, typeMs])

  return (
    <Tag className={className} dir="auto">
      {displayed}
    </Tag>
  )
}
