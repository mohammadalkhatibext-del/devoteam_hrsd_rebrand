import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLanguage } from '@/context/LanguageContext'
import { getStoredToken } from '@/context/AuthContext'
import { listMyDocuments, deleteRagDocument, getApiErrorMessage } from '@/services/api'
import styles from './MyDocumentsModal.module.css'

const SECTION_DEFS = [
  {
    key: 'private',
    icon: 'fa-lock',
    titleKey: 'myDocsSectionPrivate',
    emptyKey: 'myDocsEmptyPrivate',
    // Empty state offers the upload route; the public scope is read-only, so it
    // deliberately gets copy only (BUG-U13).
    canUpload: true,
  },
  {
    key: 'minister',
    icon: 'fa-building-columns',
    titleKey: 'myDocsSectionCeo',
    emptyKey: 'myDocsEmptyCeo',
    canUpload: true,
  },
  {
    key: 'public',
    icon: 'fa-globe',
    titleKey: 'myDocsSectionPublic',
    emptyKey: 'myDocsEmptyPublic',
  },
]

function formatUploadedAt(iso, locale = 'en-GB') {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleDateString(locale)
  } catch {
    return ''
  }
}

export default function MyDocumentsModal({ onClose }) {
  const { strings, isArabic } = useLanguage()
  const navigate = useNavigate()
  // CEO-role users still see all three sections in My Documents — including
  // the CEO section — so they can remove documents uploaded to the CEO-only
  // scope. The upload-scope restriction (Private/Public
  // only) is applied separately in ConsultationUploadModal.
  const visibleSections = SECTION_DEFS
  const [buckets, setBuckets] = useState({ private: [], minister: [], public: [] })
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [confirmTarget, setConfirmTarget] = useState(null)
  const [deletingId, setDeletingId] = useState(null)
  const [actionError, setActionError] = useState(null)
  const [actionSuccess, setActionSuccess] = useState(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const data = await listMyDocuments()
      setBuckets({
        private: Array.isArray(data?.private) ? data.private : [],
        minister: Array.isArray(data?.minister) ? data.minister : [],
        public: Array.isArray(data?.public) ? data.public : [],
      })
    } catch (err) {
      setLoadError(getApiErrorMessage(err, strings.myDocsLoadFailed))
    } finally {
      setLoading(false)
    }
  }, [strings.myDocsLoadFailed])

  useEffect(() => {
    refresh()
  }, [refresh])

  // Auto-clear ephemeral toasts so the modal is not stuck advertising old state.
  useEffect(() => {
    if (!actionError && !actionSuccess) return
    const timer = setTimeout(() => {
      setActionError(null)
      setActionSuccess(null)
    }, 3500)
    return () => clearTimeout(timer)
  }, [actionError, actionSuccess])

  const handleViewDocument = useCallback(async (doc) => {
    // Open the tab synchronously inside the click handler so browsers don't
    // treat it as a popup (window.open after await loses the user-gesture context).
    const tab = window.open('', '_blank')
    if (!tab) {
      setActionError(strings.myDocsLoadFailed)
      return
    }
    try {
      const token = getStoredToken()
      const isDocx = doc.filename?.toLowerCase().endsWith('.docx')
      const endpoint = isDocx
        ? `/api/rag-assistant/documents/serve/html?document_id=${encodeURIComponent(doc.document_id)}`
        : `/api/rag-assistant/documents/serve?document_id=${encodeURIComponent(doc.document_id)}`
      const res = await fetch(endpoint, { headers: { Authorization: `Bearer ${token}` } })
      if (!res.ok) {
        tab.close()
        setActionError(strings.myDocsLoadFailed)
        return
      }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      tab.location.href = url
      setTimeout(() => URL.revokeObjectURL(url), 30000)
    } catch {
      tab.close()
      setActionError(strings.myDocsLoadFailed)
    }
  }, [strings.myDocsLoadFailed])

  const handleStartChat = useCallback((doc) => {
    // Hand the consultation page the filename + scope so it can seed a fresh
    // chat thread with this document attached as context. The page consumes
    // and clears the params on mount.
    const params = new URLSearchParams({
      new: String(Date.now()),
      startDoc: doc.filename,
    })
    if (doc.scope) params.set('startDocScope', doc.scope)
    onClose?.()
    navigate(`/consultation-agent?${params.toString()}`)
  }, [navigate, onClose])

  const requestDelete = useCallback((doc) => {
    setActionError(null)
    setActionSuccess(null)
    setConfirmTarget(doc)
  }, [])

  const cancelDelete = useCallback(() => {
    setConfirmTarget(null)
  }, [])

  const confirmDelete = useCallback(async () => {
    const target = confirmTarget
    if (!target) return
    setDeletingId(target.document_id)
    try {
      await deleteRagDocument(target.document_id)
      setBuckets((prev) => {
        const next = { ...prev }
        for (const key of Object.keys(next)) {
          next[key] = next[key].filter((d) => d.document_id !== target.document_id)
        }
        return next
      })
      setActionSuccess(strings.myDocsDeleteSuccess)
    } catch (err) {
      setActionError(getApiErrorMessage(err, strings.myDocsDeleteFailed))
    } finally {
      setDeletingId(null)
      setConfirmTarget(null)
    }
  }, [confirmTarget, strings.myDocsDeleteFailed, strings.myDocsDeleteSuccess])

  const handleOverlayClick = (event) => {
    if (event.target === event.currentTarget) onClose?.()
  }

  return (
    <div
      className={styles.overlay}
      onClick={handleOverlayClick}
      role="dialog"
      aria-modal="true"
      aria-label={strings.myDocsTitle}
    >
      <div className={styles.modal} dir={isArabic ? 'rtl' : 'ltr'} onClick={(e) => e.stopPropagation()}>
        <div className={styles.header}>
          <div className={styles.headerText}>
            <span className={styles.title}>{strings.myDocsTitle}</span>
            <p className={styles.subtitle}>{strings.myDocsSubtitle}</p>
          </div>
          <button
            type="button"
            className={styles.closeBtn}
            onClick={onClose}
            aria-label={strings.close ?? 'Close'}
          >
            <i className="fas fa-xmark" aria-hidden="true" />
          </button>
        </div>

        {actionError && (
          <div className={`${styles.toast} ${styles.toastError}`} role="alert">
            <i className="fas fa-circle-exclamation" aria-hidden="true" />
            <span className={styles.toastText}>{actionError}</span>
            <button
              type="button"
              className={styles.toastDismiss}
              onClick={() => setActionError(null)}
              aria-label={strings.close ?? 'Close'}
              title={strings.close ?? 'Close'}
            >
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>
        )}
        {actionSuccess && (
          <div className={`${styles.toast} ${styles.toastSuccess}`} role="status">
            <i className="fas fa-circle-check" aria-hidden="true" />
            <span className={styles.toastText}>{actionSuccess}</span>
            <button
              type="button"
              className={styles.toastDismiss}
              onClick={() => setActionSuccess(null)}
              aria-label={strings.close ?? 'Close'}
              title={strings.close ?? 'Close'}
            >
              <i className="fas fa-xmark" aria-hidden="true" />
            </button>
          </div>
        )}

        <div className={styles.body}>
          {loading && (
            <div className={styles.loadingState}>
              <span className={styles.spinner} />
              {strings.myDocsLoading}
            </div>
          )}

          {!loading && loadError && (
            <div className={styles.errorState}>
              <i className="fas fa-triangle-exclamation" aria-hidden="true" /> {loadError}
            </div>
          )}

          {!loading && !loadError && visibleSections.map((section) => {
            const items = buckets[section.key] || []
            return (
              <div key={section.key} className={styles.section}>
                <div className={styles.sectionHeader}>
                  <i className={`fas ${section.icon} ${styles.sectionIcon}`} />
                  <span className={styles.sectionTitle}>{strings[section.titleKey]}</span>
                  {items.length > 0 && (
                    <span className={styles.sectionCount}>{items.length}</span>
                  )}
                </div>

                {items.length === 0 ? (
                  <div className={styles.emptyState}>
                    <span>{strings[section.emptyKey]}</span>
                    {section.canUpload && (
                      <button
                        type="button"
                        className={styles.emptyAction}
                        onClick={() => { onClose?.(); navigate('/consultation-agent') }}
                      >
                        <i className="fas fa-arrow-up-from-bracket" aria-hidden="true" />
                        {strings.myDocsEmptyAction ?? 'Upload a document'}
                      </button>
                    )}
                  </div>
                ) : (
                  <div className={styles.list}>
                    {items.map((doc) => {
                      // Backend sets can_delete=true for owners plus for
                      // CEO-role users on CEO-scope docs. Fall back to
                      // is_owner so older backend responses still work.
                      const canDelete = doc.can_delete ?? !!doc.is_owner
                      const uploadedAt = formatUploadedAt(doc.uploaded_at, strings.calLocale)
                      const isDeleting = deletingId === doc.document_id
                      const showUploader = !!doc.uploaded_by_name
                      const subParts = []
                      if (showUploader) {
                        subParts.push(`${strings.myDocsUploadedBy} ${doc.uploaded_by_name}`)
                      }
                      if (uploadedAt) subParts.push(uploadedAt)
                      return (
                        <div key={doc.document_id} className={styles.row}>
                          <i className={`fas fa-file-lines ${styles.fileIcon}`} />
                          <div className={styles.fileMeta}>
                            <span className={styles.fileName} title={doc.filename}>
                              {doc.filename}
                            </span>
                            {subParts.length > 0 && (
                              <span className={styles.fileSub}>{subParts.join(' • ')}</span>
                            )}
                          </div>
                          <div className={styles.actions}>
                            <button
                              type="button"
                              className={`${styles.actionBtn} ${styles.viewBtn}`}
                              onClick={() => handleViewDocument(doc)}
                              disabled={isDeleting}
                              title={strings.myDocsView ?? 'View'}
                            >
                              <i className="fas fa-eye" aria-hidden="true" />
                              <span>{strings.myDocsView ?? 'View'}</span>
                            </button>
                            <button
                              type="button"
                              className={`${styles.actionBtn} ${styles.chatBtn}`}
                              onClick={() => handleStartChat(doc)}
                              disabled={isDeleting}
                              title={strings.myDocsStartChat}
                            >
                              <i className="fas fa-comment-dots" aria-hidden="true" />
                              <span>{strings.myDocsStartChat}</span>
                            </button>
                            {canDelete ? (
                              <button
                                type="button"
                                className={`${styles.actionBtn} ${styles.deleteBtn}`}
                                onClick={() => requestDelete(doc)}
                                disabled={isDeleting}
                                title={strings.sidebarDelete ?? 'Delete'}
                              >
                                <i className={`fas ${isDeleting ? 'fa-spinner fa-spin' : 'fa-trash'}`} />
                                <span>{strings.sidebarDelete ?? 'Delete'}</span>
                              </button>
                            ) : null}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </div>

      {confirmTarget && (
        <div
          className={styles.overlay}
          style={{ background: 'rgba(60, 60, 58, 0.55)', zIndex: 1100 }}
          onClick={(e) => { if (e.target === e.currentTarget) cancelDelete() }}
        >
          <div className={styles.confirmCard} dir={isArabic ? 'rtl' : 'ltr'}>
            <span className={styles.confirmTitle}>{strings.myDocsConfirmDeleteTitle}</span>
            <p className={styles.confirmBody}>{strings.myDocsConfirmDeleteBody}</p>
            <div className={styles.confirmFile}>{confirmTarget.filename}</div>
            <div className={styles.confirmActions}>
              <button type="button" className={styles.cancelBtn} onClick={cancelDelete}>
                {strings.cancel ?? 'Cancel'}
              </button>
              <button
                type="button"
                className={styles.dangerBtn}
                onClick={confirmDelete}
                disabled={deletingId === confirmTarget.document_id}
              >
                <i className="fas fa-trash" aria-hidden="true" />
                {strings.sidebarDelete ?? 'Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
