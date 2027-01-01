"""
Output-side guards against Whisper hallucinations and repetition loops.

Whisper (especially on short independently-transcribed streaming chunks or
chunks that contain music/noise) can emit:

* stock end-card phrases such as "¡Suscríbete al canal!" / "Thanks for
  watching!" even when nobody spoke them;
* decoder repetition loops such as "easy age, easy age, easy age…";
* non-speech annotations such as "[Music]" / "♪".

Those artifacts are harmful in a live dictation stream: they accumulate in the
transcript and look like repeated/garbled words.  This module cleans them at
the transcript level:

* exact word/phrase repetition loops are collapsed to one copy (while short
  natural repeats like "no, no" are preserved);
* transcripts that consist solely of known stock hallucinations or non-speech
  annotations are dropped;
* consecutive identical short outputs across chunks are capped, since a
  looping decoder repeats the same phrase chunk after chunk.

Pure text processing: no audio, I/O, UI or transport dependencies.
"""

import unicodedata
from typing import Dict, List, Optional, Sequence, Set, Tuple


_STOCK_PHRASES: Tuple[str, ...] = (
    "thank you for watching",
    "thanks for watching",
    "thank you so much for watching",
    "thanks so much for watching",
    "thank you for watching and see you next time",
    "please subscribe",
    "please subscribe to my channel",
    "subscribe to my channel",
    "subscribe to my channel and hit the bell",
    "like and subscribe",
    "like comment and subscribe",
    "don t forget to like and subscribe",
    "see you in the next video",
    "see you next time",
    "subtitles by the amara org community",
    "subtitles by amara org",
    "transcribed by amara org",
    "captions by amara org",
    "amara org",
    "www amara org",
    "suscribete al canal",
    "suscribete a mi canal",
    "no olvides suscribirte al canal",
    "no olvides suscribirte",
    "dale like y suscribete",
    "dale like y suscribete al canal",
    "gracias por ver el video",
    "gracias por ver este video",
    "gracias por ver el video y suscribete",
    "gracias por mirar",
    "hasta la proxima",
    "nos vemos en el proximo video",
    "subtitulos realizados por la comunidad de amara org",
    "subtitulos por la comunidad de amara org",
    "subtitulos hechos por la comunidad de amara org",
    "transcrito por amara org",
    "merci d avoir regarde cette video",
    "abonnez vous a la chaine",
    "sous titres realises par la communaute amara org",
    "danke fur das zuschauen",
    "abonniere meinen kanal",
    "untertitel der amara org community",
    "obrigado por assistir",
    "inscreva se no canal",
    "legendas pela comunidade amara org",
    "grazie per aver guardato",
    "iscriviti al canale",
)

_ANNOTATION_WORDS: Set[str] = {
    "music",
    "musica",
    "applause",
    "aplausos",
    "laughter",
    "risas",
    "silence",
    "silencio",
    "inaudible",
    "blank audio",
    "no audio",
    "sound effect",
    "background noise",
}


# STRIPS ACCENT MARKS FROM TEXT (NFKD NORMALIZATION).
def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# LOWERCASE, ACCENT-FOLDED, PUNCTUATION-FREE SINGLE-SPACED TEXT.
def _normalize(text: str) -> str:
    ascii_like = _strip_accents(text).lower()
    chars = [ch if ch.isalnum() else " " for ch in ascii_like]
    return " ".join("".join(chars).split())


# NORMALIZES A TOKEN AND REMOVES SEPARATOR SPACES.
def _normalize_token(token: str) -> str:
    normalized = _normalize(token)
    return normalized.replace(" ", "")


# RETURNS THE STOCK PHRASES AS TOKEN TUPLES.
def _phrase_token_tuples() -> List[Tuple[str, ...]]:
    return [tuple(_normalize(p).split()) for p in _STOCK_PHRASES]


_STOCK_TOKEN_PHRASES: List[Tuple[str, ...]] = _phrase_token_tuples()
_STOCK_TOKEN_SET: Set[Tuple[str, ...]] = set(_STOCK_TOKEN_PHRASES)
_MAX_STOCK_TOKENS = max((len(p) for p in _STOCK_TOKEN_PHRASES), default=1)


# RETURNS TRUE WHEN ALL TOKENS CAN BE COVERED BY KNOWN STOCK PHRASES.
def _is_stock_sequence(tokens: Sequence[str]) -> bool:
    if not tokens:
        return False
    n = len(tokens)
    reachable: Dict[int, bool] = {0: True}
    for i in range(n):
        if not reachable.get(i):
            continue
        for length in range(2, min(_MAX_STOCK_TOKENS, n - i) + 1):
            if tuple(tokens[i:i + length]) in _STOCK_TOKEN_SET:
                reachable[i + length] = True
                if i + length == n:
                    return True
    return False


