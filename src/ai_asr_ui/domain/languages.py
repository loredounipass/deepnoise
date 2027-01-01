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

    code: str
    name: str


ENGLISH = Language(code="en", name="English")
SPANISH = Language(code="es", name="Spanish")

SUPPORTED_LANGUAGES: Dict[str, Language] = {
    ENGLISH.code: ENGLISH,
    SPANISH.code: SPANISH,
}

DEFAULT_LANGUAGE_CODE = SPANISH.code


# RETURNS THE LANGUAGE FOR A CODE, FALLING BACK TO SPANISH.
def get_language(code: str) -> Language:
    normalized = (code or "").strip().lower()
    return SUPPORTED_LANGUAGES.get(normalized, SPANISH)


# RETURNS THE DISPLAY NAME FOR A LANGUAGE CODE.
def language_name(code: str) -> str:
    return get_language(code).name


# RETURNS TRUE WHEN THE CODE MAPS TO A KNOWN TRANSCRIPTION LANGUAGE.
def is_supported(code: str) -> bool:
    return (code or "").strip().lower() in SUPPORTED_LANGUAGES


# EXCHANGES A (SOURCE, TARGET) LANGUAGE PAIR.
def swap_pair(source: str, target: str) -> Tuple[str, str]:
    return get_language(target).code, get_language(source).code