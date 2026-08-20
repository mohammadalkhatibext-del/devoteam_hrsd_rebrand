'use client'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { uploadRagDocument, listMyDocuments, deleteRagDocument } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'
import { useAuth } from '@/context/AuthContext'
import { splitSupportedDocumentFiles } from '@/utils/documentFiles'
import ErrorToast from '@/components/common/ErrorToast'
import { useErrorToast } from '@/hooks/useErrorToast'
import styles from '@/app/consultation-agent/page.module.css'
import { isCeoRole } from '@/utils/scopes'

const SCOPE_OPTIONS = [
  { key: 'public',   icon: 'fa-globe',            labelKey: 'scopePublic',   descKey: 'scopePublicDesc'   },
  { key: 'private',  icon: 'fa-lock',             labelKey: 'scopePrivate',  descKey: 'scopePrivateDesc'  },
  { key: 'minister', icon: 'fa-building-columns', labelKey: 'scopeCeo', descKey: 'scopeCeoDesc' },
]

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

// Map a raw upload error from the backend into a short, user-friendly,
// localised message. The backend forwards low-level library exceptions
// verbatim (e.g. python-docx's "File is not a zip file"), so we have to
// classify by HTTP status + message content + file extension here.
function friendlyUploadError(error, filename, isArabic) {
  const status = error?.status ?? 0
  const raw = String(error?.message || error?.userMessage || '').toLowerCase()
  const ext = (filename || '').toLowerCase().split('.').pop()

  // Backend 5xx, network failure, or any signal that the upload pipeline
  // (Oracle vector store, OCI storage, Cohere embed) is unreachable.
  const serviceDown =
    status >= 500 ||
    /failed to fetch|networkerror|service.*(unavailable|down)|database insert failed|oracle|cohere|object storage|connection/i.test(raw)
  if (serviceDown) {
    return isArabic
      ? 'خدمة الرفع غير متاحة. حاول لاحقاً.'
      : 'Upload Service unavailable. Try again later.'
  }

  // Explicit "we parsed the file but it contained no text" — the cleanest
  // signal from the backend.
  if (/no extractable text|zero chunks/i.test(raw)) {
    return isArabic
      ? 'المستند لا يحتوي على نص. ارفع ملفاً يحتوي على محتوى.'
      : 'Document contains no text. Upload a file with content.'
  }

  // DOCX-specific parse failure. A user-perceived "empty docx" usually lands
  // here because python-docx refuses to open a zero-byte or corrupt zip
  // ("File is not a zip file"). Treat both as a content problem so the user
  // hears a single coherent message rather than a library exception.
  if (/docx|zip file|package(?:not)?found/i.test(raw) || ext === 'docx') {
    return isArabic
      ? 'المستند لا يحتوي على نص. ارفع ملفاً يحتوي على محتوى.'
      : 'Document contains no text. Upload a file with content.'
  }

  // PDF-specific parse failure (malformed header, password-protected, …).
  if (/pdf/i.test(raw) || ext === 'pdf') {
    return isArabic
      ? 'تعذّر معالجة ملف PDF. جرّب ملفاً آخر.'
      : 'Could not process PDF. Try another file.'
  }

  return isArabic
    ? 'تعذّر علينا رفع المستند. يرجى المحاولة مرة أخرى.'
    : 'We couldn’t upload your document. Please try again.'
}

// Resolve the display label from SCOPE_OPTIONS rather than deriving the i18n
// key from the scope value: the stored value is still 'minister' but its key
// was renamed to 'scopeCeo' in the rebrand, so a derived key misses.
function getScopeLabel(strings, scopeKey) {
  const option = SCOPE_OPTIONS.find((opt) => opt.key === scopeKey)
  return (option && strings[option.labelKey]) || scopeKey
}

