"""
AI ASR Service Configuration.

Centralizes the Whisper ASR webservice endpoint, request parameters and audio
capture defaults for the AI ASR window. Pure configuration module: it holds no
UI code and triggers no network side effects at import time.

The service base URL can be overridden with the ``DEEPNOISE_ASR_URL``
environment variable without touching source code.
"""

import os
from dataclasses import dataclass


# Default GitHub Codespaces forwarded endpoint for the Whisper ASR webservice.
DEFAULT_ASR_BASE_URL = "https://refactored-broccoli-pj57rx95gv5xh7xq7-9000.app.github.dev"


@dataclass(frozen=True)
class AsrServiceConfig:
    """Immutable configuration consumed by the transport and service layers."""

    # --- Transport / Whisper webservice ---
    base_url: str = DEFAULT_ASR_BASE_URL
    asr_path: str = "/asr"
    # Transcription only. The webservice also supports "translate" but this
    # application deliberately never translates.
    task: str = "transcribe"
    output_format: str = "txt"          # plain-text transcript body
    request_timeout_s: float = 180.0    # generous: long clips on CPU can be slow
    vad_filter: bool = False
    word_timestamps: bool = False
    encode: bool = True                 # let the service decode the uploaded file

    # --- Audio capture (Whisper-native format) ---
    sample_rate_hz: int = 16_000
    channels: int = 1
    sample_width_bytes: int = 2         # 16-bit PCM
    max_recording_seconds: float = 300.0

    # --- UI transcript buffer ---
    max_transcript_chars: int = 8000

    @classmethod
    def from_env(cls) -> "AsrServiceConfig":
        """Builds a config, honoring the ``DEEPNOISE_ASR_URL`` override."""
        base_url = os.environ.get("DEEPNOISE_ASR_URL", "").strip()
        if base_url:
            return cls(base_url=base_url.rstrip("/"))
        return cls()


DEFAULT_ASR_CONFIG = AsrServiceConfig.from_env()