"""
Smart Microphone Routing and Windows CoreAudio Endpoint Management for DeepNoise.
Orchestrates automatic hot-swapping to CABLE Output on START,
and clean restoration of physical microphones on STOP, EXIT, or CRASH.

Uses direct in-process Windows CoreAudio COM interfaces (IPolicyConfig, IMMDeviceEnumerator)
for instant (<1ms), robust default recording endpoint management without external process dependencies.
Maintains bundled native AudioRestore.exe as a secondary fallback.

Package layout:
- log_config: shared routing audit logger
- com_types: CoreAudio COM type definitions and bus enumerators
- endpoint_queries: native endpoint query functions
- endpoint_control: native endpoint switching and AudioRestore helper
"""
import os
import sys
import subprocess
import threading
from typing import Optional, Tuple, Dict, Any

try:
    from src.config import save_config
except ImportError:
    from config import save_config

from .log_config import logger
from .com_types import (
    ole32,
    _safe_co_initialize,
    _release_com_ptr,
    GUID,
    PROPERTYKEY,
    PROPVARIANT,
    PKEY_Device_FriendlyName,
    PKEY_Device_EnumeratorName,
    CLSID_MMDeviceEnumerator,
    IID_IMMDeviceEnumerator,
    CLSID_PolicyConfigClient,
    IID_IPolicyConfig,
    DeviceBusType,
)
from .endpoint_queries import (
    native_get_current_default_mic,
    native_get_current_default_playback,
    native_get_device_bus_type,
    native_get_cable_capture_guid,
    native_get_physical_capture_guid,
    native_list_capture_guids,
)
from .endpoint_control import (
    native_set_default_endpoint,
    get_audio_restore_exe,
    ENDPOINT_GUID_PATTERN,
)