export default function ConsultationUploadModal({
  onClose,
  onDocUploaded,
  initialScope = 'public',
  initialFiles = [],
  onScopeChange,
}) {
  const { strings, isArabic } = useLanguage()
  const { user } = useAuth()
  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()

  // CEO-role users can only upload to Private or Public — the CEO-scoped
  // option is hidden from their picker. ('minister' is the stored role and
  // scope value; only the label changed — see the rebrand plan.)
  const isCeo = isCeoRole(user?.role)
  const visibleScopeOptions = useMemo(
    () => SCOPE_OPTIONS.filter((opt) => !(isCeo && opt.key === 'minister')),
    [isCeo],
  )

  // Step: 'pick' → 'confirm' → 'uploading' → 'done'
  const [step, setStep]               = useState('pick')
  const [selectedFiles, setSelectedFiles] = useState([])
  const [selectedScope, setSelectedScope] = useState(() => (
    isCeo && initialScope === 'minister' ? 'public' : initialScope
  ))
  const [docs, setDocs]                = useState([])
  const [uploading, setUploading]      = useState(false)
  const [uploadError, setUploadError]  = useState(null)
  // Holds the File objects from the most recent upload that failed, so the
  // Retry button can re-run the upload pipeline against exactly those files
  // without making the user re-pick them.
  const [failedFiles, setFailedFiles] = useState([])
  const [successCount, setSuccessCount] = useState(0)
  const [showUploadConfirm, setShowUploadConfirm] = useState(false)
  const [isDraggingFiles, setIsDraggingFiles] = useState(false)
  const fileRef = useRef(null)
  const dragDepthRef = useRef(0)
  // Holds the AbortController for the currently-running upload pipeline.
  // The X button aborts via this so the in-flight fetch is cancelled.
  const uploadAbortRef = useRef(null)
  // Set true the moment the user clicks the X mid-upload. The pipeline checks
  // this flag between files and bails out instead of trying the next one.
  const cancelRequestedRef = useRef(false)

  useEffect(() => {
    setSelectedScope(isCeo && initialScope === 'minister' ? 'public' : initialScope)
  }, [initialScope, isCeo])

  useEffect(() => {
    if (step === 'pick' || step === 'done') return
    dragDepthRef.current = 0
    setIsDraggingFiles(false)
  }, [step])

  // `uploadError` is a descriptor (object), not a literal string, so the
  // displayed message re-renders when the user toggles the app language
  // mid-flow. Resolved to text via `renderUploadError` below.
  const renderUploadError = useCallback((err) => {
    if (!err) return null
    if (typeof err === 'string') return err
    switch (err.kind) {
      case 'allUnsupported':
        return isArabic
          ? 'يمكن رفع ملفات PDF أو DOCX فقط.'
          : 'Only PDF or DOCX files are supported.'
      case 'someUnsupported':
        return isArabic
          ? 'تم تجاهل بعض الملفات. يُسمح فقط بملفات PDF أو DOCX.'
          : 'Some files were skipped. Only PDF or DOCX files are supported.'
      case 'fileError': {
        const friendly = friendlyUploadError(err.error, err.filename, isArabic)
        return `"${err.filename}": ${friendly}`
      }
      case 'multipleFileErrors':
        return isArabic
          ? `تعذّر رفع ${err.count} ملفات. السبب موضّح بجانب كل ملف أدناه.`
          : `${err.count} files could not be uploaded. The reason for each is shown below.`
      default:
        return null
    }
  }, [isArabic])

  const handleSelectedFiles = useCallback((fileList) => {
    const { accepted, rejected } = splitSupportedDocumentFiles(fileList)
    if (!accepted.length) {
      if (rejected.length > 0) {
        setUploadError({ kind: 'allUnsupported' })
      }
      return
    }

    setUploadError(rejected.length > 0 ? { kind: 'someUnsupported' } : null)
    setSelectedFiles(accepted)
    setStep('confirm')
  }, [])

  useEffect(() => {
    if (!initialFiles || initialFiles.length === 0) return
    handleSelectedFiles(initialFiles)
  }, [handleSelectedFiles, initialFiles])

  // Step 1: User picks files → go to confirmation
  const handleFilesPicked = (e) => {
    handleSelectedFiles(e.target.files)
    e.target.value = ''
  }

  const openFilePicker = () => {
    if (uploading) return
    fileRef.current?.click()
  }

  const handleUploadZoneKeyDown = (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    openFilePicker()
  }

  const handleDragEnter = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (uploading) return
    if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return
    dragDepthRef.current += 1
    setIsDraggingFiles(true)
  }

  const handleDragOver = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (uploading) return
    event.dataTransfer.dropEffect = 'copy'
    if (!isDraggingFiles) {
      setIsDraggingFiles(true)
    }
  }

  const handleDragLeave = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (uploading) return
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) {
      setIsDraggingFiles(false)
    }
  }

  const handleDrop = (event) => {
    event.preventDefault()
    event.stopPropagation()
    dragDepthRef.current = 0
    setIsDraggingFiles(false)
    if (uploading) return
    handleSelectedFiles(event.dataTransfer?.files)
  }

  // Step 2: User confirms → upload. When `filesOverride` is supplied (Retry),
  // re-run the pipeline against exactly those File objects instead of the
  // currently-selected set.
  const handleConfirmUpload = async (filesOverride) => {
    const isRetry = Array.isArray(filesOverride) && filesOverride.length > 0
    const filesToUpload = isRetry ? filesOverride : selectedFiles
    if (filesToUpload.length === 0) return

    setShowUploadConfirm(false)
    onScopeChange?.(selectedScope)
    setStep('uploading')
    setUploading(true)
    setUploadError(null)

    // Fresh AbortController for this pipeline run. handleCancelUpload aborts
    // it when the user clicks the X mid-upload.
    cancelRequestedRef.current = false
    const controller = new AbortController()
    uploadAbortRef.current = controller

    // Snapshot the user's existing document_ids BEFORE we start uploading so
    // we can diff against the post-cancel state and delete anything the
    // backend committed despite the client-side abort. Without this, a
    // cancelled upload still lands in My Documents and is queryable by the
    // RAG agent.
    let preUploadIds = new Set()
    try {
      const before = await listMyDocuments()
      for (const bucket of ['private', 'minister', 'public']) {
        for (const d of (before?.[bucket] || [])) {
          if (d?.document_id) preUploadIds.add(d.document_id)
        }
      }
    } catch { /* best-effort — if the snapshot fails we still try the upload */ }

    const results = []
    const nextFailedFiles = []
    const cancelledFilenames = []
    let wasCancelled = false
    for (const file of filesToUpload) {
      if (cancelRequestedRef.current || controller.signal.aborted) {
        wasCancelled = true
        cancelledFilenames.push(file.name)
        break
      }
      try {
        const res = await uploadRagDocument(file, selectedScope, { signal: controller.signal })
        const result = { name: file.name, chunks: res.chunks_created, ok: true, scope: selectedScope, documentId: res.document_id ?? null }
        results.push(result)
      } catch (err) {
        // AbortError surfaces when the user clicks X. Treat as a clean cancel
        // — don't log the failure or push it into `failedFiles` (so Retry
        // doesn't reappear) — just stop the loop.
        if (err?.name === 'AbortError' || cancelRequestedRef.current) {
          wasCancelled = true
          cancelledFilenames.push(file.name)
          break
        }
        const friendly = friendlyUploadError(err, file.name, isArabic)
        const message = `"${file.name}": ${friendly}`
        // Store as a descriptor so the inline error re-renders in the active
        // language when the user toggles AR/EN. The toast is fire-and-forget,
        // so a literal string is fine there.
        setUploadError({ kind: 'fileError', filename: file.name, error: err })
        showToast(message)
        results.push({ name: file.name, ok: false, scope: selectedScope, errorMessage: friendly })
        nextFailedFiles.push(file)
      }
    }

    uploadAbortRef.current = null

    if (wasCancelled) {
      // Cleanup pass: the abort only kills the client-side fetch. The backend
      // may have finished writing the document, indexing chunks, and uploading
      // the OCI object before our AbortError fired. Find the leftover row by
      // diffing the documents list against our pre-upload snapshot, then
      // DELETE it so the cancelled file doesn't haunt My Documents or get
      // surfaced by the RAG retriever.
      ;(async () => {
        // Tiny delay so the backend has time to commit the row we're about
        // to delete — otherwise listMyDocuments may not see it yet.
        await new Promise(r => setTimeout(r, 1500))
        try {
          const after = await listMyDocuments()
          const cancelledNames = new Set(cancelledFilenames.map(n => n.toLowerCase()))
          const toDelete = []
          for (const bucket of ['private', 'minister', 'public']) {
            for (const d of (after?.[bucket] || [])) {
              if (!d?.document_id || preUploadIds.has(d.document_id)) continue
              const name = String(d.filename || '').toLowerCase()
              if (cancelledNames.has(name)) {
                toDelete.push(d.document_id)
              }
            }
          }
          // Retry one more time after another second for stragglers — the
          // backend's commit + OCI upload is sometimes slower than 1.5s.
          if (toDelete.length === 0) {
            await new Promise(r => setTimeout(r, 1500))
            const retryList = await listMyDocuments()
            for (const bucket of ['private', 'minister', 'public']) {
              for (const d of (retryList?.[bucket] || [])) {
                if (!d?.document_id || preUploadIds.has(d.document_id)) continue
                const name = String(d.filename || '').toLowerCase()
                if (cancelledNames.has(name)) toDelete.push(d.document_id)
              }
            }
          }
          await Promise.all(toDelete.map((id) => deleteRagDocument(id).catch(() => {})))
        } catch {
          // Best-effort cleanup — log nothing user-facing. If the delete
          // misses, the user can still remove the doc via My Documents.
        }
      })()

      // Cancel path: discard partial state, restore the picker, and close
      // the modal so the user is back where they started. Successfully-
      // uploaded files (if any) before the cancel still notify the parent
      // so the tracking bar reflects them.
      if (onDocUploaded) {
        results.filter(r => r.ok).forEach(r => onDocUploaded(r))
      }
      setUploading(false)
      setStep('pick')
      setSelectedFiles([])
      setFailedFiles([])
      setUploadError(null)
      onClose?.()
      return
    }

    // On retry, replace previous failed rows in the docs list with the new
    // results so the user sees the current state — not stale failures.
    setDocs(prev => {
      const retriedNames = new Set(filesToUpload.map(f => f.name))
      const kept = prev.filter(d => !(retriedNames.has(d.name) && d.ok === false))
      return [...kept, ...results]
    })
    // Summarise after the loop: setUploadError inside it kept only whichever
    // file happened to fail last (BUG-C09).
    const failures = results.filter(r => !r.ok)
    if (failures.length > 1) {
      setUploadError({ kind: 'multipleFileErrors', count: failures.length })
    }
    setSuccessCount(prev => prev + results.filter(r => r.ok).length)
    setFailedFiles(nextFailedFiles)
    setUploading(false)
    setStep('done')
    if (nextFailedFiles.length === 0) {
      // Only clear the staged selection once every file landed successfully.
      // Keeping it on partial-failure lets the user retry without re-picking.
      setSelectedFiles([])
      setUploadError(null)
    }

    // Notify parent about successfully uploaded docs for the tracking bar
    if (onDocUploaded) {
      results.filter(r => r.ok).forEach(r => onDocUploaded(r))
    }
  }

  // Aborts the in-flight upload (if any) and closes the modal. The pipeline
  // detects the AbortError in its catch block and short-circuits cleanly.
  const handleCancelUpload = useCallback(() => {
    cancelRequestedRef.current = true
    const controller = uploadAbortRef.current
    if (controller) {
      try { controller.abort() } catch { /* noop */ }
    }
    // If somehow uploading state is stale, force-close anyway so the user
    // isn't trapped.
    if (!uploadAbortRef.current) {
      onClose?.()
    }
  }, [onClose])

  // Abort any in-flight upload on unmount so a parent-driven close doesn't
  // leak a request that has no UI to render its result.
  useEffect(() => {
    return () => {
      cancelRequestedRef.current = true
      const controller = uploadAbortRef.current
      if (controller) {
        try { controller.abort() } catch { /* noop */ }
      }
    }
  }, [])

  const handleRetry = () => {
    if (failedFiles.length === 0 || uploading) return
    handleConfirmUpload(failedFiles)
  }

  // Go back to pick step
  const handleBackToPick = () => {
    setShowUploadConfirm(false)
    setSelectedFiles([])
    setStep('pick')
  }

  const openUploadConfirm = () => {
    if (!selectedFiles.length || uploading) return
    setShowUploadConfirm(true)
  }

  const closeUploadConfirm = () => {
    setShowUploadConfirm(false)
  }

  const selectedScopeLabel = getScopeLabel(strings, selectedScope)
  const fileCount = selectedFiles.length
  const fileCountLabel = isArabic
    ? `${fileCount} ${fileCount === 1 ? 'ملف' : 'ملفات'}`
    : `${fileCount} file${fileCount > 1 ? 's' : ''}`
  const confirmTitle = isArabic ? 'تأكيد رفع المستندات' : 'Confirm Document Upload'
  const confirmText = isArabic
    ? `هل أنت متأكد أنك تريد رفع ${fileCountLabel} إلى نطاق "${selectedScopeLabel}"؟`
    : `Are you sure you want to upload ${fileCountLabel} to "${selectedScopeLabel}" scope?`

  // Close request: backdrop click and (when not uploading) Esc both flow
  // through here. The backdrop is intentionally NOT a cancel — it's too easy
  // to miss-click. Cancelling an upload requires the explicit X button.
  const safeClose = useCallback(() => {
    if (uploading || step === 'uploading') return
    onClose?.()
  }, [uploading, step, onClose])

  // Esc: when idle → close the modal. When uploading → cancel and close.
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key !== 'Escape') return
      if (uploading || step === 'uploading') {
        e.preventDefault()
        e.stopPropagation()
        handleCancelUpload()
        return
      }
      onClose?.()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [uploading, step, onClose, handleCancelUpload])

  return (
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && safeClose()}>
      <div className={styles.modal} dir={isArabic ? 'rtl' : 'ltr'}>
          <ErrorToast message={toastMessage} onClose={clearToast} title={strings.error ?? 'Error'} />

        <div className={styles.modalHeader}>
          <div>
            <h2 className={styles.modalTitle}>{strings.consultUploadTitle}</h2>
            <p className={styles.modalSub}>{strings.consultUploadSub}</p>
          </div>
          <button
            className={styles.closeBtn}
            onClick={() => {
              if (uploading || step === 'uploading') {
                handleCancelUpload()
              } else {
                safeClose()
              }
            }}
            title={uploading || step === 'uploading'
              ? (isArabic ? 'إلغاء الرفع' : 'Cancel upload')
              : (isArabic ? 'إغلاق' : 'Close')}
            aria-label={uploading || step === 'uploading'
              ? (isArabic ? 'إلغاء الرفع' : 'Cancel upload')
              : (isArabic ? 'إغلاق' : 'Close')}
          >
            <i className="fas fa-xmark" aria-hidden="true" />
          </button>
        </div>

        {/* ── Success banner ── */}
        {successCount > 0 && step === 'done' && (
          <div className={styles.uploadSuccess}>
            <i className="fas fa-circle-check" aria-hidden="true" />
            <span>
              {successCount === 1
                ? `Document added to knowledge base (${selectedScopeLabel}).`
                : `${successCount} documents added to knowledge base (${selectedScopeLabel}).`}
            </span>
          </div>
        )}

        {/* ── Step: Pick files ── */}
        {(step === 'pick' || step === 'done') && (
          <>
            <div
              className={`${styles.uploadZone} ${isDraggingFiles ? styles.uploadZoneActive : ''}`}
              onClick={openFilePicker}
              onKeyDown={handleUploadZoneKeyDown}
              onDragEnter={handleDragEnter}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              role="button"
              tabIndex={0}
              aria-label={isArabic ? 'اسحب ملفات PDF أو DOCX هنا أو انقر للرفع' : 'Drop PDF or DOCX files here or click to upload'}
            >
              <i className="fas fa-cloud-arrow-up" aria-hidden="true" />
              <div>{isDraggingFiles ? (isArabic ? 'أفلت الملفات للرفع' : 'Drop files to upload') : strings.uploadClick}</div>
              <div className={styles.uploadHint}>PDF or DOCX only</div>
            </div>

            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.docx"
              multiple
              style={{ display: 'none' }}
              onChange={handleFilesPicked}
            />
          </>
        )}

        {/* ── Step: Confirm files + select scope ── */}
        {step === 'confirm' && (
          <div className={styles.confirmSection}>
            {/* File list */}
            <div className={styles.confirmFileList}>
              {selectedFiles.map((file, i) => (
                <div key={i} className={styles.confirmFileItem}>
                  <i className="fas fa-file-pdf" aria-hidden="true" />
                  <span className={styles.confirmFileName}>{file.name}</span>
                  <span className={styles.confirmFileSize}>{formatSize(file.size)}</span>
                </div>
              ))}
            </div>

            {/* Scope selector */}
            <div>
              <p style={{ fontSize: '0.85rem', fontWeight: 500, color: 'var(--color-ink)', marginBottom: 8 }}>
                {isArabic ? 'مستوى الوصول للمستندات' : 'Document Access Level'}
              </p>
              <div className={styles.scopeSelector}>
                {visibleScopeOptions.map(opt => (
                  <button
                    key={opt.key}
                    className={`${styles.scopeChoice} ${selectedScope === opt.key ? styles.scopeChosen : ''}`}
                    onClick={() => {
                      setSelectedScope(opt.key)
                      onScopeChange?.(opt.key)
                    }}
                    type="button"
                  >
                    <span className={styles.scopeChoiceIcon}>
                      <i className={`fas ${opt.icon}`} />
                    </span>
                    <span className={styles.scopeChoiceLabel}>{strings[opt.labelKey]}</span>
                    <span className={styles.scopeChoiceDesc}>{strings[opt.descKey]}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Actions */}
            <div className={styles.confirmActions}>
              <button className={styles.cancelBtn} onClick={handleBackToPick} type="button">
                {isArabic ? 'رجوع' : 'Back'}
              </button>
              <button className={styles.doneBtn} onClick={openUploadConfirm} type="button">
                {isArabic ? `رفع ${selectedFiles.length} ملف` : `Upload ${selectedFiles.length} file${selectedFiles.length > 1 ? 's' : ''}`}
              </button>
            </div>
          </div>
        )}

        {step === 'uploading' && (
          <div className={styles.uploadZone} style={{ cursor: 'default' }}>
            <span className={styles.uploadingSpinner} />
            <div>{strings.uploading || 'Uploading...'}</div>
          </div>
        )}

        {uploadError && (
          <div className={styles.uploadError}>
            <i className="fas fa-triangle-exclamation" aria-hidden="true" />
            <span className={styles.uploadErrorText}>{renderUploadError(uploadError)}</span>
            {/* Retry is shown whenever we have something to retry — not only
                in the 'done' step — so a generic server-side failure surfaces
                a Retry button even if the upload pipeline didn't progress to
                completion (TC-07-04). */}
            {failedFiles.length > 0 && !uploading && (
              <button
                type="button"
                className={styles.retryBtn}
                onClick={handleRetry}
                disabled={uploading}
                aria-label={isArabic ? 'إعادة المحاولة' : 'Retry'}
              >
                <i className="fas fa-rotate-right" aria-hidden="true" />
                {isArabic ? 'إعادة المحاولة' : 'Retry'}
              </button>
            )}
          </div>
        )}

        {/* ── Indexed documents list ── */}
        {docs.length > 0 && (
          <div className={styles.docList}>
            {docs.map((doc, i) => (
              <div key={i} className={`${styles.docItem} ${doc.ok ? styles.docItemOk : styles.docItemFail}`}>
                <i className={`fas ${doc.ok ? 'fa-circle-check' : 'fa-circle-xmark'}`} />
                <span className={styles.docName}>{doc.name}</span>
                {doc.ok && (
                  <span className={styles.docChunks}>
                    {doc.chunks} sections indexed
                  </span>
                )}
                {/* Each failure carries its own reason and the two causes need
                    different remedies (re-export the PDF vs add content to the
                    document). Only the last file's message reached the banner,
                    so the rest were unexplained (BUG-C09). */}
                {!doc.ok && doc.errorMessage && (
                  <span className={styles.docError}>{doc.errorMessage}</span>
                )}
              </div>
            ))}
          </div>
        )}

        {/* ── Footer (only for done step) ── */}
        {step === 'done' && (
          <div className={styles.modalFooter}>
            <button className={styles.doneBtn} onClick={onClose}>
              {strings.consultUploadDone}
            </button>
          </div>
        )}

        {showUploadConfirm && (
          <div className={styles.uploadConfirmOverlay} role="dialog" aria-modal="true" aria-label={confirmTitle}>
            <div className={styles.uploadConfirmCard}>
              <div className={styles.uploadConfirmHeader}>
                <i className="fas fa-circle-question" aria-hidden="true" />
                <h3 className={styles.uploadConfirmTitle}>{confirmTitle}</h3>
              </div>

              <p className={styles.uploadConfirmText}>{confirmText}</p>

              <div className={styles.uploadConfirmMeta}>
                <span className={styles.uploadConfirmPill}>
                  <i className="fas fa-files" aria-hidden="true" />
                  {fileCountLabel}
                </span>
                <span className={styles.uploadConfirmPill}>
                  <i className={`fas ${SCOPE_OPTIONS.find((opt) => opt.key === selectedScope)?.icon || 'fa-globe'}`} />
                  {selectedScopeLabel}
                </span>
              </div>

              <div className={styles.uploadConfirmActions}>
                <button className={styles.cancelBtn} type="button" onClick={closeUploadConfirm}>
                  {isArabic ? 'إلغاء' : 'Cancel'}
                </button>
                <button className={styles.doneBtn} type="button" onClick={handleConfirmUpload}>
                  {isArabic ? 'تأكيد الرفع' : 'Confirm Upload'}
                </button>
              </div>
            </div>
          </div>
        )}

      </div>
    </div>
  )
}
