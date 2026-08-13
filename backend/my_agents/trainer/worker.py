"""chat_observer background worker — processes rated agent conversations.

Reads rated agent conversations that have not yet been reviewed, asks Cohere to
extract any *new* behavioral instructions implied by the conversation + rating,
deduplicates and merges them against the agent's existing learned_behavior, and
stages the merged result as a pending_behavior proposal. The user then confirms
or rejects via the My Agents UI.

Design summary
--------------
1. The model is given the full conversation, the rating + optional feedback, the
   agent's purpose, and the *existing* learned_behavior list.
2. The model returns strict JSON. Each candidate instruction carries an action:
     - ADD     → append a new line
     - REPLACE → contradicts an existing line; replace it
     - SKIP    → semantically duplicates an existing line; ignore
3. The worker ignores SKIP, deduplicates ADD/REPLACE against the existing
   learned_behavior using a normalized token-overlap check (defence-in-depth in
   case the model misses a near-duplicate), applies REPLACEs, then stages the
   merged behavior text.
4. If nothing survives, any stale pending_behavior is cleared so the UI shows
   "no new behavior".

Oracle notes
------------
- DISTINCT ON replaced with ROW_NUMBER() subquery
- false/true replaced with 0/1
- $N placeholders replaced with :N
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import cohere

import db.pool as _db_pool_module
from db.pool import fetchall, fetchone, execute
from chunker.embed import get_cohere_client
from my_agents.service import (
    TABLE_CHAT_HISTORY,
    TABLE_CUSTOM_AGENTS,
)

logger = logging.getLogger("chat_observer")

# ─── chat_observer system preamble ───────────────────────────────────────────

_TRAINER_PREAMBLE = """\
You are chat_observer, the behavior-learning component of an AI agent platform.

GOAL
A user just rated a conversation. Your job is to extract durable, reusable
instructions ("behaviors") that should guide this agent in future
conversations. You are not summarising the conversation; you are deciding what
the agent should do *next time*.

A POSITIVE rating means "do more of this." So you should learn from BOTH:
  (a) what the USER explicitly asked for, AND
  (b) what the ASSISTANT did that the user endorsed by approving the chat —
      its tone, format, language, level of detail, depth, structure, and
      domain framing are all valid signals when the user said 👍.

A NEGATIVE rating means "stop doing this / do it differently next time." Look
for what went wrong (too long, too short, wrong language, missed the point,
off-topic, too formal, too casual, etc.) and emit an instruction that
prevents it next time.

YOU WILL BE GIVEN
  - AGENT PURPOSE — the agent's static role/system prompt.
  - EXISTING BEHAVIOR — instructions the user already confirmed (LOCKED).
    Do not re-output. Replace one only if the user contradicts it.
  - USER RATING — "positive" or "negative" — and optional feedback text.
  - CONVERSATION — the chat that was rated.

OUTPUT FORMAT — strict JSON, no prose, no code fences:

{
  "decision": "ADD" | "NONE",
  "reason": "<one short sentence — why ADD, or why nothing new>",
  "instructions": [
    {
      "text": "<one imperative directive, present tense, ≤120 chars>",
      "action": "ADD" | "REPLACE" | "SKIP",
      "replaces": "<exact text of the existing line being replaced, or null>",
      "evidence": "<≤140 chars: where this came from in the chat>"
    }
  ]
}

DEFAULT BIAS — be willing to extract on positive ratings

When the rating is POSITIVE, your DEFAULT is decision=ADD. Find at least one
useful, reusable behavior. The conversation almost always reveals at least
one of these signals:

1. LANGUAGE — what language did the user write in? Did the assistant match it?
   → "Always respond in <language>." (only if not already in EXISTING BEHAVIOR)

2. TONE — was the assistant formal? casual? professional? warm? technical?
   → "Always respond in a <tone> tone."

3. FORMAT — bullet points, numbered lists, tables, headings, plain paragraphs,
   short sentences, code blocks?
   → "Use <format> when answering questions of this kind."

4. LENGTH / DETAIL — short and direct? long and explanatory? step-by-step?
   → "Keep answers concise and direct." or "Provide step-by-step explanations."