# RETURNS TRUE WHEN TEXT IS A NON-SPEECH ANNOTATION (E.G. [MUSIC]).
def _is_non_speech_annotation(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if not any(ch.isalnum() for ch in stripped) and any(
        ch in stripped for ch in "♪♫♬"
    ):
        return True
    normalized = _normalize(stripped)
    if not normalized:
        return True
    if normalized in _ANNOTATION_WORDS:
        if (
            stripped.startswith(("[", "(", "（", "【"))
            or stripped.endswith(("]", ")", "）", "】"))
            or "♪" in stripped
            or "♫" in stripped
        ):
            return True
    words = normalized.split()
    return bool(
        words
        and len(words) <= 3
        and normalized in _ANNOTATION_WORDS
        and any(ch in stripped for ch in "[](){}♪♫")
    )


# COLLAPSES CONSECUTIVE REPEATED WORD PHRASES IN A DECODER LOOP.
def _collapse_repetition_loops(text: str) -> str:
    tokens = text.split()
    if len(tokens) < 2:
        return text.strip()
    norms = [_normalize_token(t) for t in tokens]
    n = len(tokens)
    out: List[str] = []
    i = 0
    while i < n:
        if not norms[i]:
            out.append(tokens[i])
            i += 1
            continue
        best: Optional[Tuple[int, int, int]] = None
        max_period = min(8, (n - i) // 2)
        for period in range(1, max_period + 1):
            block = norms[i:i + period]
            if any(not norm for norm in block):
                continue
            repeats = 1
            while i + (repeats + 1) * period <= n:
                candidate = norms[
                    i + repeats * period:i + (repeats + 1) * period
                ]
                if candidate != block:
                    break
                repeats += 1
            if repeats < 2:
                continue
            run_len = period * repeats
            collapse = False
            if period == 1:
                collapse = repeats >= 4
            elif repeats >= 3:
                collapse = True
            else:
                collapse = run_len * 4 >= n * 3
            if collapse and (best is None or run_len > best[0]):
                best = (run_len, period, repeats)
        if best is not None:
            run_len, period, _repeats = best
            out.extend(tokens[i:i + period])
            i += run_len
        else:
            out.append(tokens[i])
            i += 1
    return " ".join(out).strip()


# REMOVES/COLLAPSES KNOWN WHISPER HALLUCINATION ARTIFACTS FROM TEXT.
def sanitize_transcript_text(text: str) -> str:
    if not text:
        return ""
    raw = str(text).strip()
    if not raw:
        return ""
    if _is_non_speech_annotation(raw):
        return ""
    cleaned = _collapse_repetition_loops(raw)
    if not cleaned:
        return ""
    if _is_non_speech_annotation(cleaned):
        return ""
    tokens = _normalize(cleaned).split()
    if not tokens:
        return ""
    if _is_stock_sequence(tokens):
        return ""
    return cleaned


class StreamTranscriptSanitizer:
    """Stateful per-session guard against cross-chunk decoder loops.

    Stock hallucinations are dropped by :func:`sanitize_transcript_text` on
    every chunk.  For other text, an identical short output arriving chunk
    after chunk (for example "easy age" repeating at every heartbeat) is
    emitted at most ``max_identical_repeats`` times in a row, which preserves a
    natural doubled "no / no" while stopping an endless loop.
    """

    # INITIALIZE THE SANITIZER WITH A MAXIMUM IDENTICAL-REPEAT COUNT.
    def __init__(self, max_identical_repeats: int = 2):
        self._max_identical = max(1, int(max_identical_repeats))
        self._last_norm = ""
        self._same_count = 0


    # RESETS THE SANITIZER STATE.
    def reset(self) -> None:
        self._last_norm = ""
        self._same_count = 0


    # CLEANS TEXT AND SUPPRESSES EXCESSIVE IDENTICAL REPEATS.
    def clean(self, text: str) -> str:
        cleaned = sanitize_transcript_text(text)
        if not cleaned:
            return ""
        normalized = _normalize(cleaned)
        if not normalized:
            return ""
        if normalized == self._last_norm:
            self._same_count += 1
            if self._same_count > self._max_identical:
                return ""
        else:
            self._last_norm = normalized
            self._same_count = 1
        return cleaned