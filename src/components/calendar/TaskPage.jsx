import { useState, useRef, useEffect, useCallback } from 'react'
import styles from './TaskPage.module.css'
import calStyles from '@/app/calendar/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import TimePicker from '@/components/calendar/TimePicker'

/* ── Block helpers ─────────────────────────────────────── */

let _seq = 0
function makeBlock(type = 'paragraph', content = '', id) {
  return { id: id ?? `b${Date.now()}${++_seq}`, type, content, checked: false }
}

function parseBlocks(raw) {
  if (!raw) return [makeBlock()]
  try {
    const parsed = JSON.parse(raw)
    if (Array.isArray(parsed) && parsed.length > 0 && parsed[0]?.id) {
      return parsed.map(b => ({
        id: b.id,
        type: b.type || 'paragraph',
        content: b.content || '',
        checked: !!b.checked,
      }))
    }
  } catch {}
  if (raw.trim()) return [makeBlock('paragraph', raw.trim())]
  return [makeBlock()]
}

function serializeBlocks(blocks) {
  return JSON.stringify(
    blocks.map(({ id, type, content, checked }) => ({ id, type, content, checked }))
  )
}

/* ── Slash commands & markdown shortcuts ───────────────── */

const COMMANDS = [
  { id: 'h1',     label: 'Heading 1', icon: 'fa-heading',      hint: 'Large section title',  type: 'h1' },
  { id: 'h2',     label: 'Heading 2', icon: 'fa-heading',      hint: 'Medium section title', type: 'h2' },
  { id: 'h3',     label: 'Heading 3', icon: 'fa-heading',      hint: 'Small section title',  type: 'h3' },
  { id: 'bullet', label: 'Bullet',    icon: 'fa-list-ul',      hint: 'Bullet list item',     type: 'bullet' },
  { id: 'b',      label: 'Bullet',    icon: 'fa-list-ul',      hint: 'Bullet list item',     type: 'bullet' },
  { id: 'todo',   label: 'To-do',     icon: 'fa-square-check', hint: 'Checkbox sub-task',    type: 'todo' },
  { id: 't',      label: 'To-do',     icon: 'fa-square-check', hint: 'Checkbox sub-task',    type: 'todo' },
]

const UNIQUE_COMMANDS = COMMANDS.filter((c, i, arr) => arr.findIndex(x => x.type === c.type) === i)

function filterCommands(query) {
  if (!query) return UNIQUE_COMMANDS
  const q = query.toLowerCase()
  return UNIQUE_COMMANDS.filter(c =>
    c.id.startsWith(q) || c.label.toLowerCase().startsWith(q)
  )
}

function detectInlineCommand(content) {
  if (!content.trimStart().startsWith('/')) return null
  const trimmed = content.trimStart()
  for (const cmd of COMMANDS) {
    const slash = '/' + cmd.id
    if (trimmed === slash || trimmed.startsWith(slash + ' ')) {
      return { type: cmd.type, rest: trimmed.slice(slash.length).trimStart() }
    }
  }
  return null
}

const MD_SHORTCUTS = {
  '- ':   'bullet',
  '* ':   'bullet',
  '[] ':  'todo',
  '[ ] ': 'todo',
  '# ':   'h1',
  '## ':  'h2',
  '### ': 'h3',
}

// Longest trigger first so "### " is tested before "# " and "[ ] " before "[] ".
const MD_SHORTCUT_ENTRIES = Object.entries(MD_SHORTCUTS)
  .sort((a, b) => b[0].length - a[0].length)

/**
 * Detect a markdown shortcut typed at the start of a block.
 *
 * Requiring the caret to sit exactly at the end of the trigger is what keeps
 * this to a start-of-line gesture: it fires for "- " typed into an empty block
 * and for "- " typed in front of existing text, but never for a "- " that
 * appears mid-sentence or arrives by paste.
 *
 * Returns { type, rest } where `rest` is the line with the trigger consumed.
 */
function detectMdShortcut(value, caret) {
  for (const [trigger, type] of MD_SHORTCUT_ENTRIES) {
    if (value.startsWith(trigger) && caret === trigger.length) {
      return { type, rest: value.slice(trigger.length) }
    }
  }
  return null
}

/* ── Time helpers ──────────────────────────────────────── */