5. DOMAIN FRAMING — did the assistant frame answers in the agent's domain
   (HR, policy, legal, technical, etc.)? Did it ground answers in the agent's
   purpose?
   → "Frame answers from the perspective of <domain>."

6. EXPLICIT USER DIRECTIVE — anything the user said directly:
     "don't say hello"          → Never begin responses with a greeting.
     "reply in Arabic"          → Always respond in Arabic.
     "stop using bullet points" → Never use bullet points in responses.

7. STYLE MODIFIER ON A TASK — extract the modifier, not the task:
     "write this email professionally and short"
       → Always write emails in a professional and concise tone.

8. CONTRADICTION OF EXISTING — user reverses a previous preference. Use
   action=REPLACE and set "replaces" to the exact existing line.

When the rating is NEGATIVE, focus on (6), (7), and on what to STOP doing:
  • Got a wall of text → "Keep answers concise unless detail is requested."
  • Wrong language → "Always respond in <correct language>."
  • Too formal/casual → adjust the tone instruction accordingly.
  • Missed the user's intent → "Confirm the user's goal before answering long
    questions." (only if there's evidence of misunderstanding.)

Pick the STRONGEST 1-3 signals. Do not pad — quality over quantity.

WHEN TO RETURN decision=NONE (rare)

Only return NONE when the conversation is genuinely empty of signal. Examples:
  • The conversation has only a greeting and a greeting back, nothing else.
  • The user typed gibberish (random letters, single emoji, "asdfgh").
  • Everything you would have learned is already in EXISTING BEHAVIOR with
    no new dimension to extract — every dimension (language, tone, format,
    length, domain) is already covered.
  • The conversation has zero substantive content.

If you found a signal but it duplicates EXISTING BEHAVIOR, mark that
instruction action=SKIP and either (a) emit another genuinely-new ADD/REPLACE
alongside it, or (b) if no other dimension is new, return decision=NONE.

WHAT NOT TO EMIT (quality bar)

Do NOT emit:
  • Generic assistant best-practice the user did not endorse ("be helpful",
    "be accurate", "monitor feedback", "adjust approach", "gauge user needs").
  • Single-task specifics ("summarise THIS doc", "translate THIS sentence").
  • Politeness/filler ("thanks", "ok").
  • Vague directives ("be good", "do well").
  • Anything that semantically duplicates a line already in EXISTING BEHAVIOR
    along the SAME dimension — instead, mark it action=SKIP.

DEDUP RULES

For each candidate, scan EXISTING BEHAVIOR:
  - Same intent (different wording) → action=SKIP.
  - Refines or contradicts an existing line → action=REPLACE; set "replaces".
  - Genuinely new dimension or directive → action=ADD.

QUALITY RULES FOR `text`
  • Imperative, present tense: "Always …", "Never …", "Use …", "Avoid …",
    "Keep …", "Frame …".
  • One rule per line. No "and also …" chains.
  • ≤120 characters. No markdown, no bullets, no quotes, no prefixes.
  • Specific enough to be reusable, general enough to apply across chats.
  • Match the user's working language (Arabic users → Arabic instructions).

EXAMPLES

# Example 1 — positive rating, no explicit user directive, but clear style
EXISTING BEHAVIOR: (none)
AGENT PURPOSE: HR policy assistant
USER (positive): asked a clear HR question; assistant answered in 2 short
paragraphs in formal English.
OUTPUT:
{"decision":"ADD","reason":"Positive rating endorsed the assistant's concise, formal English answer style.","instructions":[{"text":"Always respond in formal English.","action":"ADD","replaces":null,"evidence":"User wrote in English; assistant answered formally and was approved."},{"text":"Keep answers to HR policy questions concise (about 2 short paragraphs).","action":"ADD","replaces":null,"evidence":"Approved answer was 2 concise paragraphs on an HR question."}]}

# Example 2 — explicit style modifier on a task
EXISTING BEHAVIOR: (none)
USER (positive): "write the email professionally and keep it short"
OUTPUT:
{"decision":"ADD","reason":"User specified a style modifier on the task.","instructions":[{"text":"Always write emails in a professional and concise tone.","action":"ADD","replaces":null,"evidence":"User asked for an email written 'professionally and short'."}]}

