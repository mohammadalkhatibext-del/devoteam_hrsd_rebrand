const MSGS = {
  payment:    { ar: 'انتهت صلاحية مفتاح الخدمة. يرجى التواصل مع مدير النظام.', en: 'The AI service key has expired. Please contact the system administrator.' },
  rateLimit:  { ar: 'تم بلوغ حد استخدام خدمة الذكاء الاصطناعي. يرجى المحاولة خلال دقيقتين.', en: 'AI service limit reached. Please try again in a couple of minutes.' },
  // Retrieval succeeded but the model could not produce an answer. The useful
  // advice is to simplify the question, not to wait for a service to recover.
  generation: { ar: 'تعذّر توليد إجابة. جرّب طرح سؤال أبسط أو أكثر تحديداً.', en: 'Could not generate an answer. Try a simpler or more specific question.' },
  // The document store itself is unreachable — nothing the user can rephrase.
  retrieval:  { ar: 'خدمة المستندات غير متاحة حالياً. يرجى المحاولة بعد قليل.', en: 'The document service is unavailable. Please try again shortly.' },
  embedding:  { ar: 'تعذّر معالجة طلبك. يرجى المحاولة مرة أخرى.', en: 'Unable to process your request. Please try again.' },
  notAllowed: { ar: 'غير مسموح بهذه العملية.', en: 'This operation is not permitted.' },
  // The stream opened but closed without a complete reply — usually a body the
  // SSE reader could not parse. Distinct from a service outage: retrying or
  // rephrasing is the useful advice, not "the service is down".
  malformed:  { ar: 'تعذّرت معالجة الرد. يرجى إعادة صياغة رسالتك والمحاولة مرة أخرى.', en: 'Could not process response. Please rephrase.' },
  timeout:    { ar: 'انتهت مهلة الطلب. يرجى المحاولة مرة أخرى.', en: 'The request timed out. Please try again.' },
  generic:    { ar: 'حدث خطأ في الخدمة. يرجى المحاولة مرة أخرى.', en: 'A service error occurred. Please try again.' },
}

export function localizeError(msg, isArabic) {
  const m = (msg || '').toLowerCase()
  const l = isArabic ? 'ar' : 'en'
  if (m.includes('payment') || m.includes('billing') || m.includes('dashboard.cohere'))
    return MSGS.payment[l]
  if (m.includes('rate_limit') || m.includes('rate limit') || m.includes('trial key'))
    return MSGS.rateLimit[l]
  if (m.includes('embed'))
    return MSGS.embedding[l]
  // Markers from backend/rag_assistant/rag/rag_pipeline.py.
  if (m.includes('generation_failed'))
    return MSGS.generation[l]
  if (m.includes('retrieval_unavailable') || m.includes('vector store') || m.includes('service_error'))
    return MSGS.retrieval[l]
  if (m.includes('not allowed') || m.includes('not_allowed'))
    return MSGS.notAllowed[l]
  // Canonical markers emitted by the SSE reader in services/api.js.
  if (m.includes('malformed') || m.includes('incomplete response'))
    return MSGS.malformed[l]
  if (m.includes('timed out') || m.includes('timeout'))
    return MSGS.timeout[l]
  return MSGS.generic[l]
}
