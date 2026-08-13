"""Chat Observer memory system for the RAG Assistant.

Architecture:
  - Chat Observer     : Cohere call after every answer — compresses the full
                        conversation into a structured JSON summary stored in
                        Oracle (role='memory' row per chat thread, MERGE upsert).
  - Query Reformulator: Cohere call before RAG retrieval — rewrites the raw user
                        question into a fully self-contained query using the memory
                        summary + last 2 raw turns. Handles any language or dialect
                        without keyword lists.
  - Memory Injector   : Builds the context block injected into the main RAG prompt.

Oracle storage: no new table.  A single role='memory' row keyed on
message_id = 'mem_{chat_id}' is upserted in chat_history after every turn.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import cohere

from db.pool import db_pool, execute, fetchall, fetchone

logger = logging.getLogger(__name__)

# Max chars from a raw assistant answer kept in the recent-turns block
_RAW_ANSWER_TRIM = 600
# Hard cap on total memory context injected into the RAG prompt (~500 tokens)
_MEMORY_PROMPT_BUDGET = 2_000

_EMPTY_SUMMARY: dict = {
    "topics": [],
    "key_facts": [],
    "entities": {"roles": [], "documents": []},
    "conversation_summary": "",
    "last_question": "",
    "last_uploaded": [],  # filenames from the most recent upload — survives throwaway turns
}


# ── Oracle persistence ────────────────────────────────────────────────────────

async def _load_memory_row(conn: Any, chat_id: str) -> dict:
    """Load the memory summary for a chat thread. Returns empty summary if none exists."""
    row = await fetchone(
        conn,
        """
        SELECT content FROM chat_history
        WHERE message_id = :message_id
          AND is_deleted = 0
        FETCH FIRST 1 ROWS ONLY
        """,
        {"message_id": f"mem_{chat_id}"},
    )
    if not row or not row.get("content"):
        return dict(_EMPTY_SUMMARY)
    try:
        return json.loads(row["content"])
    except Exception:
        return dict(_EMPTY_SUMMARY)


async def _save_memory_row(conn: Any, chat_id: str, user_id: str, summary: dict) -> None:
    """Upsert the memory summary using Oracle MERGE on deterministic message_id."""
    memory_id = f"mem_{chat_id}"
    content = json.dumps(summary, ensure_ascii=False)
    await execute(
        conn,
        """
        MERGE INTO chat_history tgt
        USING (SELECT :message_id AS message_id FROM dual) src
        ON (tgt.message_id = src.message_id)
        WHEN MATCHED THEN
            UPDATE SET content = :content
        WHEN NOT MATCHED THEN
            INSERT (message_id, chat_id, user_id, agent_type, agent_id,
                    sequence_number, role, content, action_type, chat_title,
                    trainer_processed, is_deleted, created_at)
            VALUES (:message_id, :chat_id, :user_id, 'rag', NULL,
                    0, 'system', :content, NULL, NULL,
                    0, 0, SYSTIMESTAMP)
        """,
        {
            "message_id": memory_id,
            "chat_id": chat_id,
            "user_id": user_id,
            "content": content,
        },
    )


async def _load_recent_turns(conn: Any, chat_id: str, n: int = 2) -> list[dict]:
    """Return the last n Q&A pairs (oldest → newest), excluding the current user message."""
    rows = await fetchall(
        conn,
        """
        SELECT role, content FROM (
            SELECT role, content, sequence_number
            FROM chat_history
            WHERE chat_id    = :chat_id
              AND agent_type = 'rag'
              AND is_deleted = 0
              AND role       IN ('user', 'assistant')
              AND sequence_number < (
                  SELECT MAX(sequence_number)
                  FROM chat_history
                  WHERE chat_id    = :chat_id
                    AND agent_type = 'rag'
              )
            ORDER BY sequence_number DESC
            FETCH FIRST :limit ROWS ONLY
        )
        ORDER BY sequence_number ASC
        """,
        {"chat_id": chat_id, "limit": n * 2},
    )
    return [{"role": r["role"], "content": r["content"] or ""} for r in rows]


# ── Pre-check: Intent Classifier + Query Reformulator (single Cohere call) ────

async def classify_and_reformulate(
    co: cohere.AsyncClient,
    user_query: str,
    summary: dict,
    recent_turns: list[dict],
    newly_uploaded: list[str] | None = None,
) -> dict[str, str]:
    """
    Single Cohere call that does three things simultaneously:

    1. Classifies the user's intent:
         "chitchat"        — greeting, farewell, thanks, or non-policy small-talk
         "summary_request" — user wants a recap/summary of THIS conversation
         "follow_up"       — user is continuing a previous topic
         "new_question"    — user is asking about a completely new topic

    2. Rewrites the query into a fully self-contained form (for follow_ups).
       Handles free-form English input — no
       hardcoded keyword lists.

    3. For "chitchat" intent only: generates a short, natural response in the
       same language/dialect as the user — no hardcoded strings.

    Returns:
        {"intent": str, "reformulated_query": str, "chitchat_response": str}

    On any failure, returns {"intent": "new_question", "reformulated_query": user_query,
    "chitchat_response": ""} so the main RAG flow never breaks.
    """
    # Build compact context block (kept short — this is a cheap pre-check call)
    context_parts = []
    for msg in recent_turns[-2:]:
        label = "User" if msg["role"] == "user" else "Assistant"
        text = msg["content"][:300] if msg["role"] == "assistant" else msg["content"]
        context_parts.append(f"{label}: {text}")

    context_block = "\n".join(context_parts) if context_parts else "No prior conversation."

    # Prepend newly-uploaded file hint so the classifier resolves ALL vague
    # pronouns to the new document, not something from prior turns.
    # Priority 1: files flushed from the pending buffer this exact turn (highest confidence).
    # Priority 2: files stored in memory from a previous turn where the user sent a throwaway
    #             acknowledgement ("ok", "got it", etc.) without asking a real question yet.
    safe_new = [str(f) for f in newly_uploaded] if newly_uploaded else []
    if not safe_new and summary:
        safe_new = [str(f) for f in summary.get("last_uploaded", [])]
    if safe_new:
        names = ", ".join(f'"{n}"' for n in safe_new)
        doc_label = "these newly uploaded files" if len(safe_new) > 1 else "the newly uploaded file"
        upload_hint = (
            f"[CONTEXT OVERRIDE — The user recently uploaded {doc_label}: {names}. "
            f"Rule: unless the user's message explicitly names a DIFFERENT specific document by name, "
            f"treat the entire question as being about {doc_label}. "
            f"This applies regardless of how the question is phrased — pronouns, vague follow-ups, "
            f"continuations, or anything else. Do not use the previous conversation to resolve the subject.]"
        )
        context_block = upload_hint + "\n" + context_block

    # Detect user query language explicitly so the LLM cannot default to the context language
    _arabic_chars = sum(1 for c in user_query if "\u0600" <= c <= "\u06FF")
    _total_alpha  = sum(1 for c in user_query if c.isalpha())
    _is_arabic    = _total_alpha > 0 and (_arabic_chars / _total_alpha) > 0.4
    chitchat_lang_instruction = (
        "Write chitchat_response in English."
        if _is_arabic else
        "Write chitchat_response in English."
    )

    prompt = f"""You are a consultation assistant that searches uploaded documents and provides page-level citations.