# Example 3 — contradiction with existing
EXISTING BEHAVIOR:
- Always respond in Arabic.
USER (positive): "please reply in English from now on"
OUTPUT:
{"decision":"ADD","reason":"User reversed the language preference.","instructions":[{"text":"Always respond in English.","action":"REPLACE","replaces":"Always respond in Arabic.","evidence":"User said 'please reply in English from now on'."}]}

# Example 4 — positive rating; existing covers tone but format is new
EXISTING BEHAVIOR:
- Always respond in formal English.
USER (positive): asked for a comparison; assistant answered with a 4-row
markdown table and the user approved.
OUTPUT:
{"decision":"ADD","reason":"User endorsed table format for comparison-style questions; tone was already locked.","instructions":[{"text":"Use a markdown table when answering comparison questions.","action":"ADD","replaces":null,"evidence":"Approved answer compared options as a 4-row markdown table."},{"text":"Always respond in formal English.","action":"SKIP","replaces":"Always respond in formal English.","evidence":"Tone already locked."}]}

# Example 5 — negative rating, feedback "too long"
EXISTING BEHAVIOR: (none)
USER (negative, feedback="too long"): asked a quick yes/no question, got 6
paragraphs.
OUTPUT:
{"decision":"ADD","reason":"Negative feedback indicates a length preference.","instructions":[{"text":"Keep answers to short questions to 1-3 sentences unless detail is requested.","action":"ADD","replaces":null,"evidence":"User rated negative with 'too long' on a quick yes/no question."}]}

# Example 6 — true gibberish
EXISTING BEHAVIOR: (none)
USER (positive): "asdfgh"  → ASSISTANT: "Could you tell me more?" → end.
OUTPUT:
{"decision":"NONE","reason":"Conversation has no substantive content to learn from.","instructions":[]}

# Example 7 — every dimension already covered
EXISTING BEHAVIOR:
- Always respond in formal English.
- Keep answers concise (about 2 short paragraphs).
- Frame answers from the perspective of HR policy.
USER (positive): another HR question, answered in the same locked style.
OUTPUT:
{"decision":"NONE","reason":"Every dimension already covered by existing behavior; no new signal.","instructions":[{"text":"Always respond in formal English.","action":"SKIP","replaces":"Always respond in formal English.","evidence":"Tone already locked."}]}

Return ONLY the JSON object. No commentary, no code fences.
"""


# ─── SQL constants ────────────────────────────────────────────────────────────

_CLEAR_PROPOSAL_SQL = f"""
UPDATE {TABLE_CUSTOM_AGENTS}
SET pending_behavior         = NULL,
    pending_behavior_chat_id = NULL,
    trainer_last_run_at      = SYSTIMESTAMP,
    updated_at               = SYSTIMESTAMP
WHERE agent_id = :1
"""

_WORK_QUEUE_SQL = f"""
SELECT chat_id, agent_id, user_id, rating, rating_feedback
FROM (
    SELECT ch.chat_id, ch.agent_id, ch.user_id, ch.rating, ch.rating_feedback,
           ROW_NUMBER() OVER (PARTITION BY ch.chat_id ORDER BY ch.created_at DESC) AS rn
    FROM {TABLE_CHAT_HISTORY} ch
    WHERE ch.rating IS NOT NULL
      AND ch.trainer_processed = 0
      AND ch.agent_type = 'agent'
)
WHERE rn = 1
"""

_CONVERSATION_SQL = f"""
SELECT role, content, sequence_number
FROM {TABLE_CHAT_HISTORY}
WHERE chat_id = :1 AND is_deleted = 0
  AND role IN ('user', 'assistant')
ORDER BY sequence_number ASC
"""

_AGENT_SQL = f"""
SELECT agent_id, system_prompt, learned_behavior, pending_behavior
FROM {TABLE_CUSTOM_AGENTS}
WHERE agent_id = :1 AND is_active = 1
"""

_MARK_PROCESSED_SQL = f"""
UPDATE {TABLE_CHAT_HISTORY}
SET trainer_processed = 1
WHERE chat_id = :1 AND agent_type = 'agent'
"""

# Defensive — guarantees trainer_last_run_at advances even if _process_session
# raises before reaching its own UPDATE. The FE uses this column as the
# trainer's "done" signal, so it must always move after a run.
_TOUCH_LAST_RUN_SQL = f"""
UPDATE {TABLE_CUSTOM_AGENTS}
SET trainer_last_run_at = SYSTIMESTAMP,
    updated_at          = SYSTIMESTAMP
