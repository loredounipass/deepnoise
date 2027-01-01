"""
Shared constants & lightweight diagnostics for the AI ASR UI.

Extracted verbatim so the service / editor / view mixins can share the same
palette, state-feedback colors, Win32 virtual-key codes, and diagnostic logger
without circular imports. Pure module: no DearPyGui dependency.
"""

import os
import tempfile

_DEBUG_LOG = os.path.join(tempfile.gettempdir(), "deepnoise_asr_debug.log")


# LIGHTWEIGHT DIAGNOSTIC LOG (CONSOLE + FILE) USED TO TRACE UI EVENTS.
def _asr_log(message: str):
    line = f"[ASR] {message}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(_DEBUG_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


_SWITCH_ON_FILL = (0, 102, 204, 255)
_SWITCH_ON_BORDER = (0, 92, 186, 255)
_SWITCH_OFF_FILL = (195, 202, 212, 255)
_SWITCH_OFF_BORDER = (170, 178, 190, 255)

_HALO_IDLE = (0, 102, 204, 42)
# Recording is the click-to-STOP cue: vivid red and opaque enough to read
# clearly on the light silver capsule (a washed-out tint reads as pink/
# yellow and fails to signal "stop"). Transcribing stays a deeper amber so
# the two active states are never confusable.
_HALO_RECORDING = (225, 29, 46, 215)
_HALO_TRANSCRIBING = (217, 119, 6, 150)
_HALO_DISABLED = (140, 148, 160, 40)

_STATUS_NEUTRAL = (90, 99, 114, 255)
_STATUS_RECORDING = (0, 102, 204, 255)
_STATUS_TRANSCRIBING = (195, 115, 15, 255)
_STATUS_READY = (22, 138, 72, 255)
_STATUS_ERROR = (210, 45, 45, 255)

# Title-bar badge dots: ASR badge (blue = standby / HTTP fallback waiting
# for WS, green = live on WS) and WS badge (green = link up, red = down).
_ASR_DOT_STANDBY = (0, 102, 204, 255)
_ASR_DOT_LIVE = (22, 138, 72, 255)
_WS_DOT_OK = (22, 138, 72, 255)
_WS_DOT_DOWN = (210, 45, 45, 255)

_FOOTER_IDLE_TEXT = "Stream: Encrypted"

_VK_BACK = 0x08
_VK_RETURN = 0x0D
_VK_END = 0x23
_VK_HOME = 0x24
_VK_LEFT = 0x25
_VK_UP = 0x26
_VK_RIGHT = 0x27
_VK_DOWN = 0x28
_VK_DELETE = 0x2E