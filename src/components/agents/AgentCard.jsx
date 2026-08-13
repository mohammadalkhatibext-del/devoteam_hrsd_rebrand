import styles from '@/app/agents/page.module.css'
import { useLanguage } from '@/context/LanguageContext'
import { firstLine } from '@/utils/textUtils'

export default function AgentCard({ agent, delay = 0, onChat, onEdit, onDelete }) {
  const { strings } = useLanguage()

  return (
    <div className={styles.agentCard} style={{ animationDelay: `${delay}s` }}>
      {/* Hover/focus-revealed edit + delete — relocated from the old banner */}
      <div className={styles.cardTopBar}>
        <button
          type="button"
          className={styles.editBtn}
          onClick={onEdit}
          title={strings.editAgentTitle}
          aria-label={strings.editAgentTitle}
        >
          <i className="fas fa-pen" aria-hidden="true" />
        </button>
        <button
          type="button"
          className={styles.deleteBtn}
          onClick={onDelete}
          title={strings.removeAgentTitle}
          aria-label={strings.removeAgentTitle}
        >
          <i className="fas fa-trash" aria-hidden="true" />
        </button>
      </div>

      {/* Identity — name */}
      <div className={styles.cardIdentity}>
        <div className={styles.cardName} dir="auto">{agent.name}</div>
      </div>

      {/* Learned behavior — clean inline section */}
      <div className={styles.cardBehaviorSection}>
        <div className={styles.cardBehaviorBody}>
          <div className={styles.cardBehaviorLabel}>
            <span className={styles.cardBehaviorIcon}>
              <i className="fas fa-brain" aria-hidden="true" />
            </span>
            {strings.learnedBehavior ?? 'Learned Behavior'}
          </div>
          <div className={styles.cardBehaviorRow} title={agent.learned_behavior || ''}>
            {agent.learned_behavior
              ? <span className={styles.cardBehaviorText} dir="auto">{firstLine(agent.learned_behavior, 110)}</span>
              : <span className={`${styles.cardBehaviorText} ${styles.cardBehaviorEmpty}`} dir="auto">{strings.noLearnedBehavior ?? 'No learned behavior yet'}</span>
            }
          </div>
        </div>
      </div>

      {/* Stats row */}
      <div className={styles.cardInfoRow}>
        <span className={styles.cardMeta}>
          <i className="fas fa-file-lines" aria-hidden="true" />
          <span className={styles.cardMetaCount}>{agent.document_count ?? 0}</span>
          <span className={styles.cardMetaLabel}>{strings.docs ?? 'docs'}</span>
        </span>
        {agent.has_pending_proposal && (
          <>
            <span className={styles.cardMetaDivider} aria-hidden="true" />
            <span className={styles.cardMetaAccent}>
              <i className="fas fa-wand-magic-sparkles" aria-hidden="true" />
              {strings.pendingProposalBadge ?? 'Trainer proposal'}
            </span>
          </>
        )}
      </div>

      {/* Chat CTA */}
      <button type="button" className={styles.chatBtn} onClick={onChat}>
        <i className="fas fa-comment-dots" aria-hidden="true" />
        <span>{strings.openChat}</span>
        <i className={`fas fa-arrow-right ${styles.chatBtnArrow}`} aria-hidden="true" />
      </button>
    </div>
  )
}
