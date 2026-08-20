/**
 * useSpeech — unified STT + TTS hook using Web Speech API.
 *
 * STT: SpeechRecognition with real-time audio level via AudioContext.
 * TTS: SpeechSynthesis with website-language voice selection.
 */

import { useState, useCallback, useRef, useEffect } from 'react'
import { useLanguage } from '@/context/LanguageContext'

// ── Helpers ───────────────────────────────────────────────────────

const SpeechRecognition =
  typeof window !== 'undefined'
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null

const ARABIC_STT_LANG = 'ar-SA'
const ENGLISH_STT_LANG = 'en-US'

// Silence thresholds that close a dictation session. The initial window is
// longer because it covers "the user hasn't started talking yet"; once speech
// has been heard, a shorter gap reads as "they've finished".
const INITIAL_SILENCE_MS = 5000
const SILENCE_AFTER_SPEECH_MS = 3000

function getUiSpeechLang(isArabic) {
  return isArabic ? ARABIC_STT_LANG : ENGLISH_STT_LANG
}

// Chrome on Windows silently drops utterances longer than ~200–300 chars: the
// synthesizer never starts, or starts then stops mid-sentence with no event.
// Splitting on sentence boundaries and queuing each chunk dodges the bug.
function chunkText(text, maxLen = 180) {
  const out = []
  // Split on Arabic + Latin sentence terminators, keeping the delimiter.
  const parts = String(text).split(/([.!?؟。]+\s+|\n+)/)
  let buf = ''
  for (const part of parts) {
    if (!part) continue
    if ((buf + part).length > maxLen && buf) {
      out.push(buf.trim())
      buf = part
    } else {
      buf += part
    }
  }
  if (buf.trim()) out.push(buf.trim())
  // Fallback: if a single segment is still huge (no sentence breaks), hard-wrap.
  const final = []
  for (const seg of out) {
    if (seg.length <= maxLen) { final.push(seg); continue }
    for (let i = 0; i < seg.length; i += maxLen) {
      final.push(seg.slice(i, i + maxLen))
    }
  }
  return final.filter(Boolean)
}

// Detect whether the text itself is predominantly Arabic. The UI language flag
// is unreliable (user may be in Arabic UI but reading an English message and
// vice versa); the actual character distribution is what determines which TTS
// voice will produce intelligible output.
function detectIsArabic(text) {
  const value = String(text || '')
  const arabicRe = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]/g
  const arabicCount = (value.match(arabicRe) || []).length
  const latinCount = (value.match(/[A-Za-z]/g) || []).length
  if (arabicCount === 0) return false
  return arabicCount >= latinCount
}

