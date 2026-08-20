import { useState, useRef, useEffect } from 'react'
import styles from '@/app/agents/page.module.css'
import { uploadAgentDocument, listAgentDocuments, updateAgent, deleteAgentDocument } from '@/services/api'
import { useLanguage } from '@/context/LanguageContext'
import { splitSupportedDocumentFiles } from '@/utils/documentFiles'
import { parseBackendDate } from '@/utils/backendDates'
import ErrorToast from '@/components/common/ErrorToast'
import { useErrorToast } from '@/hooks/useErrorToast'

export default function EditAgentModal({ agent, onClose, onUpdated }) {
  const { strings, isArabic } = useLanguage()
  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()
  const agentId = String(agent.agent_id)

  // Editable metadata fields
  const [name, setName]               = useState(agent.name ?? '')
  const [description, setDescription] = useState(agent.description ?? '')
  const [systemPrompt, setSystemPrompt] = useState(agent.system_prompt ?? '')
  const [learnedBehavior, setLearnedBehavior] = useState(agent.learned_behavior ?? '')
  const [saving, setSaving]           = useState(false)
  const [saveError, setSaveError]     = useState(null)

  // Documents
  const [docs, setDocs]               = useState([])
  const [docsLoading, setDocsLoading] = useState(true)
  const [deletingDocs, setDeletingDocs] = useState(new Set())
  const [pendingDeleteDoc, setPendingDeleteDoc] = useState(null)
  const [uploading, setUploading]     = useState(false)
  const [uploadError, setUploadError] = useState(null)
  const [isDraggingFiles, setIsDraggingFiles] = useState(false)
  const fileRef = useRef(null)
  const dragDepthRef = useRef(0)

  useEffect(() => {
    listAgentDocuments(agentId)
      .then(setDocs)
      .catch(() => setDocs([]))
      .finally(() => setDocsLoading(false))
  }, [agentId])

  // US-06 asks for the creation date to be visible. The record has carried
  // created_at all along; nothing rendered it, and the list endpoint did not
  // even project it (BUG-A05).
  const createdLabel = (() => {
    if (!agent.created_at) return ''
    // created_at is a naive UTC string; `new Date()` would read it as local and
    // land on the wrong calendar day either side of midnight. parseBackendDate
    // never returns an Invalid Date, so there is no NaN branch to guard.
    const d = parseBackendDate(agent.created_at)
    try {
      return new Intl.DateTimeFormat(strings.calLocale || 'en-GB', {
        year: 'numeric', month: 'long', day: 'numeric',
      }).format(d)
    } catch {
      return d.toISOString().slice(0, 10)
    }
  })()

  const isDirty =
    name !== (agent.name ?? '') ||
    description !== (agent.description ?? '') ||
    systemPrompt !== (agent.system_prompt ?? '') ||
    learnedBehavior !== (agent.learned_behavior ?? '')

  const handleSave = async () => {
    if (!isDirty) return
    setSaving(true)
    setSaveError(null)
    try {
      // Only send fields the user actually changed. Using `value || undefined`
      // would drop intentional clears (empty string), so check against the
      // original instead — same pattern as learnedBehavior below.
      const updated = await updateAgent(agentId, {
        name:            name            !== (agent.name            ?? '') ? name            : undefined,
        description:     description     !== (agent.description     ?? '') ? description     : undefined,
        systemPrompt:    systemPrompt    !== (agent.system_prompt   ?? '') ? systemPrompt    : undefined,
        learnedBehavior: learnedBehavior !== (agent.learned_behavior ?? '') ? learnedBehavior : undefined,
      })
      if (onUpdated) onUpdated(updated)
    } catch (err) {
      const message = err.message || (isArabic ? 'فشل الحفظ' : 'Save failed')
      setSaveError(message)
      showToast(err, message)
      throw err // re-throw so handleDone can bail
    } finally {
      setSaving(false)
    }
  }

  // Done = save if dirty, then close
  const handleDone = async () => {
    if (isDirty) {
      try {
        await handleSave()
      } catch {
        return // save failed — stay open so user can see the error
      }
    }
    onClose()
  }

  const allUnsupportedFilesMessage = isArabic
    ? 'يمكن رفع ملفات PDF أو DOCX فقط.'
    : 'Only PDF or DOCX files are supported.'
  const someUnsupportedFilesMessage = isArabic
    ? 'تم تجاهل بعض الملفات. يُسمح فقط بملفات PDF أو DOCX.'
    : 'Some files were skipped. Only PDF or DOCX files are supported.'
  const failedToUploadLabel = strings.failedToUpload ?? 'Failed to upload'

  // Match the create-agent modal's friendly upload-failure message — points the
  // finger at the document rather than surfacing a raw backend error string.
  // Covers the "empty/corrupted DOCX" case from TC-03-06.
  const buildUploadFailureMessage = (filename) => (isArabic
    ? `تعذّر معالجة "${filename}". قد يكون المستند فارغًا أو تالفًا أو غير قابل للقراءة. يرجى تجربة ملف آخر.`
    : `Document "${filename}" could not be processed. The file may be empty, corrupted, or in an unreadable format. Please try another file.`)

  const uploadFiles = async (fileList) => {
    const { accepted, rejected } = splitSupportedDocumentFiles(fileList)
    if (!accepted.length) {
      if (rejected.length > 0) setUploadError(allUnsupportedFilesMessage)
      return
    }
    setUploading(true)
    setUploadError(rejected.length > 0 ? someUnsupportedFilesMessage : null)
    for (const file of accepted) {
      try {
        await uploadAgentDocument(agentId, file)
      } catch {
        const message = buildUploadFailureMessage(file.name)
        setUploadError(message)
        showToast(message)
      }
    }
    try {
      setDocs(await listAgentDocuments(agentId))
    } catch { /* ignore */ }
    setUploading(false)
  }

  const handleFiles = async (e) => {
    await uploadFiles(e.target.files)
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
    if (!isDraggingFiles) setIsDraggingFiles(true)
  }

  const handleDragLeave = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (uploading) return
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) setIsDraggingFiles(false)
  }

  const handleDrop = async (event) => {
    event.preventDefault()
    event.stopPropagation()
    dragDepthRef.current = 0
    setIsDraggingFiles(false)
    if (uploading) return
    await uploadFiles(event.dataTransfer?.files)
  }

  const handleDeleteDocument = (storagePath, originalFilename) => {
    setPendingDeleteDoc({ storagePath, originalFilename })
  }

  const confirmDeleteDocument = async () => {
    const { storagePath } = pendingDeleteDoc
    setPendingDeleteDoc(null)
    setDeletingDocs(prev => new Set(prev).add(storagePath))
    try {
      await deleteAgentDocument(agentId, storagePath)
      setDocs(await listAgentDocuments(agentId))
    } catch (err) {
      const message = `${isArabic ? 'فشل الحذف' : 'Delete failed'}: ${err.message || (isArabic ? 'تعذر إكمال العملية' : 'Unable to complete the action')}`
      showToast(message)
    } finally {
      setDeletingDocs(prev => {
        const next = new Set(prev)
        next.delete(storagePath)
        return next
      })
    }
  }

  return (
    <>
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && onClose()}>
      <div className={styles.modal} dir={isArabic ? 'rtl' : 'ltr'} style={{ padding: 0, overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
        <ErrorToast message={toastMessage} onClose={clearToast} title={strings.error ?? 'Error'} />

        {/* ── Scrollable body ── */}
        <div style={{ overflowY: 'auto', flex: 1, padding: '32px 32px 20px', display: 'flex', flexDirection: 'column', gap: 20 }}>
          <div className={styles.modalHeader}>
            <div>
              <h2 className={styles.modalTitle}>{strings.editPrefix ?? 'Edit'} — {agent.name}</h2>
              <p className={styles.modalSub}>{strings.editAgentSub ?? 'Update agent details and knowledge documents'}</p>
              {createdLabel && (
                <p className={styles.modalSub} style={{ marginTop: 4 }}>
                  <i className="fas fa-calendar-day" style={{ marginInlineEnd: 6, fontSize: '0.85em' }} aria-hidden="true" />
                  {strings.agentCreatedOn ?? 'Created'} <time dateTime={String(agent.created_at)}>{createdLabel}</time>
                </p>
              )}
            </div>
            <button className={styles.closeBtn} onClick={onClose} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}>
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>

          {/* Name */}
          <div className={styles.field}>
            <label className={styles.label}>{strings.nameLabel ?? 'Name'}</label>
            <input
              className={styles.input}
              value={name}
              onChange={e => setName(e.target.value)}
              dir="auto"
              autoFocus
            />
          </div>

          {/* Role / description */}
          <div className={styles.field}>
            <label className={styles.label}>{strings.roleLabel ?? 'Role'}</label>
            <input
              className={styles.input}
              value={description}
              onChange={e => setDescription(e.target.value)}
              dir="auto"
            />
          </div>

          {/* System prompt */}
          <div className={styles.field}>
            <label className={styles.label}>{strings.systemInstructions ?? 'System Instructions'}</label>
            <textarea
              className={styles.textarea}
              rows={5}
              value={systemPrompt}
              onChange={e => setSystemPrompt(e.target.value)}
              dir="auto"
              style={{ resize: 'vertical' }}
            />
          </div>

          {saveError && (
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-error)', margin: '0 0 8px' }}>
              {saveError}
            </p>
          )}

          {/* Learned behavior — editable (always visible) */}
          <div className={styles.field}>
            <label className={styles.label} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <i className="fas fa-brain" style={{ color: 'var(--color-teal)', fontSize: '0.85em' }} />
              {strings.learnedBehavior ?? 'Learned Behavior'}
            </label>
            <textarea
              className={styles.textarea}
              rows={4}
              value={learnedBehavior}
              onChange={e => setLearnedBehavior(e.target.value)}
              placeholder={strings.learnedBehaviorEmpty ?? 'No learned behavior yet — rate a conversation to let the Trainer propose one, or type your own.'}
              dir="auto"
              style={{ resize: 'vertical' }}
            />
            <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-ink-faint)', marginTop: 4 }}>
              {strings.learnedBehaviorHint ?? 'Generated by chat_observer from past rated conversations. Edit freely.'}
            </p>
          </div>

          {/* Document upload */}
          <div className={styles.field}>
            <label className={styles.label}>{strings.knowledgeDocuments ?? 'Knowledge Documents'}</label>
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
              <i className={`fas ${uploading ? 'fa-spinner fa-spin' : 'fa-cloud-arrow-up'} ${styles.uploadIcon}`} />
              <span className={styles.uploadText}>
                {uploading
                  ? (strings.uploading ?? 'Uploading…')
                  : isDraggingFiles
                    ? (isArabic ? 'أفلت الملفات هنا' : 'Drop files here')
                    : (strings.uploadClick ?? 'Click to upload')}
              </span>
              <span className={styles.uploadHint}>{strings.uploadHint ?? 'PDF or DOCX'}</span>
            </div>
            <input ref={fileRef} type="file" accept=".pdf,.docx" multiple hidden onChange={handleFiles} />
            {uploadError && <div className={styles.uploadError}>{uploadError}</div>}

            {docsLoading ? (
              <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-ink-faint)', marginTop: 8 }}>
                <i className="fas fa-spinner fa-spin" aria-hidden="true" /> {strings.loadingDocuments}
              </p>
            ) : docs.length > 0 ? (
              <ul className={styles.fileList}>
                {docs.map((doc) => {
                  const isDeleting = deletingDocs.has(doc.storage_path)
                  return (
                    <li key={doc.storage_path} className={styles.fileItem} style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <i className={`fas ${doc.status === 'ready' ? 'fa-file-lines' : 'fa-spinner fa-spin'}`} />
                      <span className={styles.fileName} style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{doc.original_filename}</span>
                      <span className={styles.fileChunks}>
                        {doc.chunk_count} {strings.chunks ?? 'chunks'} · {doc.status}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleDeleteDocument(doc.storage_path, doc.original_filename)}
                        disabled={isDeleting}
                        title={isArabic ? 'حذف المستند' : 'Delete document'}
                        style={{
                          background: 'none',
                          border: 'none',
                          color: 'var(--color-error)',
                          cursor: isDeleting ? 'not-allowed' : 'pointer',
                          padding: '4px 8px',
                          opacity: isDeleting ? 0.5 : 0.8,
                          transition: 'opacity 0.2s',
                          fontSize: '0.9em'
                        }}
                        onMouseEnter={e => { if (!isDeleting) e.currentTarget.style.opacity = '1' }}
                        onMouseLeave={e => { if (!isDeleting) e.currentTarget.style.opacity = '0.8' }}
                      >
                        <i className={`fas ${isDeleting ? 'fa-spinner fa-spin' : 'fa-trash-can'}`} />
                      </button>
                    </li>
                  )
                })}
              </ul>
            ) : (
              <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-ink-faint)', marginTop: 8 }}>
                {strings.noDocsUploaded}
              </p>
            )}
          </div>
        </div>

        {/* ── Fixed footer — never scrolls ── */}
        <div className={styles.actions} style={{ flexShrink: 0, padding: '12px 32px 20px', borderTop: '1px solid var(--color-sand-border)', background: '#fff' }}>
          <button
            className={styles.saveBtn}
            onClick={handleDone}
            disabled={saving}
            type="button"
          >
            {saving
              ? <><i className="fas fa-spinner fa-spin" aria-hidden="true" /> {strings.saving ?? 'Saving…'}</>
              : (strings.done ?? 'Done')}
          </button>
        </div>

      </div>
    </div>

      {pendingDeleteDoc && (
        <div className={styles.overlay} style={{ zIndex: 1100 }} onClick={e => e.target === e.currentTarget && setPendingDeleteDoc(null)}>
          <div className={styles.modal} dir={isArabic ? 'rtl' : 'ltr'} style={{ maxWidth: 400, gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div style={{
                width: 40, height: 40, borderRadius: '50%',
                background: 'rgba(192, 38, 56, 0.12)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                flexShrink: 0,
              }}>
                <i className="fas fa-trash-can" style={{ color: 'var(--color-error)', fontSize: '1rem' }} />
              </div>
              <div>
                <div style={{ fontWeight: 500, color: 'var(--color-ink)', fontSize: 'var(--text-base)' }}>
                  {isArabic ? 'حذف المستند؟' : 'Remove document?'}
                </div>
                <div style={{ fontSize: 'var(--text-sm)', color: 'var(--color-ink-faint)', marginTop: 2 }}>
                  {isArabic
                    ? 'سيتم حذف الملف ومحتواه من قاعدة المعرفة بشكل نهائي.'
                    : 'This will permanently remove the file and its content from the knowledge base.'}
                </div>
              </div>
            </div>

            <div style={{
              background: 'var(--color-sand)',
              borderRadius: 'var(--radius-md)',
              padding: '10px 14px',
              fontSize: 'var(--text-sm)',
              color: 'var(--color-ink)',
              wordBreak: 'break-all',
              display: 'flex', alignItems: 'center', gap: 8,
            }}>
              <i className="fas fa-file-lines" style={{ color: 'var(--color-ink-faint)', flexShrink: 0 }} />
              {pendingDeleteDoc.originalFilename}
            </div>

            <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 4 }}>
              <button
                type="button"
                onClick={() => setPendingDeleteDoc(null)}
                style={{
                  padding: '8px 18px', borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--color-sand-border)',
                  background: '#fff', color: 'var(--color-ink)',
                  fontSize: 'var(--text-sm)', cursor: 'pointer',
                }}
              >
                {isArabic ? 'إلغاء' : 'Cancel'}
              </button>
              <button
                type="button"
                onClick={confirmDeleteDocument}
                style={{
                  padding: '8px 18px', borderRadius: 'var(--radius-md)',
                  background: 'var(--color-error)', color: '#fff', border: 'none',
                  fontSize: 'var(--text-sm)', cursor: 'pointer',
                }}
              >
                {isArabic ? 'حذف' : 'Remove'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