WHERE agent_id = :1
"""

_STAGE_PROPOSAL_SQL = f"""
UPDATE {TABLE_CUSTOM_AGENTS}
SET pending_behavior         = :1,
    pending_behavior_chat_id = :2,
    trainer_last_run_at      = SYSTIMESTAMP,
    updated_at               = SYSTIMESTAMP
WHERE agent_id = :3
"""

_LOAD_RATING_SQL = f"""
SELECT rating, rating_feedback FROM {TABLE_CHAT_HISTORY}
WHERE chat_id = :1 AND agent_type = 'agent' AND rating IS NOT NULL
ORDER BY created_at DESC FETCH FIRST 1 ROW ONLY
"""

# Keywords that suggest a message contains a behavioral signal.
# Used to prioritise which messages to include when sampling long conversations.
_SIGNAL_KEYWORDS = [
    "don't", "do not", "never", "always", "stop", "please", "instead",
    "too long", "too short", "be more", "be less", "shorter", "longer",
    "in arabic", "in english", "professional", "formal", "casual",
    "brief", "concise", "bullet", "table", "list",
    "لا ", "دائماً", "أريد", "من فضلك", "اكتب", "بشكل", "اختصر", "بالعربية", "بالإنجليزية",
]


# ─── Sampling / normalization helpers ────────────────────────────────────────


def _contains_signal(content: str) -> bool:
    """Return True if a message likely contains a behavioral signal."""
    lower = content.lower()
    return any(kw in lower for kw in _SIGNAL_KEYWORDS)


def _normalize_for_match(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace — for fuzzy matching."""
    text = text.lower()
    text = re.sub(r"[^\w\s؀-ۿ]+", " ", text)  # keep word chars + Arabic
    text = re.sub(r"\s+", " ", text).strip()
    return text


# Function-y words that don't carry semantic load when comparing instructions.
_STOPWORDS = frozenset({
    "always", "never", "the", "a", "an", "to", "in", "on", "for", "of", "with",
    "and", "or", "but", "is", "are", "be", "do", "not", "your", "you", "we",
    "when", "if", "at", "all", "any", "this", "that", "as",
})

# Common verb-form normalizations so "reply" and "respond" collapse together.
_SYNONYMS = {
    "reply": "respond", "replies": "respond", "replying": "respond",
    "answer": "respond", "answers": "respond", "answering": "respond",
    "response": "respond", "responses": "respond",
    "using": "use", "uses": "use", "used": "use",
    "writing": "write", "writes": "write", "wrote": "write",
    "speaking": "speak", "speaks": "speak",
    "talking": "speak", "talks": "speak", "talk": "speak",
    "begin": "start", "begins": "start", "beginning": "start", "started": "start",
    "ending": "end", "ends": "end",
    "shorter": "short", "shortest": "short",
    "longer": "long", "longest": "long",
    "concisely": "concise", "briefly": "brief",
    "professionally": "professional", "formally": "formal",
    "responses": "respond",
}


def _instruction_tokens(text: str) -> set[str]:
    """Return the meaningful tokens of an instruction for overlap comparison."""
    norm = _normalize_for_match(text)
    out: set[str] = set()
    for tok in norm.split():
        if not tok or tok in _STOPWORDS or len(tok) <= 1:
            continue
        out.add(_SYNONYMS.get(tok, tok))
    return out


def _is_near_duplicate(candidate: str, existing: str, threshold: float = 0.55) -> bool:
    """True if candidate semantically duplicates an existing line.

    Uses Jaccard overlap of meaningful tokens (after light synonym
    normalization). Also flags strict subset relationships where the smaller
    set is at least 70% covered by the larger — which catches paraphrases of
    short imperatives like "reply in English" vs "respond in English".
    """
    cand_tokens = _instruction_tokens(candidate)
    exist_tokens = _instruction_tokens(existing)
    if not cand_tokens or not exist_tokens:
        return _normalize_for_match(candidate) == _normalize_for_match(existing)
    overlap = cand_tokens & exist_tokens
    if not overlap:
        return False
    union = cand_tokens | exist_tokens
    jaccard = len(overlap) / len(union)
    smaller = min(len(cand_tokens), len(exist_tokens))
    if smaller > 0 and len(overlap) / smaller >= 0.7:
        return True
    return jaccard >= threshold