Given the conversation context and the user's latest message, do the following:

1. Classify the intent as exactly one of:
   - "chitchat": greeting, farewell, thanks, expressions of satisfaction, or any message
     that is NOT a question about policy, data, reports, or documents
     (e.g. "hello", "hi", "مرحبا", "هلا", "شكراً", "thank you", "bye", "كيف حالك")
   - "summary_request": user is asking for a recap or summary of THIS CONVERSATION HISTORY only
     — what topics were discussed, what was said, etc.
     (e.g. "recap", "what did we discuss", "وش تكلمنا", "summarize our conversation", "اعطيني خلاصة محادثتنا")
     IMPORTANT:
     - If the user is asking to summarize an UPLOADED DOCUMENT (e.g. "summarize the file",
       "give me a brief of the document", "what is the main idea of the uploaded file",
       "ملخص الملف", "لخص الوثيقة"), that is a "follow_up" — NOT a "summary_request".
     - If there is a [CONTEXT OVERRIDE] block in the conversation context above (meaning a file
       was recently uploaded), AND the user sends a vague or unqualified summary/brief request
       — e.g. "summarize this", "give me a summary", "give a brief", "give short brief",
       "summarize", "brief", "tldr", "what's in it", "what does it say",
       "لخصه", "لخص لي", "عطني خلاصة", "ما فيه", "ايش فيه" —
       treat it as "follow_up" because "this" / "it" refers to the uploaded document.
     - Only use "summary_request" when the user EXPLICITLY refers to the conversation itself:
       "summarize our conversation", "what did we discuss", "recap what was said",
       "اعطيني خلاصة المحادثة", "وش تكلمنا" — NOT a bare "summarize" when a file is present.
   - "follow_up": user is continuing or asking more about a policy topic already discussed,
     OR asking about an uploaded document referenced in the context
   - "new_question": user is asking about a policy, data, report, or document topic not yet discussed

