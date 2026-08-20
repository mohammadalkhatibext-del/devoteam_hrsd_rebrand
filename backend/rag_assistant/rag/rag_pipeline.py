"""RAG query pipeline — core retrieval and generation logic.

  - Top-(k*3) chunk retrieval from Oracle 23ai VECTOR index
  - Cohere Rerank (rerank-multilingual-v3.0) trims candidates to top_k
  - Post-rerank deduplication by (filename, page_number) — best score wins
  - Inline citation filtering — only citations actually used in the answer are returned
  - Bilingual prompt — model always responds in the question's language
  - Arabic query normalization for higher recall

Oracle changes:
  - ChromaDB collection replaced by Oracle connection (conn)
  - Vector query uses VECTOR_DISTANCE(embedding, :qvec, COSINE)
  - Scope filter built directly into SQL (global + optional user/restricted)
  - Results fetched via db.pool.fetchall
"""

import logging
import os
import re
from typing import Any

import cohere

from db.pool import fetchall, to_vector
from chunker.embed import get_embedding
from chunker.chunk import _normalize_arabic
from rag_assistant.retrieval.reranker import rerank_chunks

logger = logging.getLogger(__name__)


from auth.scopes import is_ceo


def _friendly_error(exc: Exception) -> str:
    raw = str(exc)
    if "status_code" in raw and "headers" in raw:
        if "402" in raw or "payment" in raw.lower() or "billing" in raw.lower():
            return "payment_required"
        if "429" in raw or "Trial key" in raw or "rate limit" in raw.lower():
            return "rate_limit"
        m = re.search(r"""['"]message['"]\s*:\s*['"]([^'"]+)['"]""", raw)
        if m:
            msg = m.group(1)
            if "payment" in msg.lower() or "billing" in msg.lower():
                return "payment_required"
            return msg
        return "service_error"
    return raw


_ARABIC_RE = re.compile(r'[؀-ۿ]')


def _detect_language(text: str) -> str:
    """Returns 'arabic' if Arabic characters are dominant, else 'english'."""
    arabic_chars = len(_ARABIC_RE.findall(text))
    latin_chars  = len(re.findall(r'[A-Za-z]', text))

    if arabic_chars == 0:
        return "english"
    if latin_chars == 0:
        return "arabic"          # pure Arabic — no ratio needed
    # Mixed text: apply threshold
    total_alpha = arabic_chars + latin_chars
    return "arabic" if (arabic_chars / total_alpha) > 0.3 else "english"


def _build_scope_clause(user_id: str | None, user_role: str) -> tuple[str, dict[str, Any]]:
    """
    Build the Oracle WHERE clause that limits which chunks the user can see.

    Scope vocabulary matches OCI path prefixes and the SCOPE_MAP in service.py:
      - Everyone sees scope='public' rows (rag/public/…).
      - If user_id is provided, they also see their own scope='personal' rows (rag/personal/{user_id}/…).
      - Ministers additionally see all scope='minister' rows (rag/minister/…).
    """
    clauses = ["kbv.scope = 'public'"]
    params: dict[str, Any] = {}

    if user_id:
        clauses.append("(kbv.scope = 'personal' AND kbv.user_id = :user_id)")
        params["user_id"] = user_id

    if is_ceo(user_role):
        clauses.append("kbv.scope = 'minister'")

    return " OR ".join(f"({c})" for c in clauses), params