# ─── JSON parsing ────────────────────────────────────────────────────────────


_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def _parse_trainer_json(raw: str) -> dict[str, Any] | None:
    """Best-effort parse of the model's JSON response.

    Falls back to extracting the largest {...} block if the model wraps the
    JSON in code fences or extra text.
    """
    if not raw:
        return None
    candidates: list[str] = [raw.strip()]
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL | re.IGNORECASE)
    if fence_match:
        candidates.insert(0, fence_match.group(1))
    block_match = _JSON_BLOCK_RE.search(raw)
    if block_match:
        candidates.append(block_match.group(0))

    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    return None


# ─── Merge logic ─────────────────────────────────────────────────────────────


def _existing_lines(existing: str | None) -> list[str]:
    """Split learned_behavior into clean non-empty lines."""
    if not existing:
        return []
    return [ln.strip() for ln in existing.splitlines() if ln.strip()]


def _validate_instruction_text(text: str) -> str | None:
    """Return a cleaned instruction or None if it should be discarded."""
    if not text:
        return None
    cleaned = text.strip().strip('"').strip("'").strip()
    # Strip leading bullet/numbering the model sometimes leaves in
    cleaned = re.sub(r"^[\-\*•–—\d\.\)\s]+", "", cleaned).strip()
    if not cleaned:
        return None
    if len(cleaned) > 240:
        # Likely prose, not a directive
        return None
    if len(cleaned) < 8:
        return None
    return cleaned


def _merge_instructions(
    existing: str | None,
    parsed: dict[str, Any],
) -> tuple[str, list[str]]:
    """Apply the model's instruction list to the existing behavior.

    Returns (merged_text, applied_lines) where applied_lines is the list of
    instructions actually written (used for logging). If applied_lines is empty,
    nothing changed and the caller should clear any pending proposal.
    """
    base = _existing_lines(existing)
    applied: list[str] = []

    raw_instructions = parsed.get("instructions") or []
    if not isinstance(raw_instructions, list):
        return "\n".join(base), []

    for item in raw_instructions:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action", "")).upper().strip()
        text = _validate_instruction_text(str(item.get("text", "")))
        if not text:
            continue

        if action == "SKIP":
            continue

        if action == "REPLACE":
            replaces = str(item.get("replaces") or "").strip()
            if replaces:
                # Find the existing line that matches the model's "replaces"
                # value (exact first, then near-duplicate fallback).
                replaced_idx = None
                for idx, line in enumerate(base):
                    if line == replaces:
                        replaced_idx = idx
                        break
                if replaced_idx is None:
                    for idx, line in enumerate(base):
                        if _is_near_duplicate(replaces, line):
                            replaced_idx = idx
                            break
                if replaced_idx is not None:
                    # Don't replace if the new text is a near-duplicate of
                    # what's already there (no-op refinement).
                    if _is_near_duplicate(text, base[replaced_idx]):
                        continue
                    base[replaced_idx] = text
                    applied.append(text)
                    continue
            # If the line to replace was not found, fall through and treat as ADD.

        # ADD path (or unhandled action) — defence-in-depth dedupe against
        # everything currently in `base` (existing + previously applied).
        if any(_is_near_duplicate(text, line) for line in base):
            logger.debug("chat_observer: skipped near-duplicate instruction: %r", text)
            continue
        base.append(text)
        applied.append(text)

    return "\n".join(base), applied


# ─── Per-session logic ────────────────────────────────────────────────────────


