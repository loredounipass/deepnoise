"""
Language registry for AI ASR transcription.

Maps ISO-639-1 codes to display names and provides pair/swap helpers. This is
a transcription-only application: the active language simply tells Whisper
which language to expect in the audio. No translation is ever performed.

The registry is intentionally small (English + Spanish, matching the UI) but
structured so additional languages can be added without touching callers.
"""

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class Language:
    """A transcription language: an ISO-639-1 code and its display name."""

    code: str  # sent to the Whisper `language` query parameter
    name: str  # human-readable label used by the UI buttons


ENGLISH = Language(code="en", name="English")
SPANISH = Language(code="es", name="Spanish")

SUPPORTED_LANGUAGES: Dict[str, Language] = {
    ENGLISH.code: ENGLISH,
    SPANISH.code: SPANISH,
}

DEFAULT_LANGUAGE_CODE = SPANISH.code


def get_language(code: str) -> Language:
    """Returns the :class:`Language` for ``code``, falling back to Spanish."""
    normalized = (code or "").strip().lower()
    return SUPPORTED_LANGUAGES.get(normalized, SPANISH)


def language_name(code: str) -> str:
    """Returns the display name for a language code."""
    return get_language(code).name


def is_supported(code: str) -> bool:
    """Returns True when ``code`` maps to a known transcription language."""
    return (code or "").strip().lower() in SUPPORTED_LANGUAGES


def swap_pair(source: str, target: str) -> Tuple[str, str]:
    """Exchanges a ``(source, target)`` language pair."""
    return get_language(target).code, get_language(source).code