"""
AI ASR Service Configuration.

Centralizes the Whisper ASR webservice endpoint, request parameters, streaming
(segmentation / backpressure) settings and audio capture defaults for the AI ASR
window. Pure configuration module: it holds no UI code and triggers no network
side effects at import time.

The service base URL can be overridden with the ``DEEPNOISE_ASR_URL`` environment
variable without touching source code. The WebSocket streaming URL is derived
from ``base_url`` (https -> wss) plus ``stream_path``.
"""

import os
from dataclasses import dataclass


DEFAULT_ASR_BASE_URL = "https://fuzzy-zebra-wrqv7wxq9p5p3xp9-9000.app.github.dev"


@dataclass(frozen=True)
class AsrServiceConfig:
    """Immutable configuration consumed by the transport and service layers."""

    base_url: str = DEFAULT_ASR_BASE_URL
    asr_path: str = "/asr"
    task: str = "transcribe"
    output_format: str = "txt"
    request_timeout_s: float = 180.0
    request_min_timeout_s: float = 60.0
    request_latency_safety: float = 2.5
    request_per_second_allowance: float = 2.0
    request_grace_s: float = 15.0
    request_latency_alpha: float = 0.3
    vad_filter: bool = False
    word_timestamps: bool = False
    encode: bool = True

    retry_base_delay_s: float = 1.0
    retry_max_delay_s: float = 15.0
    retry_max_amplification: float = 4.0
    batch_chunk_retries: int = 2
    asr_max_audio_seconds: float = 28.0

    stream_enabled: bool = True
    # "ws" streams utterances over the WebSocket /stream endpoint (the
    # transport adapts to backend speed via RTF-learned chunk intervals);
    # "http" falls back to parallel /asr chunk uploads.
    stream_transport: str = "ws"
    stream_http_max_workers: int = 4
    stream_batch_max_seconds: float = 24.0
    stream_chunk_retries: int = 2
    stream_path: str = "/stream"
    stream_chunk_interval_s: float = 10.0
    stream_silence_ms: float = 1000.0
    stream_chunk_min_seconds: float = 0.1
    stream_max_queue_chunks: int = 2         # WS-only: max chunks kept in flight per session
    # --- WebSocket → HTTP failover (ws primary, http backup, auto-recovery) ---
    stream_failover_dead_s: float = 20.0     # WS link down this long → fail over to HTTP
    stream_failover_recover_stable_s: float = 5.0  # WS must stay up this long → switch back
    stream_failover_probe_s: float = 12.0    # background WS reconnect-probe interval while on backup
    stream_ws_retry_after_s: float = 30.0    # skip the WS attempt at the next recording for this long after a failure
    stream_connect_timeout_s: float = 10.0
    stream_finalize_timeout_s: float = 900.0
    stream_slow_latency_s: float = 30.0
    stream_breaker_failure_threshold: int = 5
    stream_breaker_cooldown_s: float = 5.0

    sample_rate_hz: int = 16_000
    channels: int = 1
    sample_width_bytes: int = 2
    max_recording_seconds: float = 300.0
    capture_system_audio: bool = True
    echo_suppression: bool = True

    max_transcript_chars: int = 8000
    max_history_items: int = 50

    # RETURNS THE ABSOLUTE WSS:// URL OF THE /STREAM ENDPOINT, DERIVED FROM BASE_URL.
    @property
    def ws_url(self) -> str:
        base = self.base_url.rstrip("/")
        if base.startswith("https://"):
            base = "wss://" + base[len("https://"):]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://"):]
        return base + "/" + self.stream_path.lstrip("/")

    # BUILDS A CONFIG, HONORING THE DEEPNOISE_ASR_URL OVERRIDE.
    @classmethod
    def from_env(cls) -> "AsrServiceConfig":
        base_url = os.environ.get("DEEPNOISE_ASR_URL", "").strip()
        if base_url:
            return cls(base_url=base_url.rstrip("/"))
        return cls()


DEFAULT_ASR_CONFIG = AsrServiceConfig.from_env()