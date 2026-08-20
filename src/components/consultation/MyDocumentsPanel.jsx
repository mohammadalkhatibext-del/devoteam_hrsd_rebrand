import { useCallback, useEffect, useMemo, useState } from 'react'
import { useLanguage } from '@/context/LanguageContext'
import { useAuth } from '@/context/AuthContext'
import { listMyDocuments, deleteRagDocument, getApiErrorMessage } from '@/services/api'
import styles from './MyDocumentsPanel.module.css'
import { isCeoRole } from '@/utils/scopes'

/* -- Section + scope definitions ------------------------------------ */

const SECTION_DEFS = [
  { key: 'private',  icon: 'fa-lock',             titleKey: 'myDocsSectionPrivate'  },
  { key: 'minister', icon: 'fa-building-columns', titleKey: 'myDocsSectionCeo' },
  { key: 'public',   icon: 'fa-globe',            titleKey: 'myDocsSectionPublic'   },
]

const SCOPE_OPTIONS = [
  { key: 'public',   icon: 'fa-globe',            labelKey: 'scopePublic'   },
  { key: 'private',  icon: 'fa-lock',             labelKey: 'scopePrivate'  },
  { key: 'minister', icon: 'fa-building-columns', labelKey: 'scopeCeo' },
]

/**
 * MyDocumentsPanel — the third "bubble" of the Consultation Agent.
 *
 * A persistent, collapsible sources rail (NotebookLM-style) that lets the user
 * pick an upload scope, add sources, watch them index, and browse / open / use
 * / delete their document library without leaving the conversation.
 *
 * The panel owns its own library list (listMyDocuments) and refreshes whenever
 * `refreshToken` changes (the page bumps it after an upload lands). In-flight
 * uploads live in the parent's `trackedDocs` and surface here as "In this
 * conversation" rows so processing is visible right next to the library.
 */