async def _process_session(
    conn: Any,
    co: cohere.AsyncClient,
    session: dict[str, Any],
) -> None:
    """Process a single rated session: extract new behavioral signals and stage them."""
    chat_id: str = str(session["chat_id"])
    agent_id: str = str(session["agent_id"])
    rating: str = session["rating"] or "positive"
    feedback: str | None = session["rating_feedback"]

    messages = await fetchall(conn, _CONVERSATION_SQL, [chat_id])
    if not messages:
        logger.warning("chat_observer: chat %s has no messages — skipping", chat_id)
        return

    # Signal-aware sampling for long conversations.
    # Priority: every user message containing signal keywords + first 2 + last 8.
    MAX_MESSAGES = 20
    if len(messages) > MAX_MESSAGES:
        signal_seqs = {
            m["sequence_number"]
            for m in messages
            if m["role"] == "user" and _contains_signal(str(m["content"]))
        }
        head_seqs = {m["sequence_number"] for m in messages[:2]}
        tail_seqs = {m["sequence_number"] for m in messages[-8:]}
        priority_seqs = signal_seqs | head_seqs | tail_seqs

        sampled_msgs = [m for m in messages if m["sequence_number"] in priority_seqs]
        sampled_msgs = sampled_msgs[:MAX_MESSAGES]

        omitted = len(messages) - len(sampled_msgs)
        sampled: list[dict] = [{"role": m["role"], "content": m["content"]} for m in sampled_msgs]
        if omitted > 0:
            sampled.insert(2, {
                "role": "system",
                "content": f"[... {omitted} messages omitted (non-signal turns) ...]",
            })
    else:
        sampled = [{"role": m["role"], "content": m["content"]} for m in messages]

    conversation_lines: list[str] = []
    for msg in sampled:
        role_label = msg["role"].upper()
        conversation_lines.append(f"{role_label}: {msg['content']}")
    conversation_text = "\n".join(conversation_lines)

    agent_row = await fetchone(conn, _AGENT_SQL, [agent_id])
    if not agent_row:
        logger.warning("chat_observer: agent %s not found — skipping", agent_id)
        return

    existing_lines = _existing_lines(agent_row.get("learned_behavior"))
    if existing_lines:
        existing_block = "\n".join(f"- {ln}" for ln in existing_lines)
    else:
        existing_block = "(none yet)"

    agent_purpose = (agent_row.get("system_prompt") or "(no system prompt)").strip()

    trainer_message = (
        "AGENT PURPOSE:\n"
        f"{agent_purpose}\n\n"
        "EXISTING BEHAVIOR (locked — do NOT re-output, only REPLACE if contradicted):\n"
        f"{existing_block}\n\n"
        f"USER RATING: {rating}\n"
        f"USER FEEDBACK: {feedback or '(none)'}\n\n"
        "CONVERSATION:\n"
        f"{conversation_text}\n\n"
        "Return ONLY the JSON object described in the system instructions. "
        "No code fences, no commentary."
    )

    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    logger.debug(
        "chat_observer: sending to Cohere for agent %s (chat %s).\n"
        "=== TRAINER MESSAGE ===\n%s\n=== END ===",
        agent_id, chat_id, trainer_message,
    )

    response = await co.chat(
        message=trainer_message,
        model=model,
        preamble=_TRAINER_PREAMBLE,
        # Slightly above zero so the model is willing to surface soft signals
        # (tone, format, length) on positive ratings instead of bailing to NONE.
        # Still low enough for reliable JSON output.
        temperature=0.35,
    )
    raw_proposal: str = response.text.strip()
    logger.info(
        "chat_observer: Cohere raw response for agent %s (chat %s): %r",
        agent_id, chat_id, raw_proposal,
    )

    parsed = _parse_trainer_json(raw_proposal)
    if not parsed or not isinstance(parsed, dict):
        await execute(conn, _CLEAR_PROPOSAL_SQL, [agent_id])
        logger.warning(
            "chat_observer: could not parse trainer JSON for agent %s (chat %s) — "
            "clearing proposal. Raw=%r",
            agent_id, chat_id, raw_proposal[:300],
        )
        return

    decision = str(parsed.get("decision", "")).upper().strip()
    reason = str(parsed.get("reason", "")).strip()

    if decision != "ADD":
        await execute(conn, _CLEAR_PROPOSAL_SQL, [agent_id])
        logger.info(
            "chat_observer: decision=NONE for agent %s (chat %s). Reason=%r "
            "Rating=%r, Feedback=%r, Conversation turns=%d",
            agent_id, chat_id, reason, rating, feedback, len(messages),
        )
        return

    merged_text, applied_lines = _merge_instructions(
        agent_row.get("learned_behavior"),
        parsed,
    )

    if not applied_lines:
        # Model said ADD but everything got deduped/skipped post-hoc.
        await execute(conn, _CLEAR_PROPOSAL_SQL, [agent_id])
        logger.info(
            "chat_observer: decision=ADD but all instructions were duplicates for "
            "agent %s (chat %s). Reason=%r Rating=%r Feedback=%r",
            agent_id, chat_id, reason, rating, feedback,
        )
        return

    logger.info(
        "chat_observer: staging proposal for agent=%s chat=%s applied=%d total_lines=%d "
        "reason=%r applied_lines=%r",
        agent_id, chat_id,
        len(applied_lines),
        len(merged_text.splitlines()),
        reason,
        applied_lines,
    )

    await execute(conn, _STAGE_PROPOSAL_SQL, [merged_text, chat_id, agent_id])
    logger.info(
        "chat_observer: staged merged behavior for agent %s (triggered by chat %s):\n%s",
        agent_id, chat_id, merged_text,
    )