class SmartMicRouter:
    """
    Manages Windows default recording endpoint (eCapture) hot-swapping.
    Guarantees strict Input-Only isolation (eRender playback is never touched).
    """

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.is_swapped = False
        self.original_mic_id: Optional[str] = config.get("original_mic_id")
        self._lock = threading.Lock()
        self.exe_path = get_audio_restore_exe()

    def _run_helper(self, *args: str) -> Tuple[int, str]:
        """Runs AudioRestore.exe with specified arguments silently."""
        if not os.path.exists(self.exe_path):
            return 1, f"AudioRestore.exe not found at {self.exe_path}"
        try:
            startupinfo = None
            if sys.platform == 'win32':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = 0  # SW_HIDE

            proc = subprocess.run(
                [self.exe_path] + list(args),
                capture_output=True,
                text=True,
                startupinfo=startupinfo,
                timeout=5.0
            )
            if proc.returncode != 0 and proc.stderr:
                logger.warning(f"AudioRestore helper returned {proc.returncode}: {proc.stderr.strip()}")
            return proc.returncode, proc.stdout.strip()
        except Exception as e:
            return 1, str(e)

    def _set_capture_endpoint(self, guid: str) -> bool:
        """
        Sets Windows default capture endpoint using native in-process COM first,
        falling back to bundled AudioRestore.exe.
        """
        if not guid or not ENDPOINT_GUID_PATTERN.match(guid.strip()):
            logger.warning(f"Cannot set capture endpoint: invalid GUID format '{guid}'")
            return False

        try:
            if native_set_default_endpoint(guid):
                return True
        except Exception as e:
            logger.warning(f"Native COM set endpoint failed: {e}")

        # Fallback to AudioRestore.exe
        code, out = self._run_helper("--set-default-capture", guid)
        return (code == 0)

    def get_current_default_mic(self) -> Tuple[Optional[str], str]:
        """
        Retrieves the active Windows default recording device.
        Returns: (endpoint_guid, friendly_name)
        """
        guid, name = native_get_current_default_mic()
        if guid:
            return guid, name

        code, out = self._run_helper("--get-default-capture")
        if code == 0 and "|" in out:
            parts = out.split("|", 1)
            return parts[0].strip(), parts[1].strip()
        return None, "Unknown"

    def get_current_default_playback(self) -> Tuple[Optional[str], str]:
        """
        Retrieves the active Windows default playback device.
        Returns: (endpoint_guid, friendly_name)
        """
        guid, name = native_get_current_default_playback()
        if guid:
            return guid, name
        return None, "Unknown"

    def get_device_bus_type(self, device_id_or_name: Optional[str] = None, is_input: bool = True) -> str:
        """
        Retrieves the hardware bus enumerator for a device.
        Returns: DeviceBusType string (e.g. 'BTHHFENUM', 'BTHENUM', 'USB', 'HDAUDIO', 'SWD').
        """
        return native_get_device_bus_type(device_id_or_name, is_input=is_input)

    def get_cable_capture_guid(self) -> Optional[str]:
        """Scans active capture endpoints for CABLE Output and returns its GUID."""
        guid = native_get_cable_capture_guid()
        if guid:
            return guid

        code, out = self._run_helper("--get-cable-capture")
        if code == 0 and out.startswith("{"):
            return out.strip()
        return None

    def swap_to_cable(self) -> bool:
        """
        Atomically swaps Windows default recording device (eCapture) to CABLE Output.
        Pre-flight checks ensure virtual cable exists and original physical mic is safely backed up.
        """
        with self._lock:
            if not self.config.get("auto_route", True):
                logger.info("Auto-Route to Apps is disabled. Operating in manual/OBS routing mode.")
                return True

            if self.is_swapped:
                return True

            cable_guid = self.get_cable_capture_guid()
            if not cable_guid:
                logger.warning("Cannot swap: CABLE Output endpoint not found or VB-Cable not installed.")
                return False

            current_guid, current_name = self.get_current_default_mic()

            # HARD SAFETY GUARD: Never store CABLE Output as original mic
            if current_guid and "cable" not in current_name.lower():
                self.original_mic_id = current_guid
            elif not self.original_mic_id:
                # If current was already CABLE, keep whatever was in config or pick first physical
                phys_guid, _ = native_get_physical_capture_guid()
                self.original_mic_id = self.config.get("original_mic_id") or phys_guid

            # 1. Atomic config write BEFORE OS system changes
            self.config["is_swapped"] = True
            if self.original_mic_id:
                self.config["original_mic_id"] = self.original_mic_id
            save_config(self.config)

            # 2. Execute CoreAudio COM switch (native first, then helper)
            if not self._set_capture_endpoint(cable_guid):
                logger.error("Failed to set CABLE Output as default capture endpoint.")
                self.config["is_swapped"] = False
                save_config(self.config)
                return False

            # 3. Post-swap verification
            verify_guid, verify_name = self.get_current_default_mic()
            if "cable" in verify_name.lower() or (verify_guid and verify_guid.lower() == cable_guid.lower()):
                self.is_swapped = True
                logger.info(f"Successfully swapped default microphone to: {verify_name} ({verify_guid})")

                # 4. Browser routing — clear stale pins, detect running browsers that
                #    need a manual mic change (BEFORE the swap overwrites their prefs),
                #    then silently update preferences for the next browser start.
                self._browser_needs_manual_change = False
                try:
                    from src.chrome_router import (chrome_swap_to_cable, get_running_browsers,
                                                    check_browsers_need_manual_change, clean_stale_browser_pins)
                    # Clear pins pointing to devices that no longer exist (e.g. a virtual
                    # cable reinstalled with a new endpoint GUID) so browsers follow the
                    # Windows default again instead of falling back to a physical mic.
                    stale_cleaned = clean_stale_browser_pins(native_list_capture_guids())
                    if stale_cleaned:
                        logger.info(f"Browser routing: Cleaned {stale_cleaned} stale mic pin(s) pointing to nonexistent devices")
                    # Check running browsers BEFORE the swap overwrites their prefs, so the
                    # original pinned mic is still visible (fix: detection ordering bug).
                    running = get_running_browsers()
                    if running:
                        needs_change = check_browsers_need_manual_change(cable_guid)
                        if needs_change:
                            self._browser_needs_manual_change = True
                            self._browsers_needing_change = needs_change
                            logger.info(f"Browser routing: {', '.join(needs_change)} have a fixed mic selected. "
                                        f"User should set browser mic to 'Default' for auto-routing.")
                    updated, total = chrome_swap_to_cable(cable_guid)
                    if total > 0:
                        logger.info(f"Browser routing: Updated {updated}/{total} profiles (takes effect on next browser start)")
                except ImportError:
                    try:
                        from chrome_router import (chrome_swap_to_cable, get_running_browsers,
                                                    check_browsers_need_manual_change, clean_stale_browser_pins)
                        stale_cleaned = clean_stale_browser_pins(native_list_capture_guids())
                        if stale_cleaned:
                            logger.info(f"Browser routing: Cleaned {stale_cleaned} stale mic pin(s)")
                        running = get_running_browsers()
                        if running:
                            needs_change = check_browsers_need_manual_change(cable_guid)
                            if needs_change:
                                self._browser_needs_manual_change = True
                                self._browsers_needing_change = needs_change
                        updated, total = chrome_swap_to_cable(cable_guid)
                        if total > 0:
                            logger.info(f"Browser routing: Updated {updated}/{total} profiles")
                    except Exception as e:
                        logger.debug(f"Browser routing not available: {e}")
                except Exception as e:
                    logger.debug(f"Browser routing failed (non-critical): {e}")

                return True

            logger.warning(f"Post-swap verification inconclusive. Active: {verify_name} ({verify_guid})")
            self.is_swapped = False
            self.config["is_swapped"] = False
            save_config(self.config)
            return False

    def restore_original(self) -> bool:
        """
        Unified restore method called by all exit and stop vectors.
        Restores the physical microphone, with automatic fallback if unplugged.
        """
        with self._lock:
            if not self.is_swapped and not self.config.get("is_swapped", False):
                return True

            target_guid = self.original_mic_id or self.config.get("original_mic_id")
            if target_guid and not ENDPOINT_GUID_PATTERN.match(target_guid.strip()):
                logger.warning(f"Invalid target GUID format '{target_guid}', falling back to physical device scan.")
                target_guid = None
            if not target_guid:
                target_guid, _ = native_get_physical_capture_guid()

            success = False
            if target_guid:
                success = self._set_capture_endpoint(target_guid)
                if not success:
                    code, out = self._run_helper("--restore-capture", target_guid)
                    success = (code == 0)
            else:
                code, out = self._run_helper("--ensure-physical-capture")
                success = (code == 0)

            if success:
                self.is_swapped = False
                self.config["is_swapped"] = False
                save_config(self.config)

                # Restore Chrome browser mic preferences
                try:
                    from src.chrome_router import chrome_restore_original
                    restored, total = chrome_restore_original()
                    if total > 0:
                        logger.info(f"Chrome routing: Restored {restored}/{total} profiles")
                except ImportError:
                    try:
                        from chrome_router import chrome_restore_original
                        restored, total = chrome_restore_original()
                        if total > 0:
                            logger.info(f"Chrome routing: Restored {restored}/{total} profiles")
                    except Exception:
                        pass
                except Exception as e:
                    logger.debug(f"Chrome restore failed (non-critical): {e}")

            logger.info(f"Microphone restore executed. Success={success}")
            return bool(success)

    def audit_crash_recovery(self) -> bool:
        """
        Audits config on startup to recover if DeepNoise crashed while swapped.
        Heals Windows audio state and Chrome browser preferences automatically.
        """
        # Always check for pending Chrome backups (even if Windows mic was already restored)
        try:
            from src.chrome_router import chrome_has_pending_backup, chrome_restore_original
            if chrome_has_pending_backup():
                restored, total = chrome_restore_original()
                if total > 0:
                    logger.info(f"Chrome crash recovery: Restored {restored}/{total} profiles")
        except ImportError:
            try:
                from chrome_router import chrome_has_pending_backup, chrome_restore_original
                if chrome_has_pending_backup():
                    restored, total = chrome_restore_original()
                    if total > 0:
                        logger.info(f"Chrome crash recovery: Restored {restored}/{total} profiles")
            except Exception:
                pass
        except Exception as e:
            logger.debug(f"Chrome crash recovery check failed (non-critical): {e}")

        if not self.config.get("is_swapped", False):
            return False

        current_guid, current_name = self.get_current_default_mic()
        if "cable" in current_name.lower():
            logger.info(f"Detected unclean shutdown with mic swapped to '{current_name}'. Restoring physical mic...")
            target_guid = self.config.get("original_mic_id")
            if target_guid and not ENDPOINT_GUID_PATTERN.match(target_guid.strip()):
                logger.warning(f"Invalid saved GUID format '{target_guid}' in config, falling back to physical device scan.")
                target_guid = None
            if not target_guid:
                target_guid, _ = native_get_physical_capture_guid()

            success = False
            if target_guid:
                success = self._set_capture_endpoint(target_guid)
                if not success:
                    code, _ = self._run_helper("--restore-capture", target_guid)
                    success = (code == 0)
            else:
                code, _ = self._run_helper("--ensure-physical-capture")
                success = (code == 0)

            if success:
                self.config["is_swapped"] = False
                save_config(self.config)
                logger.info("Physical microphone successfully restored on crash recovery!")
                return True
            else:
                logger.error("Failed to restore physical microphone on crash recovery.")
                return False

        # If already on a physical mic, just reset the flag
        self.config["is_swapped"] = False
        save_config(self.config)
        return False


__all__ = [
    "SmartMicRouter",
    "DeviceBusType",
    "logger",
    "save_config",
    "native_get_current_default_mic",
    "native_get_current_default_playback",
    "native_get_device_bus_type",
    "native_get_cable_capture_guid",
    "native_get_physical_capture_guid",
    "native_set_default_endpoint",
    "get_audio_restore_exe",
    "ENDPOINT_GUID_PATTERN",
]