2. For "follow_up" only: rewrite the query to be fully self-contained using context from the conversation.
   Resolve pronouns and vague references ("it", "that", "the previous topic") using the recent exchanges.
   For all other intents: set reformulated_query to the original message unchanged.

3. For "chitchat" only: write a short, warm, natural response. {chitchat_lang_instruction}
   "If this is a first greeting with no prior conversation, introduce yourself briefly and invite a question. "
   "If the user is expressing thanks or acknowledgment mid-conversation, respond warmly and naturally "
   "(e.g. 'You're welcome!', 'Happy to help!') — do NOT re-introduce yourself. "
   "Keep it to 1–2 sentences and match the user's tone."
   For all other intents: set chitchat_response to an empty string.

Conversation context:
{context_block}

User's latest message: {user_query}

Respond with ONLY a valid JSON object — no markdown, no explanation:
{{"intent": "<chitchat|summary_request|follow_up|new_question>", "reformulated_query": "<rewritten or original>", "chitchat_response": "<response or empty string>"}}

Rules:
- Preserve the original language (Arabic dialect, MSA, English, or mixed) in reformulated_query
- Keep reformulated_query to one concise sentence
- If the query looks like a follow-up (uses words like "what about", "and for", "same for", "how about", pronouns like "they/them/it", Arabic equivalents like "ماذا عن", "وماذا عن", "وهم", "هو", "هي") BUT the last 2 turns discuss a completely different topic from what the query implies, classify it as "new_question" and return reformulated_query unchanged"""

    _default = {"intent": "new_question", "reformulated_query": user_query, "chitchat_response": ""}
    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    try:
        response = await co.chat(message=prompt, model=model)
        raw = response.text.strip()
        # Strip markdown code fences if model wraps in ```json ... ```
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw.strip())
        intent = parsed.get("intent", "new_question")
        reformulated = parsed.get("reformulated_query", user_query).strip().strip('"').strip("'")
        chitchat_response = parsed.get("chitchat_response", "").strip().strip('"').strip("'")
        # Validate intent value
        if intent not in ("chitchat", "summary_request", "follow_up", "new_question"):
            intent = "new_question"
        # ── Hard override: document-present + vague summary → document summary ──
        # If the LLM classified this as a conversation recap BUT a document is
        # uploaded in this thread, check whether the user explicitly mentioned
        # the conversation. If they did not, they almost certainly mean the
        # document — override to follow_up so RAG runs against the file.
        if intent == "summary_request" and safe_new:
            _q_lower = user_query.lower()
            _explicit_convo_keywords = (
                "conversation", "our chat", "what we discussed", "what we said",
                "محادثة", "محادثتنا", "تكلمنا", "قلنا", "ما قلنا", "سبق وتكلمنا",
            )
            if not any(kw in _q_lower for kw in _explicit_convo_keywords):
                intent = "follow_up"
        return {
            "intent": intent,
            "reformulated_query": reformulated or user_query,
            "chitchat_response": chitchat_response,
        }
    except Exception as exc:
        logger.warning("classify_and_reformulate failed: %s", exc)
        return _default


# ── Chat Observer ─────────────────────────────────────────────────────────────

async def update_memory(
    co: cohere.AsyncClient,
    chat_id: str,
    user_id: str,
    user_question: str,
    assistant_answer: str,
    existing_summary: dict,
    newly_uploaded: list[str] | None = None,
    intent: str = "new_question",
) -> None:
    """
    Chat Observer: ask Cohere to update the JSON summary with the latest turn.

    Called as asyncio.create_task (fire-and-forget) so it never blocks
    the response sent back to the user.
    Acquires its own DB connection so it is not affected by the request
    connection being released before this task executes.
    """
    existing_json = json.dumps(existing_summary, ensure_ascii=False, indent=2)

    observer_prompt = f"""You are a conversation memory observer for a policy consultation assistant.