async def _retrieve_and_prepare(
    co: cohere.AsyncClient,
    conn: Any,
    user_query: str,
    user_id: str | None = None,
    user_role: str = "user",
    top_k: int = 30,
    conversation_context: str = "",
    filenames: list[str] | None = None,
    newly_uploaded: list[str] | None = None,
) -> dict:
    """
    Shared retrieval phase (steps 1-7): embed, retrieve, rerank, dedup, build prompt.

    When ``filenames`` is a non-empty list the retrieval is restricted to only those
    documents — this is how the UI injects the current thread's uploaded file names
    so cross-device citations remain anchored to the same documents.  The scope
    clause is ALWAYS applied in addition to the filename filter so a user can
    never access a document they are not authorised to see.

    ``newly_uploaded`` carries filenames that were held in the UI's pending buffer
    and flushed atomically with this query.  They are injected as a dedicated
    [NEW UPLOAD] block directly into the prompt so the LLM knows that any pronoun
    like "this" or "explain this" refers to them.  This block survives query
    reformulation because it is added here, after reformulation has already run.

    Returns one of:
      {"status": "done",  "answer": str, "citations": []}                       — early exit (no docs)
      {"status": "error", "message": str}                                        — service error (embed fail)
      {"status": "ready", "prompt": str, "preamble": str, "deduplicated": list}  — normal flow
    """
    # 1. Embed the (Arabic-normalized) query
    print("🔍 [RAG Agent] Retrieving and reranking documents…")
    user_query = _normalize_arabic(user_query, for_query=True)
    query_vec = await get_embedding(co, user_query, input_type="search_query")
    if query_vec is None:
        # Embedding failed (Cohere down / missing key). This is a service error,
        # not an answer — surface it through the error channel so the client
        # shows its localized "service unavailable" card rather than rendering
        # the raw text as the assistant's reply.
        return {"status": "error", "message": "Unable to generate embedding for the query."}

    # 2. Retrieve expanded candidate pool from Oracle, scope-filtered.
    #
    # IMPORTANT: scope_clause is ALWAYS applied — the filename filter can only
    # NARROW rows already visible to this user, never bypass access control.
    #
    # When multiple filenames are provided (multi-document thread) we query each
    # file independently so every document is guaranteed representation in the
    # candidate pool.  A single global ORDER BY would bias the pool toward
    # whichever document is most similar to the query, silently dropping others.
    candidate_k = max(top_k * 5, 25)  # More generous pool: multiply by 5 or at least 25 chunks
    scope_sql, scope_params = _build_scope_clause(user_id, user_role)
    qvec = to_vector(query_vec)

    safe_filenames: list[str] = [str(f) for f in filenames] if filenames else []

    if len(safe_filenames) > 1:
        per_file_k = max(candidate_k // len(safe_filenames), top_k)
        all_rows: list = []
        seen_chunks: set = set()
        for fn in safe_filenames:
            file_rows = await fetchall(
                conn,
                f"""
                SELECT kbv.content, kbv.original_filename AS filename, kbv.page_number,
                       kbv.chunk_index, u.display_name AS uploaded_by_name,
                       kbv.created_at AS uploaded_at,
                       kbv.storage_path AS document_id, kbv.mime_type
                FROM knowledge_base_vectors kbv
                LEFT JOIN users u ON u.user_id = kbv.uploaded_by
                WHERE ({scope_sql})
                  AND kbv.embedding IS NOT NULL
                  AND kbv.original_filename = :fn_filter
                ORDER BY VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)
                FETCH FIRST :topk ROWS ONLY
                """,
                {**scope_params, "qvec": qvec, "topk": per_file_k, "fn_filter": fn},
            )
            for row in file_rows:
                key = (row["filename"], row["chunk_index"])
                if key not in seen_chunks:
                    seen_chunks.add(key)
                    all_rows.append(row)
        rows = all_rows

    elif len(safe_filenames) == 1:
        rows = await fetchall(
            conn,
            f"""
            SELECT kbv.content, kbv.original_filename AS filename, kbv.page_number,
                   kbv.chunk_index, u.display_name AS uploaded_by_name,
                   kbv.created_at AS uploaded_at,
                   kbv.storage_path AS document_id, kbv.mime_type
            FROM knowledge_base_vectors kbv
            LEFT JOIN users u ON u.user_id = kbv.uploaded_by
            WHERE ({scope_sql})
              AND kbv.embedding IS NOT NULL
              AND kbv.original_filename = :fn_filter
            ORDER BY VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)
            FETCH FIRST :topk ROWS ONLY
            """,
            {**scope_params, "qvec": qvec, "topk": candidate_k, "fn_filter": safe_filenames[0]},
        )

    else:
        rows = await fetchall(
            conn,
            f"""
            SELECT kbv.content, kbv.original_filename AS filename, kbv.page_number,
                   kbv.chunk_index, u.display_name AS uploaded_by_name,
                   kbv.created_at AS uploaded_at,
                   kbv.storage_path AS document_id, kbv.mime_type
            FROM knowledge_base_vectors kbv
            LEFT JOIN users u ON u.user_id = kbv.uploaded_by
            WHERE ({scope_sql})
              AND kbv.embedding IS NOT NULL
            ORDER BY VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)
            FETCH FIRST :topk ROWS ONLY
            """,
            {**scope_params, "qvec": qvec, "topk": candidate_k},
        )

    if not rows:
        return {"status": "done", "answer": "No relevant documents found for your query.", "citations": []}

    context_chunks = [row["content"] for row in rows]
    metadatas = [
        {
            "filename":         row["filename"],
            "page_number":      row["page_number"],
            "chunk_index":      row["chunk_index"],
            "uploaded_by_name": row.get("uploaded_by_name"),
            "uploaded_at":      row["uploaded_at"].isoformat() if row.get("uploaded_at") else None,
            "document_id":      row.get("document_id"),
            "mime_type":        row.get("mime_type"),
        }
        for row in rows
    ]

    # 3. Rerank candidates down to an effective top_k.
    # When multiple files are present we need at least one slot per file after
    # reranking, so we raise the effective ceiling accordingly.
    # For multi-document scenarios, ensure each file is well-represented.
    if len(safe_filenames) > 1:
        effective_top_k = max(top_k * 2, len(safe_filenames) * 3)  # More slots for multiple files
    else:
        effective_top_k = top_k * 2  # Even single documents might need multiple chunks on same page
    
    reranker_top_n = max(effective_top_k * 2, 15)  # Give reranker more to choose from
    context_chunks, metadatas = await rerank_chunks(
        co=co,
        query=user_query,
        chunks=context_chunks,
        metadatas=metadatas,
        top_n=reranker_top_n,
    )

    # 4. Build citations list in reranked order (best first)
    reranked_citations = [
        {
            "filename":         meta["filename"],
            "page_number":      meta["page_number"],
            "chunk_index":      meta["chunk_index"],
            "paragraph_text":   chunk,
            "uploaded_by_name": meta["uploaded_by_name"],
            "uploaded_at":      meta["uploaded_at"],
            "relevance_score":  meta.get("relevance_score"),
            "document_id":      meta.get("document_id"),
            "mime_type":        meta.get("mime_type"),
        }
        for chunk, meta in zip(context_chunks, metadatas)
    ]

    # 5. Deduplicate by (filename, chunk_index) AFTER reranking — first = highest relevance.
    # Using chunk_index instead of page_number allows multiple items on the same page
    # (e.g., bullet points) to all be included in the context, not just the best one.
    seen: set = set()
    deduplicated: list = []
    for c in reranked_citations:
        key = (c["filename"], c["chunk_index"])  # Dedupe at chunk level, not page level
        if key not in seen:
            seen.add(key)
            deduplicated.append(c)

    # 5b. Hard guarantee: when specific files were requested, every file MUST have
    # at least one chunk in the prompt regardless of reranker scores.  Prevents a
    # dominant document from crowding out the others entirely.
    if len(safe_filenames) > 1:
        represented = {c["filename"] for c in deduplicated}
        for fn in safe_filenames:
            if fn not in represented:
                fallback = next(
                    (row for row in rows if row.get("filename") == fn),
                    None,
                )
                if fallback:
                    deduplicated.append({
                        "filename":         fallback["filename"],
                        "page_number":      fallback["page_number"],
                        "chunk_index":      fallback["chunk_index"],
                        "paragraph_text":   fallback["content"],
                        "uploaded_by_name": fallback.get("uploaded_by_name"),
                        "uploaded_at":      fallback["uploaded_at"].isoformat() if fallback.get("uploaded_at") else None,
                        "relevance_score":  0.0,
                        "document_id":      fallback.get("document_id"),
                        "mime_type":        fallback.get("mime_type"),
                    })
                    logger.debug(
                        "Fallback chunk injected for under-represented file %r", fn
                    )

    # 5c. Round-robin interleave chunks from multiple files so every file gets
    # low [N] citation numbers.  Without this, the dominant file fills [1]-[N]
    # and the LLM tends to cite only those, ignoring the second file entirely.
    if len(safe_filenames) > 1:
        from itertools import zip_longest
        buckets: dict[str, list] = {fn: [] for fn in safe_filenames}
        extras: list = []
        for c in deduplicated:
            if c["filename"] in buckets:
                buckets[c["filename"]].append(c)
            else:
                extras.append(c)  # fallback chunks for files not in safe_filenames
        interleaved: list = []
        for group in zip_longest(*buckets.values()):
            interleaved.extend(x for x in group if x is not None)
        interleaved.extend(extras)
        deduplicated = interleaved

    # 6. Language-specific prompt instruction
    query_language = _detect_language(user_query)
    if query_language == "arabic":
        language_instruction = (
            "المستخدم يتحدث العربية. يجب أن يكون ردك كاملاً باللغة العربية، "
            "بغض النظر عن لغة الوثائق المصدر."
        )
    else:
        language_instruction = (
            "The user is writing in English. You MUST respond entirely in English, "
            "regardless of the language of the source documents."
        )

    # 7. Build numbered prompt context
    context_text = "\n\n".join(
        f"[{i+1}] {c['filename']}, Page {c['page_number']}:\n{c['paragraph_text']}"
        for i, c in enumerate(deduplicated)
    )

    # The prompt asks the model to name filenames explicitly, which is good for
    # verifiability — but with no closed list to work from it also named files
    # that were never retrieved for this turn (recalled from the conversation, or
    # simply plausible). Those names get no citation card, so the user reads a
    # claim they cannot check and the "N sources" count contradicts the prose
    # (BUG-C03). Stating the permitted set removes the ambiguity.
    retrieved_filenames = list(dict.fromkeys(c["filename"] for c in deduplicated))
    allowed_files_block = chr(10).join(f"  - {name}" for name in retrieved_filenames)

    memory_block = ""
    if conversation_context:
        memory_block = (
            "\n[CONVERSATION CONTEXT — use for continuity only, do not cite]\n"
            + conversation_context
            + "\n[END CONVERSATION CONTEXT]\n"
        )

    # Build the new-upload hint block — injected AFTER reformulation so it is
    # never stripped or altered by the intent classifier.
    new_upload_block = ""
    safe_new = [str(f) for f in newly_uploaded] if newly_uploaded else []
    if safe_new:
        names = ", ".join(f'"{n}"' for n in safe_new)
        doc_label = "these documents" if len(safe_new) > 1 else "this document"
        new_upload_block = (
            f"\n[NEW UPLOAD — {doc_label} was just attached: {names}. "
            f"Rule: unless the user's question explicitly names a different document, "
            f"answer based on {doc_label} only. The phrasing does not matter — "
            f"treat all references as pointing to {doc_label}.]\n"
        )

    preamble = (
        "أنت مساعد ذكي ومفيد متخصص في الإجابة على الأسئلة المتعلقة بالوثائق المقدمة. "
        "تتحدث بأسلوب طبيعي وودي كأنك زميل عمل مطلع وذكي — لست روبوتاً رسمياً. "
        "تجيب بشكل مباشر وواضح وموجز. إذا أخطأت أو صحح المستخدم معلومة، اعترف بذلك بشكل طبيعي ثم قدم الإجابة الصحيحة. "
        "إجاباتك مبنية فقط على الوثائق المقدمة — لا تستخدم معلومات خارجية أو افتراضات من خارج هذه الوثائق. "
        # Deliberately names no organisation. This is the LIVE system prompt, so a
        # stale brand here is not dead metadata — the model introduces itself with
        # it and will answer "who are you" as the previous organisation's
        # assistant (BUG-H16).
        "You are a smart, friendly assistant for questions about the provided documents. "
        "Speak naturally like a knowledgeable colleague, not a formal report generator. "
        "Your answers are grounded strictly in the provided documents only."
    )

    prompt = f"""الوثائق المرجعية (مرقمة):
{context_text}
{memory_block}{new_upload_block}
{language_instruction}

قواعد الاستشهاد بالمراجع:
- يوجد فقط {len(deduplicated)} وثيقة/وثائق، مرقمة من [1] إلى [{len(deduplicated)}].
- لا تستخدم أبداً رقماً أعلى من [{len(deduplicated)}].
- إذا كانت إجابتك مبنية على معرفتك العامة وليس على الوثائق المقدمة، لا تضع أي استشهاد [N] إطلاقاً.
- If your answer comes from general knowledge and not from the provided documents, do NOT place any [N] citation at all.
- استشهد بالمرجع داخل الجملة بشكل طبيعي، مثل: "بلغت الخدمات 45 خدمة [1]" — ولا تبدأ الجواب بـ"وفقًا للوثيقة".
- استشهد فقط بالوثائق التي استخدمتها فعلاً.
- إذا ذكرت مصدرًا، اذكر اسم الملف الفعلي صراحةً مثل "steps_to_file_a_lawsuite.pdf [1]" أو "Regulations-for-agriculture-KSA.pdf [2]". لا تستخدم كلمة "الوثيقة" أو "المستند" بشكل عام.
- لا تكرر نفس رقم المرجع أكثر من مرة في نفس الجملة.
- لا تضع الاستشهادات على العناوين — فقط على الجمل التي تحتوي معلومات.
- كل جملة تحتوي معلومة مستمدة من الوثائق يجب أن تتضمن استشهاداً [N] — لا تترك أي معلومة من الوثائق بدون مرجع.
- إذا لم تجد الإجابة في الوثائق المقدمة، قل فقط: "لا أملك معلومات كافية للإجابة على هذا السؤال من المحتوى المتاح حالياً. جرّب بدء محادثة جديدة للبحث في جميع الوثائق إذا كانت هذه الميزة متاحة، أو قم برفع الوثيقة المناسبة هنا من فضلك." ولا تضف أي معلومات إضافية.
- If the answer is not in the provided documents, say only: "I don't have enough information to answer this question from the currently available content. Try starting a new chat to search across all documents, if available, or upload the relevant document here please.." Do not add anything else.
- If you refer to a source, name its actual filename explicitly; do not write only "the document". Prefer wording like "steps_to_file_a_lawsuite.pdf [1]" or "Regulations-for-agriculture-KSA.pdf [2]".
- هذه هي أسماء الملفات الوحيدة المسموح بذكرها في إجابتك:
{allowed_files_block}
- لا تذكر أبداً اسم ملف غير موجود في هذه القائمة، حتى لو ورد في محادثة سابقة.
- The list above is the COMPLETE set of files available for this answer. Never name any other filename, even one mentioned earlier in the conversation — if it is not in that list it was not retrieved for this question and you have no evidence from it.
- إذا استخدمت معلومات من أكثر من وثيقة، يجب أن تظهر استشهادات [N] من كل وثيقة استخدمتها — لا تكتفِ بمرجع واحد فقط.
- If your answer draws on more than one document, [N] citations from EACH document you used MUST appear in your answer — do not cite only one document.
سؤال المستخدم:
{user_query}

الجواب:"""

    return {"status": "ready", "prompt": prompt, "preamble": preamble, "deduplicated": deduplicated}


def _postprocess_citations(answer: str, deduplicated: list) -> tuple[str, list]:
    """
    Steps 9-10: strip out-of-range markers, renumber by first appearance.
    Used by rag_query (non-streaming) where the full answer is available upfront.
    Returns (processed_answer, used_citations).
    """
    valid_range = set(range(1, len(deduplicated) + 1))
    found_numbers = set(int(n) for n in re.findall(r'\[(\d+)\]', answer))
    invalid_numbers = found_numbers - valid_range

    if invalid_numbers:
        logger.warning(
            "LLM cited out-of-range sources %s (only %d available) — stripping from answer",
            sorted(invalid_numbers),
            len(deduplicated),
        )
        for n in sorted(invalid_numbers, reverse=True):
            answer = re.sub(rf'\s*\[{n}\]', '', answer)

    seen_order: list[int] = []
    for m in re.finditer(r'\[(\d+)\]', answer):
        n = int(m.group(1))
        if n not in seen_order:
            seen_order.append(n)

    old_to_new = {old: new for new, old in enumerate(seen_order, start=1)}
    if old_to_new:
        answer = re.sub(
            r'\[(\d+)\]',
            lambda m: f'[{old_to_new[int(m.group(1))]}]' if int(m.group(1)) in old_to_new else m.group(0),
            answer,
        )

    used_citations = [
        deduplicated[old - 1]
        for old in seen_order
        if 0 <= old - 1 < len(deduplicated)
    ]

    if not used_citations and deduplicated:
        no_info_hints = (
            "not available in the provided documents",
            "لا تتوفر لديّ هذه المعلومات",
            "doesn't cover the topic",
            "لا تتناول الموضوع",
            "i don't have enough information to answer",
            "لا أملك معلومات كافية للإجابة",
        )
        lower = answer.lower()
        if not any(s.lower() in lower for s in no_info_hints):
            # Detect which files the LLM actually discussed by looking for their
            # literal filenames in the answer text.  This prevents citing files
            # that are in context but were never mentioned in the response.
            matched_files = {c["filename"] for c in deduplicated if c["filename"] in answer}
            if matched_files:
                seen_files: set = set()
                for c in deduplicated:
                    if c["filename"] in matched_files and c["filename"] not in seen_files:
                        seen_files.add(c["filename"])
                        used_citations.append(c)
            else:
                used_citations = [deduplicated[0]]

    return answer, used_citations





def _filter_used_citations(answer: str, deduplicated: list) -> list:
    """
    Streaming-safe citation filter: return only citations referenced in the answer,
    in their original index order. No renumbering — [N] in the streamed text maps
    to sources[N-1] in the returned list, which is the standard FE convention.

    Fallback: if the LLM answered from documents but omitted all [N] markers,
    return the full deduplicated set rather than an empty list so citation cards
    still appear. The fallback is suppressed for 'no information' responses.
    """
    used_indices: set[int] = set()
    for m in re.finditer(r'\[(\d+)\]', answer):
        n = int(m.group(1))
        if 1 <= n <= len(deduplicated):
            used_indices.add(n)
    if not used_indices and deduplicated:
        no_info_hints = (
            "not available in the provided documents",
            "لا تتوفر لديّ هذه المعلومات",
            "doesn't cover the topic",
            "لا تتناول الموضوع",
            "i don't have enough information to answer",
            "لا أملك معلومات كافية للإجابة",
        )
        lower = answer.lower()
        if not any(s.lower() in lower for s in no_info_hints):
            # Detect which files the LLM actually discussed by looking for their
            # literal filenames in the answer text.  This prevents citing files
            # that are in context but were never mentioned in the response.
            matched_files = {c["filename"] for c in deduplicated if c["filename"] in answer}
            if matched_files:
                seen_files: set = set()
                result: list = []
                for c in deduplicated:
                    if c["filename"] in matched_files and c["filename"] not in seen_files:
                        seen_files.add(c["filename"])
                        result.append(c)
                return result
            else:
                return [deduplicated[0]]

    return [deduplicated[n - 1] for n in sorted(used_indices)]


async def rag_query(
    co: cohere.AsyncClient,
    conn: Any,
    user_query: str,
    user_id: str | None = None,
    user_role: str = "user",
    top_k: int = 35,
    conversation_context: str = "",
    filenames: list[str] | None = None,
    newly_uploaded: list[str] | None = None,
) -> dict:
    """
    RAG query pipeline with expanded retrieval, reranking, and language detection.
    Returns {"answer": str, "citations": [...]}.
    """
    prep = await _retrieve_and_prepare(co, conn, user_query, user_id, user_role, top_k, conversation_context, filenames, newly_uploaded)
    if prep["status"] == "error":
        # Non-streaming callers have no error channel — raise so the caller's
        # try/except surfaces it the same way a generation failure would.
        raise RuntimeError(prep["message"])
    if prep["status"] == "done":
        return {"answer": prep["answer"], "citations": prep["citations"]}

    print("🤖 [RAG Agent] Generating answer…")
    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    try:
        response = await co.chat(
            message=prep["prompt"],
            model=model,
            preamble=prep["preamble"],
            temperature=0.0,
        )
        answer = response.text
    except Exception as exc:
        logger.error("Cohere chat error: %s", exc)
        return {"answer": _friendly_error(exc), "citations": []}

    answer, citations = _postprocess_citations(answer, prep["deduplicated"])
    return {"answer": answer, "citations": citations}


async def rag_query_stream(
    co: cohere.AsyncClient,
    conn: Any,
    user_query: str,
    user_id: str | None = None,
    user_role: str = "user",
    top_k: int = 35,
    conversation_context: str = "",
    filenames: list[str] | None = None,
    newly_uploaded: list[str] | None = None,
):
    """
    Streaming RAG pipeline. Yields typed dicts consumed by service.query_stream:
      {"type": "token",  "text": str}           — one Cohere token
      {"type": "error",  "message": str}         — generation error (terminal)
      {"type": "done",   "answer": str,
                         "citations": list}      — final event (always last)

    Citation note: the streamed text keeps Cohere's original [N] numbering.
    [N] → sources[N-1] in the citations list (same 1-based index convention as
    the non-streaming endpoint after renumbering). No renumbering is applied
    because the text has already been streamed to the client before post-processing.
    """
    prep = await _retrieve_and_prepare(co, conn, user_query, user_id, user_role, top_k, conversation_context, filenames, newly_uploaded)
    if prep["status"] == "error":
        yield {"type": "error", "message": prep["message"]}
        return
    if prep["status"] == "done":
        yield {"type": "done", "answer": prep["answer"], "citations": prep["citations"]}
        return

    print("🤖 [RAG Agent] Generating answer…")
    model = os.environ.get("COHERE_MODEL", "command-a-03-2025")
    full_text = ""

    try:
        async for event in co.chat_stream(
            message=prep["prompt"],
            model=model,
            preamble=prep["preamble"],
            temperature=0.0,
        ):
            if event.event_type == "text-generation":
                full_text += event.text
                yield {"type": "token", "text": event.text}
    except Exception as exc:
        logger.error("Cohere chat_stream error: %s", exc)
        # payment_required / rate_limit already carry their own guidance. Anything
        # else that fails HERE failed while generating, which is actionable advice
        # the user can follow ("try a simpler question") — quite different from a
        # retrieval outage. Collapsing both into "service_error" is what made
        # every query-side failure read identically (BUG-C07).
        detail = _friendly_error(exc)
        if detail == "service_error":
            detail = "generation_failed"
        yield {"type": "error", "message": detail}
        return

    citations = _filter_used_citations(full_text, prep["deduplicated"])
    yield {"type": "done", "answer": full_text, "citations": citations}