export default function MyDocumentsPanel({
  collapsed,
  onToggleCollapsed,
  scope,
  onScopeChange,
  trackedDocs = [],
  ragSteps = [],
  onRemoveTrackedDoc,
  onOpenTrackedDoc,
  onUploadClick,
  onOpenDoc,
  onUseDoc,
  onDocDeleted,
  refreshToken = 0,
}) {
  const { strings, isArabic } = useLanguage()
  const { user } = useAuth()
  const isCeo = isCeoRole(user?.role)

  const [buckets, setBuckets] = useState({ private: [], minister: [], public: [] })
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [confirmTarget, setConfirmTarget] = useState(null)
  const [deletingId, setDeletingId] = useState(null)

  const visibleScopeOptions = useMemo(
    () => SCOPE_OPTIONS.filter((opt) => !(isCeo && opt.key === 'minister')),
    [isCeo],
  )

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
  }, [refresh, refreshToken])

  const totalDocs = buckets.private.length + buckets.minister.length + buckets.public.length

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
      onDocDeleted?.(target.document_id)
    } catch {
      /* surfaced via the library staying as-is; a retry refetches */
    } finally {
      setDeletingId(null)
      setConfirmTarget(null)
    }
  }, [confirmTarget, onDocDeleted])

  /* -- Collapsed rail ---------------------------------------------- */
  if (collapsed) {
    return (
      <aside className={`${styles.rail} ${styles.panel}`} aria-label={strings.myDocsTitle}>
        <button
          type="button"
          className={styles.railToggle}
          onClick={onToggleCollapsed}
          title={strings.sourcesExpand}
          aria-label={strings.sourcesExpand}
        >
          <i className={`fas ${isArabic ? 'fa-chevron-right' : 'fa-chevron-left'}`} aria-hidden="true" />
        </button>
        <button
          type="button"
          className={styles.railStack}
          onClick={onToggleCollapsed}
          title={strings.myDocsTitle}
          aria-label={`${strings.myDocsTitle}${totalDocs ? ` (${totalDocs})` : ''}`}
        >
          <i className="fas fa-folder-open" aria-hidden="true" />
          {totalDocs > 0 && <span className={styles.railCount}>{totalDocs}</span>}
        </button>
        <span className={styles.railLabel}>{strings.myDocsTitle}</span>
        <button
          type="button"
          className={styles.railAdd}
          onClick={onUploadClick}
          title={strings.sourcesAdd}
          aria-label={strings.sourcesAdd}
        >
          <i className="fas fa-plus" aria-hidden="true" />
        </button>
      </aside>
    )
  }

  /* -- Expanded panel ---------------------------------------------- */
  return (
    <aside className={`${styles.panel} ${styles.expanded}`} aria-label={strings.myDocsTitle}>
      <header className={styles.header}>
        <div className={styles.headerTitle}>
          <i className="fas fa-folder-open" aria-hidden="true" />
          <span>{strings.myDocsTitle}</span>
          {(buckets[scope]?.length > 0) && <span className={styles.headerCount}>{buckets[scope].length}</span>}
        </div>
        <button
          type="button"
          className={styles.headerCollapse}
          onClick={onToggleCollapsed}
          title={strings.sourcesCollapse}
          aria-label={strings.sourcesCollapse}
        >
          <i className={`fas ${isArabic ? 'fa-chevron-left' : 'fa-chevron-right'}`} aria-hidden="true" />
        </button>
      </header>

      <div className={styles.scroll}>
        {/* Add to library — scope (where uploads land) + add-source, grouped
            under one subhead so the two upload controls read as one task. */}
        <section className={styles.uploadGroup}>
          <span className={styles.subhead}>{strings.sourcesGroupAdd}</span>

          <div className={styles.scopeBlock}>
            <span className={styles.scopeLabel}>{strings.sourcesScopeLabel}</span>
            <div className={styles.scopeSeg} role="radiogroup" aria-label={strings.sourcesScopeLabel}>
              {visibleScopeOptions.map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  role="radio"
                  aria-checked={scope === opt.key}
                  className={`${styles.scopeSegBtn} ${scope === opt.key ? styles.scopeSegActive : ''}`}
                  onClick={() => onScopeChange?.(opt.key)}
                  title={strings[opt.labelKey]}
                >
                  <i className={`fas ${opt.icon}`} aria-hidden="true" />
                  <span>{strings[opt.labelKey]}</span>
                </button>
              ))}
            </div>
            <span className={styles.scopeHint}>{strings.sourcesScopeHint}</span>
          </div>

          {/* Add-source affordance. */}
          <button type="button" className={styles.addSource} onClick={onUploadClick}>
            <span className={styles.addSourceIcon}><i className="fas fa-cloud-arrow-up" aria-hidden="true" /></span>
            <span className={styles.addSourceText}>
              <span className={styles.addSourceTitle}>{strings.sourcesAdd}</span>
              <span className={styles.addSourceHint}>{strings.sourcesAddHint}</span>
            </span>
            <i className={`fas fa-plus ${styles.addSourcePlus}`} aria-hidden="true" />
          </button>
        </section>

        {/* In-conversation sources (pending uploads + attached docs). */}
        {trackedDocs.length > 0 && (
          <section className={`${styles.group} ${styles.groupTracked}`}>
            <div className={styles.groupHeader}>
              <i className="fas fa-comment-dots" aria-hidden="true" />
              <span>{strings.sourcesInChat}</span>
              <span className={styles.groupCount}>{trackedDocs.length}</span>
            </div>
            <div className={styles.list}>
              {trackedDocs.map((doc, index) => {
                const isFail = doc.stepIndex === -1
                const isDone = doc.stepIndex === ragSteps.length - 1
                const step = isFail ? null : ragSteps[doc.stepIndex]
                const canOpen = !!(doc.documentId && isDone)
                return (
                  <div
                    key={doc.id}
                    className={`${styles.trackRow} ${isFail ? styles.trackRowFail : ''}`}
                    style={{ '--entry-index': index }}
                  >
                    <i
                      className={`fas ${isFail ? 'fa-circle-xmark' : isDone ? 'fa-circle-check' : 'fa-spinner fa-spin'} ${styles.trackIcon} ${isDone ? styles.trackIconDone : isFail ? styles.trackIconFail : ''}`}
                      aria-hidden="true"
                    />
                    <div
                      className={`${styles.trackName} ${canOpen ? styles.clickableName : ''}`}
                      title={doc.name}
                      role={canOpen ? 'button' : undefined}
                      tabIndex={canOpen ? 0 : undefined}
                      onClick={canOpen ? () => onOpenTrackedDoc?.(doc) : undefined}
                      onKeyDown={canOpen ? (e) => {
                        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpenTrackedDoc?.(doc) }
                      } : undefined}
                    >
                      <span className={styles.fileName}>{doc.name}</span>
                      {isFail
                        ? <span className={styles.trackStatusFail}>{strings.sourcesFailed}</span>
                        : !isDone && step
                          ? <span className={styles.trackStatus}>{strings[ragSteps[doc.stepIndex].key]}</span>
                          : <span className={styles.trackStatusDone}>{strings.sourcesReady}</span>}
                    </div>
                    <button
                      type="button"
                      className={styles.iconRemove}
                      onClick={() => onRemoveTrackedDoc?.(doc.id)}
                      title={strings.sourcesRemove}
                      aria-label={strings.sourcesRemove}
                    >
                      <i className="fas fa-xmark" aria-hidden="true" />
                    </button>
                    {!isFail && !isDone && step && (
                      <div className={styles.trackTrack}>
                        <div className={styles.trackFill} style={{ width: `${step.pct}%` }} />
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </section>
        )}

        {/* Library. */}
        {loading && (
          <div className={styles.skeletonList} aria-hidden="true">
            {[0, 1, 2].map((i) => <div key={i} className={styles.skeletonRow} style={{ '--entry-index': i }} />)}
          </div>
        )}

        {!loading && loadError && (
          <div className={styles.loadError}>
            <i className="fas fa-triangle-exclamation" aria-hidden="true" />
            <span>{loadError}</span>
            <button type="button" className={styles.retryLink} onClick={refresh}>{strings.sourcesRetry}</button>
          </div>
        )}

        {!loading && !loadError && (() => {
          const activeItems = buckets[scope] || []
          const emptyKey = scope === 'private' ? 'myDocsEmptyPrivate' : scope === 'minister' ? 'myDocsEmptyCeo' : 'myDocsEmptyPublic'
          const sectionDef = SECTION_DEFS.find((s) => s.key === scope)

          if (activeItems.length === 0) {
            return (
              <div className={styles.emptyLibrary}>
                <i className="fas fa-inbox" aria-hidden="true" />
                <p>{strings.sourcesEmptyTitle}</p>
                <span>{strings[emptyKey]}</span>
              </div>
            )
          }

          return (
            <section className={styles.group}>
              <div className={styles.groupHeader}>
                {sectionDef && <i className={`fas ${sectionDef.icon}`} aria-hidden="true" />}
                <span>{sectionDef ? strings[sectionDef.titleKey] : ''}</span>
                <span className={styles.groupCount}>{activeItems.length}</span>
              </div>
              <div className={styles.list}>
                {activeItems.map((doc) => {
                  const canDelete = doc.can_delete ?? !!doc.is_owner
                  const isDeleting = deletingId === doc.document_id
                  const uploadedBy = doc.uploaded_by_name
                    ? `${strings.myDocsUploadedBy} ${doc.uploaded_by_name}`
                    : ''
                  return (
                    <div key={doc.document_id} className={styles.docRow}>
                      <button
                        type="button"
                        className={styles.docMain}
                        onClick={() => onOpenDoc?.(doc)}
                        title={`${strings.myDocsView} · ${doc.filename}`}
                      >
                        <i className="fas fa-file-lines" aria-hidden="true" />
                        <span className={styles.docText}>
                          <span className={styles.fileName}>{doc.filename}</span>
                          {uploadedBy && <span className={styles.docSub}>{uploadedBy}</span>}
                        </span>
                      </button>
                      <div className={styles.docActions}>
                        <button
                          type="button"
                          className={styles.docAction}
                          onClick={() => onUseDoc?.(doc)}
                          title={strings.sourcesUse}
                          aria-label={`${strings.sourcesUse} · ${doc.filename}`}
                        >
                          <i className="fas fa-comment-dots" aria-hidden="true" />
                        </button>
                        {canDelete && (
                          <button
                            type="button"
                            className={`${styles.docAction} ${styles.docActionDanger}`}
                            onClick={() => setConfirmTarget(doc)}
                            disabled={isDeleting}
                            title={strings.sidebarDelete ?? 'Delete'}
                            aria-label={`${strings.sidebarDelete ?? 'Delete'} · ${doc.filename}`}
                          >
                            <i className={`fas ${isDeleting ? 'fa-spinner fa-spin' : 'fa-trash'}`} aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            </section>
          )
        })()}
      </div>

      {confirmTarget && (
        <div
          className={styles.confirmScrim}
          onClick={(e) => { if (e.target === e.currentTarget) setConfirmTarget(null) }}
        >
          <div className={styles.confirmCard} dir={isArabic ? 'rtl' : 'ltr'} role="alertdialog" aria-modal="true">
            <span className={styles.confirmTitle}>{strings.myDocsConfirmDeleteTitle}</span>
            <p className={styles.confirmBody}>{strings.myDocsConfirmDeleteBody}</p>
            <div className={styles.confirmFile}>{confirmTarget.filename}</div>
            <div className={styles.confirmActions}>
              <button type="button" className={styles.confirmCancel} onClick={() => setConfirmTarget(null)}>
                {strings.cancel ?? 'Cancel'}
              </button>
              <button
                type="button"
                className={styles.confirmDanger}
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
    </aside>
  )
}