function stripMarkdown(text) {
  return String(text || '')
    .replace(/```[\s\S]*?```/g, '')      // code blocks
    .replace(/`([^`]+)`/g, '$1')         // inline code
    .replace(/\*\*([^*]+)\*\*/g, '$1')   // bold
    .replace(/__([^_]+)__/g, '$1')       // bold alt
    .replace(/\*([^*]+)\*/g, '$1')       // italic
    .replace(/_([^_]+)_/g, '$1')         // italic alt
    .replace(/#{1,6}\s*/g, '')           // headings
    .replace(/!\[.*?\]\(.*?\)/g, '')     // images
    .replace(/\[([^\]]+)\]\(.*?\)/g, '$1') // links
    .replace(/[-*+]\s/g, '')             // unordered list markers
    .replace(/\d+\.\s/g, '')             // ordered list markers
    .replace(/>\s?/g, '')                // blockquotes
    .replace(/---+/g, '')               // horizontal rules
    .replace(/⚠️/g, '')                 // emoji markers
    .replace(/\n{2,}/g, '. ')            // double newlines → pause
    .replace(/\n/g, ' ')                 // single newlines
    .trim()
}

// ── Hook ──────────────────────────────────────────────────────────

export function useSpeech() {
  const { isArabic } = useLanguage()

  // STT state
  const [isListening, setIsListening] = useState(false)
  const [transcript, setTranscript] = useState('')
  const [audioLevel, setAudioLevel] = useState(0)
  const [sttSupported] = useState(() => !!SpeechRecognition)

  // TTS state
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [speakingMessageId, setSpeakingMessageId] = useState(null)
  // Surfaced to the UI so a missing Arabic voice doesn't just silently fail
  // when the user clicks the speaker icon. Cleared the moment the user
  // dismisses or a new speak() succeeds.
  const [ttsError, setTtsError] = useState('')
  // Pre-flight signal so callers can disable the speaker icon ahead of time
  // when the OS has no Arabic voice — better than letting the user click and
  // see nothing happen.
  const [arabicVoiceAvailable, setArabicVoiceAvailable] = useState(true)

  // Refs
  const recognitionRef = useRef(null)
  const audioContextRef = useRef(null)
  const analyserRef = useRef(null)
  const mediaStreamRef = useRef(null)
  const animFrameRef = useRef(null)
  const silenceTimerRef = useRef(null)
  const sessionRef = useRef(null)
  const pendingSpeakTimerRef = useRef(null)

  // ── Audio level monitoring ────────────────────────────────────

  // Bilingual messages for mic-permission / no-mic failures. Surfaced on the
  // shared `ttsError` channel so the existing toast wiring picks them up
  // without each consumer needing to subscribe to a second error stream.
  const micErrorMessage = useCallback((kind) => {
    if (kind === 'no-device') {
      return isArabic
        ? 'لم يتم العثور على ميكروفون. تحقق من توصيل الميكروفون وأعد المحاولة.'
        : 'No microphone was found. Check that a microphone is connected and try again.'
    }
    // Default: permission denied / blocked.
    return isArabic
      ? 'تم رفض الوصول إلى الميكروفون. الرجاء السماح للموقع باستخدام الميكروفون من إعدادات المتصفح ثم إعادة المحاولة.'
      : 'Microphone access was denied. Please allow microphone access for this site in your browser settings and try again.'
  }, [isArabic])

  const startAudioMonitor = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      mediaStreamRef.current = stream

      const audioCtx = new (window.AudioContext || window.webkitAudioContext)()
      audioContextRef.current = audioCtx

      const source = audioCtx.createMediaStreamSource(stream)
      const analyser = audioCtx.createAnalyser()
      analyser.fftSize = 256
      analyser.smoothingTimeConstant = 0.8
      source.connect(analyser)
      analyserRef.current = analyser

      const dataArray = new Uint8Array(analyser.frequencyBinCount)

      const tick = () => {
        analyser.getByteFrequencyData(dataArray)
        // average of first 64 bins → 0..1
        let sum = 0
        for (let i = 0; i < 64; i++) sum += dataArray[i]
        const avg = sum / 64 / 255
        setAudioLevel(avg)
        animFrameRef.current = requestAnimationFrame(tick)
      }
      tick()
    } catch (err) {
      setAudioLevel(0)
      // NotAllowedError → user (or browser policy) blocked mic access.
      // NotFoundError → no input device. Either way, surface a bilingual
      // toast so the user understands why the mic button "did nothing".
      const name = err && err.name
      if (name === 'NotAllowedError' || name === 'SecurityError') {
        setTtsError(micErrorMessage('denied'))
      } else if (name === 'NotFoundError' || name === 'OverconstrainedError') {
        setTtsError(micErrorMessage('no-device'))
      }
    }
  }, [micErrorMessage])

  const stopAudioMonitor = useCallback(() => {
    if (animFrameRef.current) {
      cancelAnimationFrame(animFrameRef.current)
      animFrameRef.current = null
    }
    if (audioContextRef.current) {
      audioContextRef.current.close().catch(() => {})
      audioContextRef.current = null
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop())
      mediaStreamRef.current = null
    }
    setAudioLevel(0)
  }, [])

  // ── STT ──────────────────────────────────────────────────────

  const startListening = useCallback(() => {
    if (!SpeechRecognition) return
    // Stop any previous session
    if (recognitionRef.current) {
      try { recognitionRef.current.abort() } catch { /* noop */ }
    }

    const recognition = new SpeechRecognition()
    recognition.continuous = true
    recognition.interimResults = true
    recognition.maxAlternatives = 1
    recognition.lang = getUiSpeechLang(isArabic)

    let finalTranscript = ''

    // Auto-stop on silence. The timer used to be armed only inside onresult,
    // so a session that never heard a single word never scheduled a stop — and
    // with continuous=true the browser does not close it either, leaving the
    // microphone live indefinitely. Arm it once up front and re-arm on every
    // result, so both "never spoke" and "stopped speaking" close the session.
    const armSilenceTimer = (delayMs) => {
      if (silenceTimerRef.current) clearTimeout(silenceTimerRef.current)
      silenceTimerRef.current = setTimeout(() => {
        try { recognition.stop() } catch { /* noop */ }
      }, delayMs)
    }

    recognition.onresult = (event) => {
      let interim = ''
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i]
        const spoken = String(result?.[0]?.transcript || '').trim()
        if (!spoken) continue

        if (result.isFinal) {
          finalTranscript += `${spoken} `
        } else {
          interim += `${spoken} `
        }
      }

      setTranscript((finalTranscript + interim).trim())

      armSilenceTimer(SILENCE_AFTER_SPEECH_MS)
    }

    recognition.onerror = (event) => {
      if (event.error !== 'aborted') {
        console.warn('SpeechRecognition error:', event.error)
      }
      // The browser's SpeechRecognition implementation may emit a permission
      // error directly (esp. on Chrome) before getUserMedia resolves. Mirror
      // the same bilingual message so the user is never left with a silent
      // mic button.
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        setTtsError(micErrorMessage('denied'))
      } else if (event.error === 'audio-capture') {
        setTtsError(micErrorMessage('no-device'))
      }
      setIsListening(false)
      stopAudioMonitor()
    }

    recognition.onend = () => {
      setIsListening(false)
      stopAudioMonitor()
      if (silenceTimerRef.current) {
        clearTimeout(silenceTimerRef.current)
        silenceTimerRef.current = null
      }
    }

    recognitionRef.current = recognition
    setTranscript('')
    setIsListening(true)
    startAudioMonitor()
    try {
      recognition.start()
      // Opening window before any speech is heard — longer than the
      // between-phrases window so a user who takes a moment to start talking
      // isn't cut off mid-thought.
      armSilenceTimer(INITIAL_SILENCE_MS)
    } catch {
      setIsListening(false)
      stopAudioMonitor()
    }
  }, [isArabic, startAudioMonitor, stopAudioMonitor, micErrorMessage])

  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      try { recognitionRef.current.stop() } catch { /* noop */ }
    }
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current)
      silenceTimerRef.current = null
    }
    setIsListening(false)
    stopAudioMonitor()
  }, [stopAudioMonitor])

  // ── TTS ──────────────────────────────────────────────────────

  const speak = useCallback((text, messageId) => {
    const synth = window.speechSynthesis
    if (!synth) return

    const clean = stripMarkdown(text)
    if (!clean) return

    // Pick the voice language from the message content first, falling back to
    // the UI language. An Arabic UI reading an English message should still
    // sound English (and vice versa) — otherwise the wrong voice produces
    // garbled output, or silence on systems missing that language pack.
    const textIsArabic = detectIsArabic(clean)
    const useArabic = textIsArabic || (isArabic && !/[A-Za-z]/.test(clean))
    const lang = useArabic ? ARABIC_STT_LANG : ENGLISH_STT_LANG
    const langPrefix = lang.split('-')[0].toLowerCase()

    // Tear down any in-flight session. The session object survives the cancel
    // so its handlers can be neutered before they fire.
    if (sessionRef.current) {
      sessionRef.current.cancelled = true
    }
    if (pendingSpeakTimerRef.current) {
      clearTimeout(pendingSpeakTimerRef.current)
      pendingSpeakTimerRef.current = null
    }
    synth.cancel()

    // Optimistically reflect the new active speaker so a follow-up click on
    // the same icon takes the "stop" branch even before onstart fires, and
    // the previous bubble's icon flips back to "play" immediately.
    setIsSpeaking(true)
    setSpeakingMessageId(messageId)

    const session = { cancelled: false, messageId }
    sessionRef.current = session

    const pickVoice = () => {
      const voices = synth.getVoices() || []
      const lower = (s) => String(s || '').toLowerCase()
      // 1) exact (ar-SA), 2) same family (ar-*, ar), 3) name-based fallback —
      // some Windows SAPI voices report odd lang codes but have "Arabic" in
      // their display name.
      const exact = voices.find((v) => lower(v.lang) === lower(lang))
      const family = voices.find((v) => lower(v.lang).startsWith(langPrefix))
      const byName = useArabic
        ? voices.find((v) => /arab|عرب/i.test(lower(v.name)))
        : voices.find((v) => /english|en[\s-]/i.test(lower(v.name)))
      return exact || family || byName || null
    }

    const startSession = () => {
      pendingSpeakTimerRef.current = null
      if (session.cancelled) return

      const voice = pickVoice()
      if (!voice && useArabic) {
        // No Arabic voice available — surface a user-visible error AND clear
        // the optimistic isSpeaking state so the icon flips back to "play"
        // instead of staying in the "stop" state. Without this the UI looks
        // permanently "speaking" yet produces no audio (TC-05-04).
        setTtsError(
          isArabic
            ? 'لا يتوفر صوت عربي للقراءة على هذا الجهاز. ثبّت حزمة اللغة العربية أو استخدم Chrome مع اتصال بالإنترنت.'
            : 'No Arabic voice available on this device. Install the Arabic language pack or use Chrome online to enable Arabic TTS.'
        )
        if (sessionRef.current === session) {
          sessionRef.current = null
          setIsSpeaking(false)
          setSpeakingMessageId(null)
        }
        // eslint-disable-next-line no-console
        console.warn(
          '[useSpeech] No Arabic TTS voice available. Install an Arabic ' +
          'language pack in Windows Settings → Time & Language → Language ' +
          '→ Add Arabic (include Text-to-speech), or update Chrome to pick ' +
          'up Google\'s online Arabic voice.'
        )
        return
      }
      // Voice was found — clear any stale "missing voice" warning from a
      // previous click so the toast doesn't linger.
      setTtsError('')
      // Long utterances trigger a Chrome/Windows bug where the synthesizer
      // never starts or stops partway with no event. Chunking by sentence
      // works around it.
      const chunks = chunkText(clean)
      if (chunks.length === 0) return
      let idx = 0

      const speakChunk = () => {
        if (session.cancelled) return
        if (idx >= chunks.length) {
          if (sessionRef.current === session) {
            sessionRef.current = null
            setIsSpeaking(false)
            setSpeakingMessageId(null)
          }
          return
        }

        const utterance = new SpeechSynthesisUtterance(chunks[idx])
        utterance.lang = lang
        if (voice) utterance.voice = voice
        utterance.rate = 1.0
        utterance.pitch = 1.0

        utterance.onstart = () => {
          if (session.cancelled) return
          setIsSpeaking(true)
          setSpeakingMessageId(messageId)
        }
        utterance.onend = () => {
          if (session.cancelled) return
          idx += 1
          speakChunk()
        }
        utterance.onerror = (e) => {
          if (session.cancelled) return
          // "interrupted" / "canceled" mean another speak() superseded us —
          // not a real error. Anything else: skip the chunk and continue so
          // one bad sentence doesn't kill the whole reading.
          if (e && (e.error === 'interrupted' || e.error === 'canceled')) return
          idx += 1
          speakChunk()
        }

        session.utterance = utterance
        synth.speak(utterance)
        // Chrome has a long-standing bug where speak() can leave the engine
        // in a paused state after a prior cancel(). resume() is a no-op when
        // not paused, so this is safe and reliably kicks audio off.
        try { synth.resume() } catch { /* noop */ }
      }

      speakChunk()
    }

    // Voices load asynchronously. On the very first invocation getVoices()
    // returns [] until the engine fires 'voiceschanged'. A short delay even
    // when voices are loaded avoids Chrome's same-tick cancel/speak race.
    if ((synth.getVoices() || []).length > 0) {
      pendingSpeakTimerRef.current = setTimeout(startSession, 80)
    } else {
      const onVoices = () => {
        synth.removeEventListener('voiceschanged', onVoices)
        if (pendingSpeakTimerRef.current) clearTimeout(pendingSpeakTimerRef.current)
        pendingSpeakTimerRef.current = setTimeout(startSession, 80)
      }
      synth.addEventListener('voiceschanged', onVoices)
      // Failsafe: if 'voiceschanged' never fires (no voices installed, some
      // Firefox builds) we still try to speak with the default voice.
      pendingSpeakTimerRef.current = setTimeout(() => {
        synth.removeEventListener('voiceschanged', onVoices)
        startSession()
      }, 600)
    }
  }, [isArabic])

  const stopSpeaking = useCallback(() => {
    if (pendingSpeakTimerRef.current) {
      clearTimeout(pendingSpeakTimerRef.current)
      pendingSpeakTimerRef.current = null
    }
    if (sessionRef.current) {
      sessionRef.current.cancelled = true
      sessionRef.current = null
    }
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel()
    }
    setIsSpeaking(false)
    setSpeakingMessageId(null)
  }, [])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        try { recognitionRef.current.abort() } catch { /* noop */ }
      }
      stopAudioMonitor()
      if (pendingSpeakTimerRef.current) {
        clearTimeout(pendingSpeakTimerRef.current)
        pendingSpeakTimerRef.current = null
      }
      if (sessionRef.current) {
        sessionRef.current.cancelled = true
        sessionRef.current = null
      }
      if (window.speechSynthesis) window.speechSynthesis.cancel()
    }
  }, [stopAudioMonitor])

  const clearTtsError = useCallback(() => setTtsError(''), [])

  // Pre-flight Arabic voice detection: voices load asynchronously, so we both
  // check right away AND re-check on 'voiceschanged' to catch the late arrival.
  useEffect(() => {
    if (typeof window === 'undefined' || !window.speechSynthesis) {
      setArabicVoiceAvailable(false)
      return
    }
    const synth = window.speechSynthesis
    const check = () => {
      const voices = synth.getVoices() || []
      const has = voices.some((v) => {
        const lang = String(v.lang || '').toLowerCase()
        const name = String(v.name || '').toLowerCase()
        return lang.startsWith('ar') || /arab|عرب/i.test(name)
      })
      setArabicVoiceAvailable(has)
    }
    check()
    synth.addEventListener?.('voiceschanged', check)
    return () => synth.removeEventListener?.('voiceschanged', check)
  }, [])

  return {
    // STT
    sttSupported,
    isListening,
    transcript,
    audioLevel,
    startListening,
    stopListening,
    // TTS
    isSpeaking,
    speakingMessageId,
    speak,
    stopSpeaking,
    ttsError,
    clearTtsError,
    arabicVoiceAvailable,
  }
}
