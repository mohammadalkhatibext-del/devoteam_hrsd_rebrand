import { useState, useRef, useCallback, useEffect } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import { SUPPORTED_DOCUMENT_ACCEPT } from '@/utils/documentFiles'
import styles from './ChatInput.module.css'

export default function ChatInput({
  onSend,
  isLoading,
  // When provided, a Stop button replaces the send button while a reply is
  // generating so the user can halt the stream. Wired to each chat hook's stop().
  onStop,
  // Inline message shown when the user tries to send while `isLoading`. Pages
  // pass a reason-specific string (e.g. "wait for the upload to finish");
  // falls back to the generic "reply still generating" copy.
  busyMessage,
  placeholder,
  hideAttach = false,
  // If provided, the paperclip calls this instead of opening a file picker.
  // Pages use it to open a richer upload modal (e.g. ConsultationUploadModal).
  onAttach,
  // Overrides the paperclip tooltip/aria-label. Lets pages describe what the
  // attach action actually does in context (e.g. "Upload a document to chat
  // about"). Falls back to the generic "Attach document" string.
  attachTitle,
  // Optional extra icon-buttons rendered just after the paperclip, inside the
  // composer. Each item: { key, icon (FA class), title, onClick, disabled? }.
  // Used e.g. by the Consultation page for a "My documents" quick-action.
  extraActions = [],
  // When true the bar above is visually connected (no top radius / border).
  flatTop = false,
  // When provided, unsent text is saved to localStorage under this key so it
  // survives tab switches and page navigation.  Use a stable, unique string per
  // agent/context (e.g. "draft:assistant", "draft:agent:<uuid>").
  draftKey,
  // Speech props (optional — passed by pages that integrate useSpeech)
  isListening = false,
  audioLevel = 0,
  transcript = '',
  sttSupported = false,
  onMicToggle,
}) {
  const { isArabic, strings } = useLanguage()
  const [text, setText] = useState(() => {
    if (!draftKey) return ''
    // localStorage may be unavailable (sandboxed iframe, private mode, quota).
    try { return localStorage.getItem(draftKey) || '' } catch { return '' }
  })
  const [inputError, setInputError] = useState('')
  // The "Press Enter to send" coaching line earns its keep exactly once —
  // after the user's first successful send it stays hidden forever.
  const [hintSeen, setHintSeen] = useState(() => {
    try { return localStorage.getItem('dvt_hint_seen') === '1' } catch { return false }
  })
  const textareaRef     = useRef(null)
  const fileInputRef    = useRef(null)
  // Composer contents at the moment dictation started; the transcript is
  // appended to this rather than replacing the textarea.
  const dictationBaseRef = useRef('')
  const hasText         = text.trim().length > 0
  const showMicButton   = Boolean(onMicToggle) && sttSupported
  const busyError       = busyMessage || strings.chatInputBusyError

  // Auto-resize on mount so a restored draft fills the textarea correctly.
  useEffect(() => {
    if (text) autoResize()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Snapshot whatever is already typed the moment dictation starts. Declared
  // before the transcript effect below so it always wins the race on the render
  // where isListening flips true.
  useEffect(() => {
    if (isListening) dictationBaseRef.current = text
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isListening])

  // When transcript changes during listening, pipe it into the textarea.
  // The transcript is APPENDED to the pre-dictation text — overwriting it
  // silently destroyed a half-written prompt on every mic click.
  useEffect(() => {
    if (isListening && transcript) {
      const base = dictationBaseRef.current
      setText(base ? `${base.replace(/\s+$/, '')} ${transcript}` : transcript)
      // Auto-resize the textarea for the new content
      const ta = textareaRef.current
      if (ta) {
        ta.style.height = 'auto'
        ta.style.height = `${Math.min(ta.scrollHeight, 180)}px`
      }
    }
  }, [isListening, transcript])

  // Drop the "still generating" notice as soon as the reply lands, so a stale
  // warning doesn't sit under a composer that is ready again.
  useEffect(() => {
    if (!isLoading) setInputError((prev) => (prev === busyError ? '' : prev))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoading])

  const autoResize = () => {
    const ta = textareaRef.current
    if (!ta) return
    ta.style.height = 'auto'
    ta.style.height = `${Math.min(ta.scrollHeight, 180)}px`
  }

  const handleChange = (e) => {
    const val = e.target.value
    setText(val)
    if (inputError && val.trim().length > 0) setInputError('')
    autoResize()
    if (draftKey) {
      try {
        if (val) localStorage.setItem(draftKey, val)
        else localStorage.removeItem(draftKey)
      } catch { /* storage unavailable — draft persistence is best-effort */ }
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const handleSend = useCallback(() => {
    // Sends are blocked while a reply streams (or a file uploads) by design —
    // but dropping them in silence left the user staring at an unsent message
    // with no signal. Reuse the inline validation line the empty-send case uses.
    if (isLoading) {
      if (text.trim()) setInputError(busyError)
      return
    }
    if (!text.trim()) {
      if (text.length > 0) setInputError(strings.chatInputEmptyError)
      return
    }
    setInputError('')
    onSend(text.trim())
    setText('')
    if (!hintSeen) {
      setHintSeen(true)
      try { localStorage.setItem('dvt_hint_seen', '1') } catch { /* non-critical */ }
    }
    if (draftKey) {
      try { localStorage.removeItem(draftKey) } catch { /* storage unavailable */ }
    }
    if (textareaRef.current) textareaRef.current.style.height = 'auto'
  }, [text, isLoading, onSend, draftKey, strings.chatInputEmptyError, busyError])

  const handleMicClick = () => {
    if (onMicToggle) onMicToggle()
  }

  // Generate waveform bar heights based on audio level
  const barScales = [0.3, 0.6, 1.0, 0.6, 0.3].map(
    (weight) => Math.max(0.15, audioLevel * weight * 2.5)
  )

  return (
    <div className={`${styles.inputWrap} ${flatTop ? styles.inputWrapFlatTop : ''}`} dir={isArabic ? 'rtl' : 'ltr'}>
      <div
        className={`${styles.inputBar} ${isLoading ? styles.loading : ''} ${isListening ? styles.listeningGlow : ''} ${flatTop ? styles.flatTop : ''}`}
      >
        {/* Bottom row: attach button + textarea + controls */}
        <div className={styles.inputRow}>
          {/* Attach button */}
          {!hideAttach && (
            <>
              <button
                className={styles.iconBtn}
                title={attachTitle || strings.chatInputAttach}
                aria-label={attachTitle || strings.chatInputAttach}
                type="button"
                onClick={() => {
                  if (onAttach) onAttach()
                  else fileInputRef.current?.click()
                }}
                disabled={isLoading || isListening}
              >
                <i className="fas fa-paperclip" aria-hidden="true" />
              </button>
              {!onAttach && (
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={SUPPORTED_DOCUMENT_ACCEPT}
                  style={{ display: 'none' }}
                />
              )}
            </>
          )}

          {/* Extra leading quick-actions (e.g. "My documents"). Icon-only with
              a tooltip; the label surfaces on hover/focus via the title. */}
          {extraActions.length > 0 && (
            <>
              {extraActions.map((action) => (
                <button
                  key={action.key}
                  className={`${styles.iconBtn} ${styles.extraAction}`}
                  title={action.title}
                  aria-label={action.title}
                  type="button"
                  onClick={action.onClick}
                  disabled={isLoading || isListening || action.disabled}
                >
                  <i className={`fas ${action.icon}`} aria-hidden="true" />
                </button>
              ))}
              <span className={styles.actionDivider} aria-hidden="true" />
            </>
          )}

          {/* Textarea */}
          <textarea
            ref={textareaRef}
            className={styles.textarea}
            dir={text ? 'auto' : (isArabic ? 'rtl' : 'ltr')}
            placeholder={isListening ? strings.voiceListening : (placeholder || 'Ask anything…')}
            rows={1}
            value={text}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
            disabled={isLoading}
            aria-label={strings.chatInputAria}
          />

          {/* Right side controls */}
          <div className={styles.controls}>
            {showMicButton && (
              <button
                className={`${styles.iconBtn} ${isListening ? styles.micActive : ''}`}
                title={isListening ? strings.voiceStopListening : strings.chatInputVoice}
                type="button"
                disabled={isLoading || !sttSupported}
                onClick={handleMicClick}
                aria-label={isListening ? strings.voiceStopListening : strings.chatInputVoice}
                id="voice-input-btn"
              >
                {isListening ? (
                  <div className={styles.waveformBars}>
                    {barScales.map((scale, i) => (
                      <span
                        key={i}
                        className={styles.waveBar}
                        style={{ '--bar-scale': scale, '--bar-delay': `${i * 0.08}s` }}
                      />
                    ))}
                  </div>
                ) : (
                  <i className="fas fa-microphone" aria-hidden="true" />
                )}
              </button>
            )}
            {isLoading && onStop ? (
              <button
                className={styles.stopBtn}
                title={strings.stopGenerating}
                type="button"
                onClick={onStop}
                aria-label={strings.stopGenerating}
              >
                <i className="fas fa-stop" aria-hidden="true" />
              </button>
            ) : hasText ? (
              <button
                className={styles.sendBtn}
                title={strings.chatInputSend}
                type="button"
                onClick={handleSend}
                disabled={isLoading}
                aria-label={strings.chatInputSend}
              >
                <i className="fas fa-arrow-up" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>
      </div>

      {!hintSeen && (
        <p className={styles.hint}>
          {strings.chatInputHintSend} · {strings.chatInputHintNewline}
        </p>
      )}
      {inputError && <p className={styles.validationMsg} role="status" aria-live="polite">{inputError}</p>}
    </div>
  )
}