function to12Hour(t24) {
  if (!t24) return ''
  if (/AM|PM/i.test(t24)) return t24
  const [hStr, mStr = '00'] = String(t24).split(':')
  let h = parseInt(hStr, 10)
  if (!isFinite(h)) h = 9
  const period = h >= 12 ? 'PM' : 'AM'
  const h12 = ((h + 11) % 12) + 1
  return `${String(h12).padStart(2, '0')}:${mStr} ${period}`
}

function to24Hour(t12) {
  if (!t12) return ''
  if (!/AM|PM/i.test(t12)) return String(t12).slice(0, 5)
  const match = t12.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i)
  if (!match) return '09:00'
  let h = parseInt(match[1], 10)
  const m = match[2]
  const period = match[3].toUpperCase()
  if (period === 'PM' && h !== 12) h += 12
  if (period === 'AM' && h === 12) h = 0
  return `${String(h).padStart(2, '0')}:${m}`
}

function toMinutes(t24) {
  if (!t24) return null
  const [hRaw, mRaw] = String(t24).split(':')
  const h = parseInt(hRaw, 10)
  const m = parseInt(mRaw, 10)
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null
  return h * 60 + m
}

function autoGrow(el) {
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight}px`
}

/* ── Caret line helpers ────────────────────────────────── */

function caretColumn(ta, pos = ta.selectionStart) {
  const before = ta.value.slice(0, pos)
  const lastNL = before.lastIndexOf('\n')
  return lastNL === -1 ? pos : pos - lastNL - 1
}

function isAtTopLine(ta) {
  return !ta.value.slice(0, ta.selectionStart).includes('\n')
}

function isAtBottomLine(ta) {
  return !ta.value.slice(ta.selectionStart).includes('\n')
}

function offsetForLastLineCol(text, col) {
  const lastNL = text.lastIndexOf('\n')
  const lineStart = lastNL === -1 ? 0 : lastNL + 1
  const lineLen = text.length - lineStart
  return lineStart + Math.min(col, lineLen)
}

function offsetForFirstLineCol(text, col) {
  const firstNL = text.indexOf('\n')
  const lineLen = firstNL === -1 ? text.length : firstNL
  return Math.min(col, lineLen)
}

/* ── Slash menu ────────────────────────────────────────── */

function SlashMenu({ commands, activeIdx, onSelect }) {
  const listRef = useRef(null)

  useEffect(() => {
    listRef.current?.children[activeIdx]?.scrollIntoView({ block: 'nearest' })
  }, [activeIdx])

  if (commands.length === 0) return null

  return (
    <div className={styles.slashMenu} ref={listRef}>
      {commands.map((cmd, i) => (
        <button
          key={cmd.type}
          type="button"
          className={`${styles.slashItem} ${i === activeIdx ? styles.slashItemActive : ''}`}
          onMouseDown={e => { e.preventDefault(); onSelect(cmd) }}
        >
          <span className={styles.slashIcon}><i className={`fas ${cmd.icon}`} /></span>
          <span className={styles.slashLabel}>{cmd.label}</span>
          <span className={styles.slashHint}>{cmd.hint}</span>
          <kbd className={styles.slashKbd}>/{cmd.id}</kbd>
        </button>
      ))}
    </div>
  )
}

/* ── Block line ────────────────────────────────────────── */

function BlockLine({
  block, isOnly, focusRequest,
  onUpdate, onSplit, onBackspaceAtStart, onRemove,
  onArrowUp, onArrowDown, onArrowToPrevEnd, onArrowToNextStart,
  onPasteLines,
}) {
  const ref = useRef(null)
  const [slashQuery, setSlashQuery] = useState(null)
  const [menuIdx, setMenuIdx] = useState(0)
  const visibleCmds = slashQuery !== null ? filterCommands(slashQuery) : []

  // Focus this block when the parent asks
  useEffect(() => {
    if (!focusRequest || focusRequest.id !== block.id || !ref.current) return
    const ta = ref.current
    ta.focus()
    let pos = focusRequest.pos
    if (pos === 'end') pos = ta.value.length
    else if (pos === 'start') pos = 0
    else if (typeof pos !== 'number') pos = ta.value.length
    pos = Math.max(0, Math.min(pos, ta.value.length))
    ta.setSelectionRange(pos, pos)
  }, [focusRequest, block.id])

  useEffect(() => { autoGrow(ref.current) }, [block.content, block.type])

  function handleInput(e) {
    const val = e.target.value
    autoGrow(e.target)

    // Markdown shortcut: the trigger is consumed and the block changes type,
    // keeping whatever text followed it. Matching the whole value exactly (the
    // previous rule) meant the shortcut only ever fired on a completely empty
    // block and silently did nothing otherwise.
    if (block.type === 'paragraph') {
      const md = detectMdShortcut(val, e.target.selectionStart)
      if (md) {
        onUpdate(block.id, { type: md.type, content: md.rest })
        setSlashQuery(null)
        return
      }
    }

    onUpdate(block.id, { content: val })
    if (val.startsWith('/')) {
      setSlashQuery(val.slice(1))
      setMenuIdx(0)
    } else {
      setSlashQuery(null)
    }
  }

  function applyCmd(cmd) {
    setSlashQuery(null)
    setMenuIdx(0)
    onUpdate(block.id, { type: cmd.type, content: '' })
    setTimeout(() => ref.current?.focus(), 0)
  }

  function handlePaste(e) {
    const text = e.clipboardData?.getData('text/plain') ?? ''
    if (!text.includes('\n')) return // single-line → default paste
    e.preventDefault()
    const ta = ref.current
    if (!ta) return
    const before = ta.value.slice(0, ta.selectionStart)
    const after  = ta.value.slice(ta.selectionEnd)
    const lines  = text.split(/\r?\n/)
    onPasteLines(block.id, before, lines, after)
  }

  function handleKeyDown(e) {
    // Slash menu navigation has priority
    if (slashQuery !== null && visibleCmds.length > 0) {
      if (e.key === 'ArrowDown')  { e.preventDefault(); setMenuIdx(i => (i + 1) % visibleCmds.length); return }
      if (e.key === 'ArrowUp')    { e.preventDefault(); setMenuIdx(i => (i - 1 + visibleCmds.length) % visibleCmds.length); return }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); applyCmd(visibleCmds[menuIdx]); return }
      if (e.key === 'Escape')     { e.preventDefault(); setSlashQuery(null); return }
    }

    const ta = ref.current
    if (!ta) return
    const start = ta.selectionStart
    const end   = ta.selectionEnd
    const len   = ta.value.length

    // ── Enter: split at caret ──────────────────────────
    // Shift+Enter falls through and inserts a soft newline (native textarea behavior).
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      const inline = detectInlineCommand(block.content)
      if (inline) {
        onUpdate(block.id, { type: inline.type, content: inline.rest })
        setSlashQuery(null)
        return
      }
      onSplit(block.id, start, end)
      return
    }

    // ── Backspace at very start ────────────────────────
    if (e.key === 'Backspace' && start === 0 && end === 0) {
      // Empty list/heading → demote to paragraph (don't lose the block)
      if (block.content === '' && block.type !== 'paragraph') {
        e.preventDefault()
        onUpdate(block.id, { type: 'paragraph' })
        return
      }
      // Non-empty styled block → demote first (Notion two-step)
      if (block.content !== '' && block.type !== 'paragraph') {
        e.preventDefault()
        onUpdate(block.id, { type: 'paragraph' })
        return
      }
      // Paragraph (empty or with content) → merge into previous
      e.preventDefault()
      onBackspaceAtStart(block.id)
      return
    }

    // ── Vertical arrow keys: cross block when at top/bottom line ──
    if (e.key === 'ArrowUp' && !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey) {
      if (isAtTopLine(ta)) {
        e.preventDefault()
        onArrowUp(block.id, caretColumn(ta, start))
      }
      return
    }
    if (e.key === 'ArrowDown' && !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey) {
      if (isAtBottomLine(ta)) {
        e.preventDefault()
        onArrowDown(block.id, caretColumn(ta, start))
      }
      return
    }

    // ── Horizontal arrow keys: hop across block edges ──
    if (e.key === 'ArrowLeft' &&
        !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey &&
        start === 0 && end === 0) {
      e.preventDefault()
      onArrowToPrevEnd(block.id)
      return
    }
    if (e.key === 'ArrowRight' &&
        !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey &&
        start === len && end === len) {
      e.preventDefault()
      onArrowToNextStart(block.id)
      return
    }
  }

  /* placeholder per block type */
  const placeholder =
    isOnly                      ? "Write, or press '/' for commands"
    : block.type === 'bullet'   ? 'List item'
    : block.type === 'todo'     ? 'To-do'
    : block.type === 'h1'       ? 'Heading 1'
    : block.type === 'h2'       ? 'Heading 2'
    : block.type === 'h3'       ? 'Heading 3'
    : ''

  /* Stable JSX tree — gutter slot is always present so React can preserve
     the textarea (and its focus) across type changes. */
  const isBullet = block.type === 'bullet'
  const isTodo   = block.type === 'todo'

  const rowClass = [
    styles.blockRow,
    isBullet && styles.blockRowBullet,
    isTodo   && styles.blockRowTodo,
  ].filter(Boolean).join(' ')

  const gutterClass = [
    styles.blockGutter,
    isBullet && styles.blockGutterBullet,
    isTodo   && styles.blockGutterTodo,
  ].filter(Boolean).join(' ')

  const inputClass = [
    styles.blockInput,
    isTodo && block.checked && styles.blockTodoDone,
    styles[`bt_${block.type}`] || '',
  ].filter(Boolean).join(' ')

  return (
    <div className={rowClass}>
      <div className={gutterClass} aria-hidden={!(isBullet || isTodo)}>
        {isBullet && <span className={styles.bulletDot} aria-hidden="true" />}
        {isTodo && (
          <button
            type="button"
            tabIndex={-1}
            className={`${styles.todoBox} ${block.checked ? styles.todoBoxChecked : ''}`}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => onUpdate(block.id, { checked: !block.checked })}
          >
            {block.checked && <i className="fas fa-check" />}
          </button>
        )}
      </div>
      <div className={styles.blockWrap}>
        <textarea
          ref={ref}
          rows={1}
          className={inputClass}
          value={block.content}
          onChange={handleInput}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder={placeholder}
          spellCheck={true}
        />
        {slashQuery !== null && visibleCmds.length > 0 && (
          <SlashMenu commands={visibleCmds} activeIdx={menuIdx} onSelect={applyCmd} />
        )}
      </div>
    </div>
  )
}

/* ── Task page ─────────────────────────────────────────── */

export default function TaskPage({ event, onBack, onUpdate, onDelete }) {
  const { strings } = useLanguage()

  const [title, setTitle]         = useState(event.title || '')
  const [priority, setPriority]   = useState(event.priority || 'medium')
  const [hasTime, setHasTime]     = useState(!!(event.time && event.time.trim()))
  const [startTime, setStartTime] = useState(to24Hour(event.time))
  const [endTime, setEndTime]     = useState(to24Hour(event.endTime))
  const [location, setLocation]   = useState(event.location || '')
  const [blocks, setBlocks]       = useState(() => parseBlocks(event.details || event.description))
  const [focusRequest, setFocusRequest] = useState(null)
  const [confirmDelete, setConfirmDelete] = useState(false)

  const titleRef  = useRef(null)
  const saveTimer = useRef(null)
  const pendingPatchRef = useRef({})
  const hasPendingSaveRef = useRef(false)

  // Keep a ref of latest state for the debounced save
  const stateRef = useRef({})
  stateRef.current = { title, priority, hasTime, startTime, endTime, location, blocks }

  // Keep a ref of latest blocks so synchronous handlers (split, merge, paste,
  // arrow nav) can compute against the truth without waiting for React state.
  const blocksRef = useRef(blocks)
  blocksRef.current = blocks

  const persistSave = useCallback((overrides = {}) => {
    const s = stateRef.current
    const useHasTime = overrides.hasTime ?? s.hasTime
    hasPendingSaveRef.current = false
    pendingPatchRef.current = {}
    return onUpdate(event.id, {
      title:    overrides.title    ?? s.title,
      priority: overrides.priority ?? s.priority,
      time:     useHasTime ? to12Hour(overrides.startTime ?? s.startTime) : '',
      endTime:  useHasTime ? to12Hour(overrides.endTime   ?? s.endTime)   : '',
      location: overrides.location ?? s.location,
      details:  overrides.details  ?? serializeBlocks(s.blocks),
      date:     event.date,
    })
  }, [event.id, event.date, onUpdate])

  const scheduleSave = useCallback((overrides = {}) => {
    pendingPatchRef.current = { ...pendingPatchRef.current, ...overrides }
    hasPendingSaveRef.current = true
    clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => {
      const patch = pendingPatchRef.current
      saveTimer.current = null
      void persistSave(patch)
    }, 700)
  }, [persistSave])

  const flushPendingSave = useCallback(async () => {
    if (saveTimer.current) {
      clearTimeout(saveTimer.current)
      saveTimer.current = null
    }
    if (!hasPendingSaveRef.current) return
    const patch = pendingPatchRef.current
    await persistSave(patch)
  }, [persistSave])

  useEffect(() => () => {
    if (saveTimer.current) {
      clearTimeout(saveTimer.current)
      saveTimer.current = null
    }
    if (hasPendingSaveRef.current) {
      // Best-effort flush to avoid dropping the last rapid edit on unmount.
      void persistSave(pendingPatchRef.current)
    }
  }, [persistSave])

  useEffect(() => {
    setTitle(event.title || '')
    setPriority(event.priority || 'medium')
    const ht = !!(event.time && event.time.trim())
    setHasTime(ht)
    setStartTime(to24Hour(event.time))
    setEndTime(to24Hour(event.endTime))
    setLocation(event.location || '')
    setBlocks(parseBlocks(event.details || event.description))
    setFocusRequest(null)
    setConfirmDelete(false)
  }, [event.id]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { autoGrow(titleRef.current) }, [title])

  async function handleBackClick() {
    await flushPendingSave()
    onBack()
  }

  /* meta handlers */
  function handleTitleChange(e) {
    autoGrow(e.target)
    const val = e.target.value
    setTitle(val)
    scheduleSave({ title: val })
  }

  function handleTitleKeyDown(e) {
    // Enter from title → jump into the first block (don't insert newline)
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      const first = blocksRef.current[0]
      if (first) setFocusRequest({ id: first.id, pos: 'start' })
      return
    }
    // ArrowDown at last line → jump to first block
    if (e.key === 'ArrowDown' && !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey) {
      const ta = e.currentTarget
      if (isAtBottomLine(ta)) {
        e.preventDefault()
        const first = blocksRef.current[0]
        if (first) setFocusRequest({ id: first.id, pos: 'start' })
      }
    }
  }

  function handlePriority(p)   { setPriority(p);  scheduleSave({ priority: p }) }
  function handleTimeToggle(e) { const v = e.target.checked; setHasTime(v); scheduleSave({ hasTime: v }) }
  function handleLocation(e)   { const v = e.target.value;  setLocation(v); scheduleSave({ location: v }) }

  function handleStartTime(val) {
    const nextStart = val
    let nextEnd = endTime
    const sm = toMinutes(nextStart), em = toMinutes(endTime)
    if (sm != null && em != null && em < sm) { nextEnd = nextStart; setEndTime(nextEnd) }
    setStartTime(nextStart)
    scheduleSave({ startTime: nextStart, endTime: nextEnd })
  }

  function handleEndTime(val) {
    const nextEnd = val
    const sm = toMinutes(startTime), em = toMinutes(nextEnd)
    const finalEnd = sm != null && em != null && em < sm ? startTime : nextEnd
    setEndTime(finalEnd)
    scheduleSave({ endTime: finalEnd })
  }

  /* ── Block operations ─────────────────────────────── */

  function commitBlocks(next) {
    setBlocks(next)
    scheduleSave({ details: serializeBlocks(next) })
  }

  function updateBlock(id, patch) {
    const next = blocksRef.current.map(b => b.id === id ? { ...b, ...patch } : b)
    commitBlocks(next)
  }

  function addBlockAfter(afterId, type = 'paragraph', focusPos = 'start') {
    const nb = makeBlock(type)
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === afterId)
    const insertAt = idx === -1 ? curr.length : idx + 1
    const next = [...curr.slice(0, insertAt), nb, ...curr.slice(insertAt)]
    commitBlocks(next)
    setFocusRequest({ id: nb.id, pos: focusPos })
  }

  // Split current block at the caret. Empty list/todo items demote instead.
  function splitBlock(id, start, end) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1) return
    const block = curr[idx]

    if ((block.type === 'bullet' || block.type === 'todo') && block.content === '') {
      updateBlock(id, { type: 'paragraph' })
      return
    }

    const lo = Math.min(start, end)
    const hi = Math.max(start, end)
    const before = block.content.slice(0, lo)
    const after  = block.content.slice(hi)
    const isList = block.type === 'bullet' || block.type === 'todo'
    const nextType = isList ? block.type : 'paragraph'
    const nb = makeBlock(nextType, after)

    const updated = curr.map(b => b.id === id ? { ...b, content: before } : b)
    const next = [...updated.slice(0, idx + 1), nb, ...updated.slice(idx + 1)]
    commitBlocks(next)
    setFocusRequest({ id: nb.id, pos: 0 })
  }

  // Backspace at start of a paragraph block:
  //   - first block, empty, only one: do nothing
  //   - first block, otherwise: do nothing (Notion keeps the leading block)
  //   - non-first: merge content into previous, focus join point
  function backspaceAtStart(id) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx <= 0) return // first block is special

    const prev = curr[idx - 1]
    const me   = curr[idx]
    const joinPoint = prev.content.length
    const merged = prev.content + me.content

    const next = curr
      .map(b => b.id === prev.id ? { ...b, content: merged } : b)
      .filter(b => b.id !== me.id)
    commitBlocks(next)
    setFocusRequest({ id: prev.id, pos: joinPoint })
  }

  function removeBlock(id) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1) return
    if (curr.length === 1) {
      const next = curr.map(b => b.id === id ? { ...b, content: '', type: 'paragraph', checked: false } : b)
      commitBlocks(next)
      return
    }
    const target = curr[idx - 1] ?? curr[idx + 1]
    const next = curr.filter(b => b.id !== id)
    commitBlocks(next)
    if (target) setFocusRequest({ id: target.id, pos: 'end' })
  }

  /* ── Arrow navigation ─────────────────────────────── */

  function arrowUp(id, col) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1) return
    if (idx === 0) {
      // Jump to title at column
      const ta = titleRef.current
      if (!ta) return
      ta.focus()
      const pos = Math.min(col, ta.value.length)
      ta.setSelectionRange(pos, pos)
      return
    }
    const prev = curr[idx - 1]
    setFocusRequest({ id: prev.id, pos: offsetForLastLineCol(prev.content, col) })
  }

  function arrowDown(id, col) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1 || idx === curr.length - 1) return
    const nx = curr[idx + 1]
    setFocusRequest({ id: nx.id, pos: offsetForFirstLineCol(nx.content, col) })
  }

  function arrowToPrevEnd(id) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1) return
    if (idx === 0) {
      const ta = titleRef.current
      if (!ta) return
      ta.focus()
      const pos = ta.value.length
      ta.setSelectionRange(pos, pos)
      return
    }
    setFocusRequest({ id: curr[idx - 1].id, pos: 'end' })
  }

  function arrowToNextStart(id) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1 || idx === curr.length - 1) return
    setFocusRequest({ id: curr[idx + 1].id, pos: 'start' })
  }

  /* ── Multi-line paste ─────────────────────────────── */

  function pasteLines(id, before, lines, after) {
    const curr = blocksRef.current
    const idx = curr.findIndex(b => b.id === id)
    if (idx === -1) return
    const block = curr[idx]
    if (lines.length <= 1) return

    const firstContent = before + lines[0]
    const lastLine = lines[lines.length - 1]
    const lastContent = lastLine + after
    const middle = lines.slice(1, -1)

    const newType = (block.type === 'bullet' || block.type === 'todo') ? block.type : 'paragraph'
    const middleBlocks = middle.map(line => makeBlock(newType, line))
    const lastBlock = makeBlock(newType, lastContent)
    const caretInLast = lastLine.length

    const updated = curr.map(b => b.id === id ? { ...b, content: firstContent } : b)
    const next = [
      ...updated.slice(0, idx + 1),
      ...middleBlocks,
      lastBlock,
      ...updated.slice(idx + 1),
    ]
    commitBlocks(next)
    setFocusRequest({ id: lastBlock.id, pos: caretInLast })
  }

  /* ── Click below blocks adds / focuses ────────────── */

  function handleEditorAreaClick() {
    const curr = blocksRef.current
    const last = curr[curr.length - 1]
    if (!last) return
    if (last.content === '' && last.type === 'paragraph') {
      setFocusRequest({ id: last.id, pos: 'end' })
    } else {
      addBlockAfter(last.id, 'paragraph', 'start')
    }
  }

  const PRIORITY_OPTS = [
    { value: 'high',   label: strings.calPriorityHigh,   dotClass: calStyles.priorityHigh },
    { value: 'medium', label: strings.calPriorityMedium, dotClass: calStyles.priorityMedium },
    { value: 'low',    label: strings.calPriorityLow,    dotClass: calStyles.priorityLow },
  ]

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <button type="button" className={styles.backBtn} onClick={handleBackClick}>
          <i className="fas fa-arrow-left" />
          <span>{strings.back ?? 'Back'}</span>
        </button>

        <span className={styles.topBarTitle}>{strings.navTasks || 'My Tasks'}</span>

        <div className={styles.topBarRight}>
          {confirmDelete ? (
            <div className={styles.deleteConfirm}>
              <span>Delete this task?</span>
              <button type="button" className={styles.ghostBtn} onClick={() => setConfirmDelete(false)}>
                {strings.cancel || 'Cancel'}
              </button>
              <button
                type="button"
                className={styles.dangerBtn}
                onClick={() => {
                  clearTimeout(saveTimer.current)
                  saveTimer.current = null
                  hasPendingSaveRef.current = false
                  pendingPatchRef.current = {}
                  onDelete(event.id)
                  onBack()
                }}
              >
                <i className="fas fa-trash" /> Delete
              </button>
            </div>
          ) : (
            <button type="button" className={styles.ghostBtn} title="Delete task" onClick={() => setConfirmDelete(true)}>
              <i className="fas fa-trash" />
            </button>
          )}
        </div>
      </div>

      <div className={styles.body}>
        <div className={styles.bodyInner}>
          <textarea
            ref={titleRef}
            className={styles.titleInput}
            value={title}
            onChange={handleTitleChange}
            onKeyDown={handleTitleKeyDown}
            placeholder="Untitled task"
            rows={1}
          />

          <div className={styles.metaRow}>
            <div className={styles.metaGroup}>
              <span className={styles.metaLabel}>
                <i className="fas fa-flag" /> {strings.calFieldPriority}
              </span>
              <div className={styles.metaValue}>
                <div className={styles.chips}>
                  {PRIORITY_OPTS.map(opt => (
                    <button
                      key={opt.value}
                      type="button"
                      className={`${styles.chip} ${priority === opt.value ? styles[`chipActive_${opt.value}`] : ''}`}
                      onClick={() => handlePriority(opt.value)}
                    >
                      <span className={`${calStyles.priorityDot} ${opt.dotClass}`} />
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className={styles.metaGroup}>
              <span className={styles.metaLabel}>
                <i className="fas fa-clock" /> {strings.calFieldTime || 'Time'}
              </span>
              <div className={styles.metaValue}>
                <label className={styles.toggleLabel}>
                  <input
                    type="checkbox"
                    className={styles.hiddenCheck}
                    checked={hasTime}
                    onChange={handleTimeToggle}
                  />
                  <span className={`${styles.toggle} ${hasTime ? styles.toggleOn : ''}`} />
                </label>
                {hasTime && (
                  <div className={styles.timeRow}>
                    <TimePicker value={startTime} onChange={handleStartTime} ariaLabel={strings.calFieldStart || 'Start'} />
                    <span className={styles.timeSep}>→</span>
                    <TimePicker value={endTime} onChange={handleEndTime} ariaLabel={strings.calFieldEnd || 'End'} />
                  </div>
                )}
              </div>
            </div>

            <div className={styles.metaGroup}>
              <span className={styles.metaLabel}>
                <i className="fas fa-location-dot" /> {strings.calFieldLocation}
              </span>
              <div className={styles.metaValue}>
                <input
                  className={styles.locationInput}
                  value={location}
                  onChange={handleLocation}
                  placeholder="Add location"
                />
              </div>
            </div>
          </div>

          <div className={styles.editorArea}>
            <div className={styles.blocks}>
              {blocks.map((block) => (
                <BlockLine
                  key={block.id}
                  block={block}
                  isOnly={blocks.length === 1}
                  focusRequest={focusRequest}
                  onUpdate={updateBlock}
                  onSplit={splitBlock}
                  onBackspaceAtStart={backspaceAtStart}
                  onRemove={removeBlock}
                  onArrowUp={arrowUp}
                  onArrowDown={arrowDown}
                  onArrowToPrevEnd={arrowToPrevEnd}
                  onArrowToNextStart={arrowToNextStart}
                  onPasteLines={pasteLines}
                />
              ))}
            </div>

            <div className={styles.editorClickZone} onClick={handleEditorAreaClick} />
          </div>
        </div>
      </div>
    </div>
  )
}
