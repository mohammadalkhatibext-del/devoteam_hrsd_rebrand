import { useRef, useState } from 'react'
import styles from '@/app/agents/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import { splitSupportedDocumentFiles } from '@/utils/documentFiles'
import ErrorToast from '@/components/common/ErrorToast'
import { useErrorToast } from '@/hooks/useErrorToast'
import {
  createAgent as apiCreateAgent,
  updateAgent as apiUpdateAgent,
  deleteAgent as apiDeleteAgent,
  uploadAgentDocument,
  listAgentDocuments,
  deleteAgentDocument,
} from '@/services/api'

/**
 * Create-agent modal.
 *
 * Field mapping to backend:
 *   name  (required)        → name
 *   role  (optional, short) → description   (short descriptor shown on the card)
 *   description textarea    → system_prompt (the agent's core instructions)
 *
 * Uploads are eager: the first time the user adds a document the modal lazily
 * creates the agent in the backend (requires name + system instructions) and
 * uploads against the real agent_id, so backend errors (empty document, bad
 * file, etc.) surface immediately via ErrorToast — matching EditAgentModal.
 *
 * Cancelling rolls the agent back via DELETE, so the create flow stays atomic
 * from the user's point of view.
 */
// Keep in sync with MIN_SYSTEM_PROMPT_CHARS in backend/my_agents/schemas.py.
const MIN_INSTRUCTIONS_CHARS = 10