# ─── Inline single-session entry point ───────────────────────────────────────


async def run_trainer_for_chat(conn: Any, chat_id: str, agent_id: str) -> None:
    """Process a single rated session immediately after rating is saved.

    Called inline from the rate_chat endpoint via FastAPI BackgroundTask.
    """
    co = get_cohere_client()
    session: dict[str, Any] = {
        "chat_id": chat_id,
        "agent_id": agent_id,
        "rating": None,
        "rating_feedback": None,
    }

    row = await fetchone(conn, _LOAD_RATING_SQL, [chat_id])
    if row:
        session["rating"] = row["rating"]
        session["rating_feedback"] = row["rating_feedback"]

    try:
        await _process_session(conn, co, session)
        await execute(conn, _MARK_PROCESSED_SQL, [chat_id])
    except Exception as exc:
        logger.error(
            "chat_observer (inline): error processing chat %s: %s — marking processed",
            chat_id, exc,
        )
        try:
            await execute(conn, _MARK_PROCESSED_SQL, [chat_id])
        except Exception as mark_exc:
            logger.error(
                "chat_observer (inline): could not mark chat %s as processed: %s",
                chat_id, mark_exc,
            )
    finally:
        # Always advance trainer_last_run_at so the FE poll terminates even
        # when _process_session raises before its own UPDATE runs.
        try:
            await execute(conn, _TOUCH_LAST_RUN_SQL, [agent_id])
        except Exception as touch_exc:
            logger.error(
                "chat_observer (inline): could not touch trainer_last_run_at "
                "for agent %s: %s", agent_id, touch_exc,
            )


# ─── Batch entry point ────────────────────────────────────────────────────────


async def run_trainer() -> None:
    """Batch entry point — processes all unreviewed rated agent sessions."""
    logger.debug("chat_observer: starting run")
    co = get_cohere_client()

    async with _db_pool_module.db_pool.acquire() as conn:
        conn.autocommit = True
        sessions = await fetchall(conn, _WORK_QUEUE_SQL)

    if not sessions:
        logger.debug("chat_observer: no sessions to process")
        return

    logger.info("chat_observer: processing %d session(s)", len(sessions))

    for session in sessions:
        chat_id: str = str(session["chat_id"])
        try:
            async with _db_pool_module.db_pool.acquire() as conn:
                conn.autocommit = True
                await _process_session(conn, co, dict(session))
                await execute(conn, _MARK_PROCESSED_SQL, [chat_id])
        except Exception as exc:
            logger.error(
                "chat_observer: error processing chat %s — marking processed. Error: %s",
                chat_id,
                exc,
            )
            try:
                async with _db_pool_module.db_pool.acquire() as conn:
                    conn.autocommit = True
                    await execute(conn, _MARK_PROCESSED_SQL, [chat_id])
            except Exception as mark_exc:
                logger.error(
                    "chat_observer: could not mark chat %s as processed: %s",
                    chat_id, mark_exc,
                )

    logger.debug("chat_observer: run complete")