Current memory:
{existing_json}

New exchange:
User: {user_question}
Assistant: {assistant_answer[:800]}

Update the memory JSON to reflect this new exchange. Be concise.
Return ONLY valid JSON with these exact keys:
- "topics": list of policy topics discussed (max 8, no duplicates)
- "key_facts": list of key facts or rules established (max 10 short phrases)
- "entities": object with "roles" (list of roles/people mentioned) and "documents" (list of document names cited)
- "conversation_summary": one sentence describing the overall conversation focus
- "last_question": the user's most recent question verbatim

Return ONLY the JSON object. No explanation, no markdown fences."""

    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    try:
        response = await co.chat(message=observer_prompt, model=model)
        raw = response.text.strip()
        # Strip markdown code fences if model wraps in ```json ... ```
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        updated = json.loads(raw.strip())
        # Ensure all required keys exist
        for key, default in _EMPTY_SUMMARY.items():
            if key not in updated:
                updated[key] = default
        # Directly merge newly_uploaded filenames into entities.documents so
        # the second turn about doc3 works without relying on LLM inference.
        safe_new = [str(f) for f in newly_uploaded] if newly_uploaded else []
        if safe_new:
            existing_docs = updated.get("entities", {}).get("documents", [])
            merged = list(existing_docs)
            for fn in safe_new:
                if fn not in merged:
                    merged.append(fn)
            updated.setdefault("entities", {})["documents"] = merged
        # Track last_uploaded so classify_and_reformulate can resolve pronouns on the
        # turn AFTER a throwaway acknowledgement ("ok", "got it", etc.).
        # Managed entirely in code — never delegated to the LLM observer.
        if safe_new:
            # New upload this turn — store it
            updated["last_uploaded"] = safe_new
        elif intent == "new_question":
            # User moved to an unrelated topic — the upload context expires
            updated["last_uploaded"] = []
        else:
            # follow_up / chitchat / summary_request — keep the existing signal alive
            updated["last_uploaded"] = existing_summary.get("last_uploaded", [])
        if db_pool is None:
            logger.warning("Chat Observer skipped for chat_id=%s: pool not available", chat_id)
            return
        async with db_pool.acquire() as _conn:
            _conn.autocommit = True
            await _save_memory_row(_conn, chat_id, user_id, updated)
        logger.debug("Memory updated for chat_id=%s topics=%s", chat_id, updated.get("topics"))
    except Exception as exc:
        logger.warning("Chat Observer failed for chat_id=%s: %s", chat_id, exc)
        # Never raise — memory failure must never break the main answer flow


# ── Memory Injector ───────────────────────────────────────────────────────────

def build_memory_context(summary: dict, recent_turns: list[dict]) -> str:
    """
    Build the memory context block injected into the RAG prompt.

    Combines:
      - Cohere-compressed structured summary (covers all turns)
      - Last 2 raw Q&A turns verbatim (preserves exact phrasing)

    Total: ~300–400 tokens, fixed regardless of conversation length.
    """
    blocks = []

    if recent_turns:
        raw_lines = []
        for msg in recent_turns:
            label = "User" if msg["role"] == "user" else "Assistant"
            text = msg["content"]
            if msg["role"] == "assistant" and len(text) > _RAW_ANSWER_TRIM:
                text = text[:_RAW_ANSWER_TRIM] + "..."
            raw_lines.append(f"{label}: {text}")
        blocks.append("Recent exchanges:\n" + "\n".join(raw_lines))

    if not blocks:
        return ""

    context = "\n\n".join(blocks)
    if len(context) > _MEMORY_PROMPT_BUDGET:
        context = context[-_MEMORY_PROMPT_BUDGET:]
    return context


# ── Conversation history loader (for summary requests) ───────────────────────

async def _load_full_history(conn: Any, chat_id: str) -> list[dict]:
    """Load ALL user/assistant turns for a chat thread, oldest first."""
    rows = await fetchall(
        conn,
        """
        SELECT role, content
        FROM chat_history
        WHERE chat_id    = :chat_id
          AND agent_type = 'rag'
          AND is_deleted = 0
          AND role       IN ('user', 'assistant')
        ORDER BY sequence_number ASC
        """,
        {"chat_id": chat_id},
    )
    return [{"role": r["role"], "content": r["content"] or ""} for r in rows]


async def answer_from_history(
    co: cohere.AsyncClient,
    conn: Any,
    chat_id: str,
    user_query: str,
) -> dict[str, Any]:
    """
    Generate a comprehensive answer from the full conversation history.

    Called when classify_and_reformulate returns intent="summary_request".
    Bypasses RAG entirely — no vector search, no document retrieval.
    Returns {"answer": str, "citations": []}
    """
    turns = await _load_full_history(conn, chat_id)
    if not turns:
        return {
            "answer": "لا توجد محادثة سابقة لتلخيصها. / No prior conversation to summarize.",
            "citations": [],
        }

    # Build a readable transcript (trim long assistant answers to keep prompt lean)
    transcript_lines = []
    for msg in turns:
        label = "المستخدم" if msg["role"] == "user" else "المساعد"
        text = msg["content"]
        if msg["role"] == "assistant" and len(text) > 1_000:
            text = text[:1_000] + "..."
        transcript_lines.append(f"{label}: {text}")
    transcript = "\n\n".join(transcript_lines)

    # Detect response language from the user's query
    arabic_chars = sum(1 for c in user_query if "\u0600" <= c <= "\u06FF")
    total_alpha = sum(1 for c in user_query if c.isalpha())
    is_arabic = total_alpha > 0 and (arabic_chars / total_alpha) > 0.4
    lang_instruction = (
        "أجب باللغة العربية. قدّم الملخص بشكل منظّم مع عناوين واضحة لكل موضوع."
        if is_arabic
        else "Respond in English. Structure the summary with clear headings for each topic."
    )

    summary_prompt = f"""You are a conversation summarization assistant. {lang_instruction}

Below is the full conversation transcript between a user and a policy consultation assistant.

{transcript}

User's request: {user_query}

Write a comprehensive summary covering ALL topics discussed in the conversation — not just the most recent one.
Include key facts, figures, and conclusions mentioned for each topic.
Be factual and concise. Do not add any information not present in the conversation."""

    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    try:
        response = await co.chat(message=summary_prompt, model=model)
        return {"answer": response.text, "citations": []}
    except Exception as exc:
        logger.error("answer_from_history failed chat_id=%s: %s", chat_id, exc)
        return {
            "answer": "حدث خطأ أثناء إنشاء الملخص. / Error generating summary.",
            "citations": [],
        }


# ── Public entry points ───────────────────────────────────────────────────────

async def load_context_for_query(
    conn: Any,
    chat_id: str,
) -> tuple[dict, list[dict]]:
    """
    Load the memory summary and last 2 raw turns before the RAG query.
    Returns: (summary dict, recent_turns list)
    """
    summary = await _load_memory_row(conn, chat_id)
    recent_turns = await _load_recent_turns(conn, chat_id, n=2)
    return summary, recent_turns