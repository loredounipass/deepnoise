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


# Default GitHub Codespaces forwarded endpoint for the Whisper ASR webservice.
DEFAULT_ASR_BASE_URL = "https://redesigned-capybara-jjpr5x9p4xpg2q9pq-9000.app.github.dev"


@dataclass(frozen=True)
class AsrServiceConfig:
    """Immutable configuration consumed by the transport and service layers."""

    # --- Transport / Whisper webservice (HTTP batch fallback) ---
    base_url: str = DEFAULT_ASR_BASE_URL
    asr_path: str = "/asr"
    # Transcription only. The webservice also supports "translate" but this
    # application deliberately never translates.
    task: str = "transcribe"
    output_format: str = "txt"          # plain-text transcript body
    # ``request_timeout_s`` is the CEILING of the adaptive per-request timeout.
    # The effective timeout adapts per request from the observed server latency
    # (EWMA) and the audio length, floored at ``request_min_timeout_s`` and
    # clamped to this ceiling (see transport/adaptive.LatencyTracker).
    request_timeout_s: float = 180.0    # adaptive-timeout ceiling
    # Cold-start floor. The backend's fixed per-request overhead is ~20 s even
    # for tiny clips, and a Codespaces box can be slower while cold, so the
    # first (history-less) request gets a generous 60 s. Should a request still
    # exceed it, the timeout is recorded as a censored lower bound and the retry
    # automatically receives a larger adaptive deadline.
    request_min_timeout_s: float = 60.0
    request_latency_safety: float = 2.5  # multiplier on the observed-latency EWMA
    request_per_second_allowance: float = 2.0  # extra seconds per second of audio
    request_grace_s: float = 15.0       # fixed head-room added to every request
    request_latency_alpha: float = 0.3  # EWMA smoothing factor for latency samples
    vad_filter: bool = False
    word_timestamps: bool = False
    encode: bool = True                 # let the service decode the uploaded file

    # --- Adaptive retry backoff (streaming chunks and batch uploads) ---
    retry_base_delay_s: float = 1.0     # first-retry base delay (doubles per attempt)
    retry_max_delay_s: float = 15.0     # cap for a single backoff delay
    retry_max_amplification: float = 4.0  # overload amplification ceiling
    batch_chunk_retries: int = 2        # retries for transient failures on batch /asr
    # Hard cap on the audio length of one uploaded batch; a single oversized
    # chunk is split on sample boundaries so Whisper's ~30 s window is never
    # exceeded (the segmenter normally keeps chunks ~2 s).
    asr_max_audio_seconds: float = 28.0

    # --- Streaming segmentation & transport ---
    # Live auto-send, tuned to mirror the AI-translator AI-STT pipeline
    # (useAiSpeechToText.ts): a chunk of strictly-new audio is sent every
    # chunk-interval heartbeat (2 s — AI-translator CHUNK_SEND_INTERVAL_MS) OR
    # earlier when the voice gate sees ~1 s of silence (AI-translator
    # VOICE_END_SILENT_BLOCKS=4 x ~256 ms blocks); fragments below ~0.1 s
    # (MIN_CHUNK_SAMPLES=1600) are skipped as noise.
    # ``stream_transport="http"`` dispatches utterance-sized WAV chunks to
    # ``POST /asr`` in parallel across server workers (preserving spoken order)
    # and avoids the sequential WebSocket ``/stream`` keepalive timeout (~40s)
    # when CPU inference takes ~22-26s per chunk. Set ``"ws"`` for GPU backends.
    stream_enabled: bool = True
    stream_transport: str = "http"
    stream_http_max_workers: int = 4         # parallel /asr requests (server supports >=3)
    stream_batch_max_seconds: float = 24.0   # coalesce backlog under load (< Whisper 30 s window)
    stream_chunk_retries: int = 2            # retries for transient network/5xx failures
    stream_path: str = "/stream"
    # Heartbeat: send a chunk of strictly-new audio every N seconds of
    # continuous speech. 10 s (not the AI-translator's 2 s) because this backend
    # costs ~23-50 s per /asr request REGARDLESS of clip length, so it sustains
    # only ~0.08-0.17 chunks/s with 4 workers. Short chunks outrun it and the
    # queue grows without bound; ~10 s (0.10/s) lets the backend keep up, which
    # clears the restart backlog and cuts the request count ~5x vs 2 s chunks.
    # Natural pauses still send sooner via stream_silence_ms below.
    stream_chunk_interval_s: float = 10.0
    stream_silence_ms: float = 1000.0        # AI-translator: 4 silent blocks (~256 ms each)
    stream_chunk_min_seconds: float = 0.1    # AI-translator MIN_CHUNK_SAMPLES=1600 (~0.1 s)
    stream_max_queue_chunks: int = 2         # WebSocket-only send queue bound
    stream_connect_timeout_s: float = 10.0   # WebSocket connect / handshake timeout
    # HTTP stream never drops chunks; this is only a safety deadline for a
    # completely hung backend. It is generous enough to drain long backlogs.
    stream_finalize_timeout_s: float = 900.0
    # Adaptive worker concurrency: observed backend latency (EWMA of /asr
    # round-trips) above this many seconds marks the backend as pressured, so
    # the chunk stream ramps parallel workers down instead of piling requests
    # onto a struggling server (see HttpChunkStreamClient._compute_desired_workers).
    stream_slow_latency_s: float = 30.0
    # Circuit breaker: after this many consecutive transient /asr failures the
    # chunk stream pauses dispatch (chunks keep queueing, never drop) and
    # probes GET /health until the backend recovers (half-open -> closed).
    stream_breaker_failure_threshold: int = 5
    stream_breaker_cooldown_s: float = 5.0

    # --- Audio capture (Whisper-native format) ---
    sample_rate_hz: int = 16_000
    channels: int = 1
    sample_width_bytes: int = 2         # 16-bit PCM
    max_recording_seconds: float = 300.0
    # Capture the system/playback audio (WASAPI loopback) in addition to the
    # microphone, so Whisper transcribes both your voice and the remote audio
    # (the other party in a call, videos, etc.) mixed into one stream. Requires
    # the 'pyaudiowpatch' package; falls back to mic-only if unavailable.
    capture_system_audio: bool = True
    # Remove the microphone's acoustic echo of the system audio (speakers
    # scenario) so words are not transcribed twice. Conservative: a strict
    # no-op when the mic is not dominated by loopback (headphones / quiet
    # music). Set False to disable entirely.
    echo_suppression: bool = True

    # --- UI transcript buffer ---
    max_transcript_chars: int = 8000
    max_history_items: int = 50         # bound the in-memory transcript history

    @property
    def ws_url(self) -> str:
        """Absolute ``wss://`` URL of the ``/stream`` endpoint, derived from ``base_url``."""
        base = self.base_url.rstrip("/")
        if base.startswith("https://"):
            base = "wss://" + base[len("https://"):]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://"):]
        return base + "/" + self.stream_path.lstrip("/")

    @classmethod
    def from_env(cls) -> "AsrServiceConfig":
        """Builds a config, honoring the ``DEEPNOISE_ASR_URL`` override."""
        base_url = os.environ.get("DEEPNOISE_ASR_URL", "").strip()
        if base_url:
            return cls(base_url=base_url.rstrip("/"))
        return cls()


DEFAULT_ASR_CONFIG = AsrServiceConfig.from_env()