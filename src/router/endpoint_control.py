"""
DeepNoise Router Native Endpoint Control.
Native COM default capture endpoint switching, endpoint GUID validation,
and bundled AudioRestore.exe helper resolution.
"""
import os
import re
import sys
import ctypes
from ctypes import wintypes
from typing import Optional

from .com_types import (
    ole32,
    _safe_co_initialize,
    _release_com_ptr,
    GUID,
    CLSID_PolicyConfigClient,
    IID_IPolicyConfig,
)
from .log_config import logger

ENDPOINT_GUID_PATTERN = re.compile(r"^(\{[0-9a-fA-F\.\-]+\}\.)?\{[0-9a-zA-Z\-]+\}$")


def native_set_default_endpoint(dev_id: str) -> bool:
    """
    Direct in-process call to IPolicyConfig::SetDefaultEndpoint.
    Sets all three roles: eConsole (0), eMultimedia (1), eCommunications (2).
    Returns True if at least one role succeeded with S_OK.
    """
    if sys.platform != 'win32' or not ole32 or not dev_id:
        return False

    dev_id_clean = dev_id.strip()
    if not ENDPOINT_GUID_PATTERN.match(dev_id_clean):
        logger.warning(f"Rejected invalid CoreAudio endpoint GUID format: {dev_id}")
        return False

    # Guard: Only use vtable[13] on Windows 10 1903+ (build 18362+) and Windows 11
    # On legacy Windows builds, vtable layout differs; fallback cleanly to AudioRestore.exe
    try:
        win_ver = sys.getwindowsversion()
        if win_ver.major < 10 or win_ver.build < 18362:
            logger.info(f"Windows build {win_ver.build} < 18362; falling back to AudioRestore helper.")
            return False
    except Exception:
        pass

    pPolicy = None
    try:
        _safe_co_initialize()
        pPolicy = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_PolicyConfigClient),
            None,
            1 | 2 | 4,
            ctypes.byref(IID_IPolicyConfig),
            ctypes.byref(pPolicy)
        )
        if hr != 0 or not pPolicy:
            return False

        vtable = ctypes.cast(ctypes.cast(pPolicy, ctypes.POINTER(ctypes.c_void_p)).contents, ctypes.POINTER(ctypes.c_void_p))
        if not vtable or not vtable[13]:
            return False
        SetDefaultEndpoint = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_uint)(vtable[13])

        # ERole: eConsole=0, eMultimedia=1, eCommunications=2
        hr0 = SetDefaultEndpoint(pPolicy, dev_id, 0)
        hr1 = SetDefaultEndpoint(pPolicy, dev_id, 1)
        hr2 = SetDefaultEndpoint(pPolicy, dev_id, 2)

        success = (hr0 == 0 or hr1 == 0 or hr2 == 0)
        if success:
            logger.info(f"Native COM SetDefaultEndpoint succeeded for '{dev_id}' (roles 0,1,2: {hex(hr0 & 0xffffffff)}, {hex(hr1 & 0xffffffff)}, {hex(hr2 & 0xffffffff)})")
        else:
            logger.warning(f"Native COM SetDefaultEndpoint failed for '{dev_id}' (roles 0,1,2: {hex(hr0 & 0xffffffff)}, {hex(hr1 & 0xffffffff)}, {hex(hr2 & 0xffffffff)})")
        return success
    except (Exception, OSError, ctypes.ArgumentError) as e:
        logger.warning(f"Native COM SetDefaultEndpoint error: {e}")
        return False
    finally:
        _release_com_ptr(pPolicy)


def get_audio_restore_exe() -> str:
    """Locates the bundled native AudioRestore.exe helper."""
    if getattr(sys, 'frozen', False):
        base_dir = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
        exe_path = os.path.join(base_dir, "drivers", "vbcable", "AudioRestore.exe")
        if os.path.exists(exe_path):
            return exe_path
        alt_path = os.path.join(os.path.dirname(sys.executable), "drivers", "vbcable", "AudioRestore.exe")
        if os.path.exists(alt_path):
            return alt_path

    dev_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "drivers", "vbcable", "AudioRestore.exe"))
    return dev_path
