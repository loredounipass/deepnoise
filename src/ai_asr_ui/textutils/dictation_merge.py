"""
Stable dictation text merging for the AI ASR transcript.

Port of the AI-translator ``mergeSharedOverlap`` helper. Successive ASR chunks
are appended to the transcript; because each chunk is transcribed independently,
a word can be repeated across a chunk boundary. This merges the new chunk with
the existing text, dropping a WHOLE-WORD overlap so words are not duplicated,
while coincidental single-letter matches still join with a space (the ES<->EN
word-gluing edge case: "...me parece" + "excelente" sharing the "e" must stay
"me parece excelente", not become "parecexcelente").

Pure and side-effect-free: no UI, no I/O - unit-testable in isolation.
"""

import re

# A character belongs to a word (letter/digit, incl. ES/FR/DE/IT/TR accents).
# Mirrors the reference regex used to tell whole-word overlaps from letter
# coincidences.
_WORD_CHAR_RE = re.compile(
    r"[a-z0-9\u00e1\u00e9\u00ed\u00f3\u00fa\u00f1\u00fc\u00e7\u00e0\u00e2\u00e4"
    r"\u00e8\u00ea\u00eb\u00ee\u00ef\u00f4\u0153\u00f9\u00fb\u00fd\u00ff\u00df]",
    re.IGNORECASE,
)


def _is_word_char(ch: str) -> bool:
    return bool(_WORD_CHAR_RE.match(ch)) if ch else False


def merge_shared_overlap(a: str, b: str) -> str:
    """Longest whole-word overlap between the tail of ``a`` and the head of ``b``.

    Returns ``a`` with the duplicated overlap of ``b`` removed; when there is no
    whole-word overlap the two are joined with a single space.
    """
    if not a:
        return b
    if not b:
        return a
    max_k = min(len(a), len(b))
    for k in range(max_k, 0, -1):
        if not a.endswith(b[:k]):
            continue
        starts_at_word_boundary = k == len(a) or not _is_word_char(a[len(a) - k - 1])
        ends_at_word_boundary = k == len(b) or not _is_word_char(b[k])
        if starts_at_word_boundary and ends_at_word_boundary:
            return a if k == len(b) else a + b[k:]
    return a + " " + b