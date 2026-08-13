const MSGS = {
  payment:    { ar: 'انتهت صلاحية مفتاح الخدمة. يرجى التواصل مع مدير النظام.', en: 'The AI service key has expired. Please contact the system administrator.' },
  rateLimit:  { ar: 'الخدمة مشغولة مؤقتاً. يرجى المحاولة مرة أخرى.', en: 'The service is temporarily busy. Please try again in a moment.' },
  embedding:  { ar: 'تعذّر معالجة طلبك. يرجى المحاولة مرة أخرى.', en: 'Unable to process your request. Please try again.' },
  notAllowed: { ar: 'غير مسموح بهذه العملية.', en: 'This operation is not permitted.' },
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
  if (m.includes('not allowed') || m.includes('not_allowed'))
    return MSGS.notAllowed[l]
  return MSGS.generic[l]
}
