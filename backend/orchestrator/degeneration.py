"""Detects replies that completed successfully but carry no usable content.

Cohere occasionally degenerates mid-generation and emits a long run of repeated
filler — an observed case returned 789 characters of "the this the this the This
the this…" to an Arabic question: zero Arabic, zero meaning, streamed to
completion and rendered as an ordinary assistant bubble (BUG-U03). Nothing in the
pipeline noticed, because from the transport's point of view the turn succeeded.

Two independent signals, both deliberately conservative — a false positive costs
the user a real answer, so every threshold here sits far away from anything
ordinary prose produces:

  * `is_degenerate`  — the text is long but lexically almost empty.
  * `is_wrong_language` — an Arabic question came back with no Arabic at all.
"""

from __future__ import annotations

import re

# Arabic block, including the supplement and extended ranges.
_ARABIC_RE = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]')
_WORD_RE = re.compile(r'\w+', re.UNICODE)

# Below this length a low unique-word ratio is normal ("yes yes yes", a short
# list, a table of repeated labels), so the check does not apply at all.
_MIN_WORDS_FOR_REPETITION = 40

# Ordinary prose runs 0.45–0.80 unique. Even a heavily repetitive list stays
# above 0.25. 0.15 only fires on genuine degeneration.
_MAX_UNIQUE_RATIO = 0.15

# A single word taking over the text is the other shape degeneration takes.
_MAX_SINGLE_WORD_SHARE = 0.35

# An Arabic reply is only expected when the question was substantially Arabic.
_MIN_ARABIC_SHARE_IN_QUERY = 0.30
_MIN_REPLY_CHARS_FOR_LANGUAGE_CHECK = 40


def _arabic_share(text: str) -> float:
    """Fraction of the text's letters that are Arabic. 0.0 for empty input."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if _ARABIC_RE.match(c)) / len(letters)


def is_degenerate(text: str) -> bool:
    """True when the reply is long enough to judge and lexically near-empty."""
    words = [w.lower() for w in _WORD_RE.findall(text or "")]
    if len(words) < _MIN_WORDS_FOR_REPETITION:
        return False

    if len(set(words)) / len(words) <= _MAX_UNIQUE_RATIO:
        return True

    # One token dominating the whole reply, even when the tail happens to be
    # varied enough to keep the ratio up.
    top = max(words.count(w) for w in set(words))
    return top / len(words) >= _MAX_SINGLE_WORD_SHARE


def is_wrong_language(query: str, reply: str) -> bool:
    """True when a substantially Arabic question came back with no Arabic at all.

    Only the Arabic direction is checked. An Arabic user asking for English
    output is a real (if uncommon) request, so the reply must contain *zero*
    Arabic characters before this fires — a code-switched reply passes.
    """
    if len(reply or "") < _MIN_REPLY_CHARS_FOR_LANGUAGE_CHECK:
        return False
    if _arabic_share(query or "") < _MIN_ARABIC_SHARE_IN_QUERY:
        return False
    return not _ARABIC_RE.search(reply or "")


def rejection_reason(query: str, reply: str) -> str | None:
    """Return a short marker for why the reply is unusable, or None if it is fine."""
    if is_degenerate(reply):
        return "degenerate"
    if is_wrong_language(query, reply):
        return "wrong_language"
    return None