export default function CreateAgentModal({ onSave, onClose }) {
  const { strings, isArabic } = useLanguage()
  const { message: toastMessage, showError: showToast, clearError: clearToast } = useErrorToast()

  const [name, setName]               = useState('')
  const [role, setRole]               = useState('')
  const [description, setDescription] = useState('')

  // Lazy-created agent state. Set on first successful upload; we PATCH metadata
  // on save if the user edited name/role/instructions after the agent existed.
  const [agentId, setAgentId] = useState(null)
  const createdMetaRef = useRef(null) // { name, description, system_prompt } as sent

  // Uploaded-documents list, refreshed via listAgentDocuments after each batch.
  const [docs, setDocs] = useState([])
  const [deletingDocs, setDeletingDocs] = useState(new Set())
  const [pendingDeleteDoc, setPendingDeleteDoc] = useState(null)

  const [uploading, setUploading]     = useState(false)
  const [uploadError, setUploadError] = useState(null)
  const [isDraggingFiles, setIsDraggingFiles] = useState(false)
  const [isSaving, setIsSaving]       = useState(false)
  const [saveError, setSaveError]     = useState(null)
  const [showCreateConfirm, setShowCreateConfirm] = useState(false)
  const fileRef = useRef(null)
  const dragDepthRef = useRef(0)

  // US "system Instructions min 10 chars" was documented but never enforced —
  // a one-word behaviour spec used to create a perfectly valid agent (BUG-U07).
  // Mirrored server-side in my_agents/schemas.py so the rule holds either way.
  const trimmedInstructions = description.trim()
  const instructionsTooShort =
    trimmedInstructions.length > 0 && trimmedInstructions.length < MIN_INSTRUCTIONS_CHARS
  const instructionsValid = trimmedInstructions.length >= MIN_INSTRUCTIONS_CHARS
  const canSave = Boolean(name.trim()) && instructionsValid
  const busy = uploading || isSaving

  const allUnsupportedFilesMessage = isArabic
    ? 'يمكن رفع ملفات PDF أو DOCX فقط.'
    : 'Only PDF or DOCX files are supported.'
  const someUnsupportedFilesMessage = isArabic
    ? 'تم تجاهل بعض الملفات. يُسمح فقط بملفات PDF أو DOCX.'
    : 'Some files were skipped. Only PDF or DOCX files are supported.'
  const requiredFirstMessage = isArabic
    ? 'يرجى إدخال الاسم وتعليمات النظام قبل رفع المستندات.'
    : 'Please fill the name and system instructions before uploading documents.'

  // Friendly upload-failure message — points the finger at the document rather
  // than surfacing a raw backend error string. Most failures here are caused by
  // an empty/corrupted PDF or one the extractor cannot read.
  const buildUploadFailureMessage = (filename) => (isArabic
    ? `تعذّر رفع "${filename}". قد يكون المستند فارغًا أو تالفًا أو غير قابل للقراءة. يرجى التحقق من الملف والمحاولة مرة أخرى.`
    : `Could not upload "${filename}". The document may be empty, corrupted, or in an unreadable format. Please check the file and try again.`)

  // Lazily create the agent on first upload. Returns the agent_id.
  const ensureAgent = async () => {
    if (agentId) return agentId
    const sentName = name.trim()
    const sentRole = role.trim()
    const sentInstructions = description.trim()
    const created = await apiCreateAgent(sentName, sentRole, sentInstructions)
    const id = String(created.agent_id)
    createdMetaRef.current = { name: sentName, description: sentRole, system_prompt: sentInstructions }
    setAgentId(id)
    return id
  }

  const uploadFiles = async (fileList) => {
    const { accepted, rejected } = splitSupportedDocumentFiles(fileList)
    if (!accepted.length) {
      if (rejected.length > 0) setUploadError(allUnsupportedFilesMessage)
      return
    }
    if (!canSave) {
      setUploadError(requiredFirstMessage)
      showToast(requiredFirstMessage)
      return
    }

    setUploading(true)
    setUploadError(rejected.length > 0 ? someUnsupportedFilesMessage : null)

    let id
    try {
      id = await ensureAgent()
    } catch (err) {
      const message = err.message || (isArabic ? 'تعذر إنشاء الوكيل' : 'Failed to create agent')
      setUploadError(message)
      showToast(err, message)
      setUploading(false)
      return
    }

    for (const file of accepted) {
      try {
        await uploadAgentDocument(id, file)
      } catch {
        const message = buildUploadFailureMessage(file.name)
        setUploadError(message)
        showToast(message)
      }
    }
    try {
      setDocs(await listAgentDocuments(id))
    } catch { /* ignore — list refresh is best-effort */ }
    setUploading(false)
  }

  const handleFiles = async (e) => {
    await uploadFiles(e.target.files)
    e.target.value = ''
  }

  const openFilePicker = () => {
    if (busy) return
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
    if (busy) return
    if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return
    dragDepthRef.current += 1
    setIsDraggingFiles(true)
  }

  const handleDragOver = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (busy) return
    event.dataTransfer.dropEffect = 'copy'
    if (!isDraggingFiles) setIsDraggingFiles(true)
  }

  const handleDragLeave = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (busy) return
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) setIsDraggingFiles(false)
  }

  const handleDrop = async (event) => {
    event.preventDefault()
    event.stopPropagation()
    dragDepthRef.current = 0
    setIsDraggingFiles(false)
    if (busy) return
    await uploadFiles(event.dataTransfer?.files)
  }

  const handleDeleteDocument = (storagePath, originalFilename) => {
    setPendingDeleteDoc({ storagePath, originalFilename })
  }

  const confirmDeleteDocument = async () => {
    if (!agentId) { setPendingDeleteDoc(null); return }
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

  const handleSave = () => {
    if (!canSave || busy) return
    setSaveError(null)
    setShowCreateConfirm(true)
  }

  const commitSave = async () => {
    setShowCreateConfirm(false)
    setSaveError(null)
    setIsSaving(true)
    try {
      let created
      if (agentId) {
        // Agent was lazily created during upload. PATCH if metadata drifted.
        const orig = createdMetaRef.current || {}
        const patch = {}
        if (name.trim() !== (orig.name ?? '')) patch.name = name.trim()
        if (role.trim() !== (orig.description ?? '')) patch.description = role.trim()
        if (description.trim() !== (orig.system_prompt ?? '')) patch.systemPrompt = description.trim()
        if (Object.keys(patch).length > 0) {
          await apiUpdateAgent(agentId, patch)
        }
        created = { agent_id: agentId, name: name.trim() }
      } else {
        created = await apiCreateAgent(name.trim(), role.trim(), description.trim())
      }
      // Notify parent — it will refetch the list and close the modal.
      await onSave?.(created)
    } catch (err) {
      setSaveError(err.message)
      setIsSaving(false)
    }
  }

  // Cancel / X / overlay click — roll back the lazily-created agent so the user
  // is not left with a half-created agent.
  const handleCancel = async () => {
    if (busy) return
    if (agentId) {
      try {
        await apiDeleteAgent(agentId)
      } catch (err) {
        console.warn('Failed to roll back agent on cancel:', err?.message)
      }
    }
    onClose()
  }

  return (
    <>
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && handleCancel()}>
      <div className={styles.modal} dir={isArabic ? 'rtl' : 'ltr'}>
        <ErrorToast message={toastMessage} onClose={clearToast} title={strings.error ?? 'Error'} />

        <div className={styles.modalHeader}>
          <div>
            <h2 className={styles.modalTitle}>{strings.createAgentTitle}</h2>
            <p className={styles.modalSub}>{strings.createAgentSub}</p>
          </div>
          <button
            className={styles.closeBtn}
            onClick={handleCancel}
            disabled={busy}
            aria-label={strings.close ?? strings.cancel ?? 'Close'}
            title={strings.close ?? strings.cancel ?? 'Close'}
          >
            <i className="fas fa-xmark" aria-hidden="true" />
          </button>
        </div>

        {/* Name — required */}
        <div className={styles.field}>
          <label className={styles.label}>
            {strings.agentName} <span style={{ color: 'var(--color-error)' }}>*</span>
          </label>
          <input
            className={`${styles.input} ${!name.trim() ? styles.inputError : ''}`}
            placeholder={strings.agentNamePlaceholder}
            value={name}
            onChange={e => setName(e.target.value)}
            dir={isArabic ? 'rtl' : 'ltr'}
            autoFocus
          />
        </div>

        {/* Role / short description — optional */}
        <div className={styles.field}>
          <label className={styles.label}>{strings.roleTitle}</label>
          <input
            className={styles.input}
            placeholder={strings.rolePlaceholder}
            value={role}
            onChange={e => setRole(e.target.value)}
            dir={isArabic ? 'rtl' : 'ltr'}
          />
        </div>

        {/* System instructions — required */}
        <div className={styles.field}>
          <label className={styles.label}>
            {strings.systemInstructions} <span style={{ color: 'var(--color-error)' }}>*</span>
          </label>
          <textarea
            className={`${styles.textarea} ${
              !trimmedInstructions || instructionsTooShort
                ? styles.inputError
                : instructionsValid ? styles.inputValid : ''
            }`}
            placeholder={strings.instructionsPlaceholder}
            rows={5}
            value={description}
            onChange={e => setDescription(e.target.value)}
            dir={isArabic ? 'rtl' : 'ltr'}
            aria-invalid={instructionsTooShort || undefined}
            aria-describedby="agent-instructions-hint"
          />
          {/* Inline, field-level feedback: what the field expects while it is
              wrong, and a positive confirmation once it is right. */}
          <p
            id="agent-instructions-hint"
            className={`${styles.fieldHint} ${
              instructionsTooShort ? styles.fieldHintError
                : instructionsValid ? styles.fieldHintValid : ''
            }`}
            role={instructionsTooShort ? 'alert' : undefined}
          >
            {instructionsTooShort && (
              <>
                <i className="fas fa-circle-exclamation" aria-hidden="true" />
                {(strings.instructionsTooShort ?? 'System Instructions must be at least {min} characters.')
                  .replace('{min}', MIN_INSTRUCTIONS_CHARS)}
              </>
            )}
            {instructionsValid && (
              <>
                <i className="fas fa-circle-check" aria-hidden="true" />
                {strings.fieldValid ?? 'Looks good'}
              </>
            )}
          </p>
        </div>

        {/* Document upload — eager, mirrors EditAgentModal */}
        <div className={styles.field}>
          <label className={styles.label}>{strings.knowledgeDocuments}</label>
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
                  : strings.uploadClick}
            </span>
            <span className={styles.uploadHint}>{strings.uploadHint}</span>
          </div>
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.docx"
            multiple
            hidden
            onChange={handleFiles}
          />

          {uploadError && <div className={styles.uploadError}>{uploadError}</div>}

          {docs.length > 0 && (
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
                        fontSize: '0.9em',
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
          )}
        </div>

        {/* Only nudge once the user has started filling the form — never on the
            pristine, untouched modal. */}
        {!canSave && (name.trim() || description.trim()) && (
          <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-error)', margin: '-8px 0 0' }}>
            {strings.requiredNameAndInstructions}
          </p>
        )}

        {saveError && (
          <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-error)', margin: '-8px 0 0' }}>
            {saveError}
          </p>
        )}

        <div className={styles.actions}>
          <button className={styles.cancelBtn} onClick={handleCancel} disabled={busy}>
            {strings.cancel}
          </button>
          <button
            className={styles.saveBtn}
            onClick={handleSave}
            disabled={!canSave || busy}
          >
            {isSaving
              ? <><i className="fas fa-spinner fa-spin" aria-hidden="true" /> {strings.saving ?? 'Saving…'}</>
              : strings.createAgent
            }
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

      {showCreateConfirm && (
        <div className={styles.overlay} style={{ zIndex: 1100 }} onClick={e => e.target === e.currentTarget && setShowCreateConfirm(false)}>
          <div className={styles.confirmModal} dir={isArabic ? 'rtl' : 'ltr'} onClick={e => e.stopPropagation()}>
            <div className={styles.modalHeader}>
              <div>
                <div className={styles.modalTitle}>
                  {isArabic
                    ? `إنشاء "${name.trim()}"؟`
                    : `Create "${name.trim()}"?`}
                </div>
              </div>
              <button className={styles.closeBtn} onClick={() => setShowCreateConfirm(false)} aria-label={strings.close ?? 'Close'} title={strings.close ?? 'Close'}>
                <i className="fas fa-xmark" aria-hidden="true" />
              </button>
            </div>

            <div style={{
              display: 'flex', alignItems: 'flex-start', gap: 12,
              padding: '14px 16px',
              background: 'rgba(214, 51, 74, 0.07)',
              border: '1px solid rgba(214, 51, 74, 0.22)',
              borderRadius: 'var(--radius-md)',
              color: 'var(--color-ink)',
            }}>
              <i className="fas fa-circle-info" style={{
                color: 'var(--color-teal, #d6334a)',
                fontSize: '1.1rem', flexShrink: 0, marginTop: 2,
              }} />
              <p style={{ fontSize: 'var(--text-sm)', lineHeight: 1.65, margin: 0 }}>
                {isArabic
                  ? 'هل أنت متأكد من إنشاء هذا الوكيل بالتفاصيل والمستندات المقدّمة؟ يمكنك تعديلها لاحقًا من صفحة تعديل الوكيل.'
                  : 'Are you sure you want to create this agent with the provided details and documents? You can edit them later from the agent’s edit page.'}
              </p>
            </div>

            <div className={styles.actions}>
              <button
                type="button"
                className={styles.cancelBtn}
                onClick={() => setShowCreateConfirm(false)}
              >
                {strings.cancel ?? (isArabic ? 'إلغاء' : 'Cancel')}
              </button>
              <button
                type="button"
                className={styles.saveBtn}
                onClick={commitSave}
              >
                <i className="fas fa-check" aria-hidden="true" />
                {isArabic ? 'نعم، أنشئ' : 'Yes, Create'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
