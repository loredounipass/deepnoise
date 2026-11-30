"""
Chrome Browser Microphone Auto-Routing for DeepNoise.

Manages Chrome's internal audio input preferences so that when DeepNoise
swaps the Windows default to CABLE Output, Chrome also picks up the change
automatically — even if the user had previously pinned a specific microphone
in chrome://settings/content/microphone.

Strategy:
  ON START (swap_to_cable):
    1. Backup Chrome's current media.default_audio_capture_device and
       media.audio_input.user_preference_ranking for every profile.
    2. Set default_audio_capture_device to the CABLE Output endpoint GUID.
    3. Move "CABLE Output (VB-Audio Virtual Cable)" to position 0 in
       user_preference_ranking so Chrome treats it as the preferred device.

  ON STOP / EXIT (restore_original):
    1. Restore backed-up values to every profile.

  SAFETY:
    - Chrome aggressively caches Preferences in memory and flushes on exit.
      If Chrome is running, edits MAY be overwritten when Chrome closes.
      To handle this, we:
        a) Write changes while Chrome runs (they take effect on next restart).
        b) Optionally signal Chrome to reload prefs via --restart flag if safe.
    - All writes use atomic temp-file rename to prevent corruption.
    - Backups are stored in DeepNoise's %APPDATA% config directory.
"""

import os
import sys
import json
import shutil
import logging
import threading
from typing import Optional, Dict, List, Any, Tuple
from pathlib import Path

logger = logging.getLogger("DeepNoiseRouter")

# ---------------------------------------------------------------------------
# Chrome profile discovery
# ---------------------------------------------------------------------------

def _get_chrome_user_data_dir() -> Optional[str]:
    """Returns the Chrome User Data directory on Windows."""
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if not local_appdata:
        return None
    chrome_dir = os.path.join(local_appdata, "Google", "Chrome", "User Data")
    if os.path.isdir(chrome_dir):
        return chrome_dir
    return None


def _get_all_chrome_profiles() -> List[str]:
    """
    Returns a list of absolute paths to all Chrome profile directories
    that contain a Preferences file (Default, Profile 1, Profile 2, etc.).
    """
    user_data = _get_chrome_user_data_dir()
    if not user_data:
        return []
    profiles = []
    for entry in os.listdir(user_data):
        if entry == "Default" or entry.startswith("Profile "):
            pref_file = os.path.join(user_data, entry, "Preferences")
            if os.path.isfile(pref_file):
                profiles.append(os.path.join(user_data, entry))
    return profiles


# ---------------------------------------------------------------------------
# Safe JSON read / write
# ---------------------------------------------------------------------------

def _read_prefs(profile_dir: str) -> Optional[Dict]:
    """Reads and parses Chrome's Preferences JSON file for a profile."""
    pref_path = os.path.join(profile_dir, "Preferences")
    try:
        with open(pref_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.debug(f"Failed to read Chrome prefs at {pref_path}: {e}")
        return None


def _write_prefs(profile_dir: str, prefs: Dict) -> bool:
    """
    Atomically writes the modified Preferences JSON back.
    Uses a temp file + rename to prevent corruption.
    """
    pref_path = os.path.join(profile_dir, "Preferences")
    tmp_path = pref_path + ".deepnoise_tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(prefs, f, ensure_ascii=False, separators=(",", ":"))
        # Atomic replace (Windows: os.replace is atomic on same volume)
        os.replace(tmp_path, pref_path)
        return True
    except Exception as e:
        logger.warning(f"Failed to write Chrome prefs at {pref_path}: {e}")
        # Clean up temp file
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        return False


# ---------------------------------------------------------------------------
# Backup / Restore helpers
# ---------------------------------------------------------------------------

def _get_backup_dir() -> str:
    """Returns the directory where Chrome audio backups are stored."""
    appdata = os.path.join(
        os.environ.get("APPDATA", os.path.expanduser("~")),
        "DeepNoise", "chrome_audio_backup"
    )
    os.makedirs(appdata, exist_ok=True)
    return appdata


def _backup_key(profile_dir: str) -> str:
    """Generates a safe filename key from a profile directory path."""
    # e.g. "Default" or "Profile 1" -> "default" or "profile_1"
    profile_name = os.path.basename(profile_dir).lower().replace(" ", "_")
    return profile_name


def _save_backup(profile_dir: str, backup_data: Dict) -> bool:
    """Saves the backup of Chrome audio settings for one profile."""
    backup_dir = _get_backup_dir()
    backup_file = os.path.join(backup_dir, f"{_backup_key(profile_dir)}.json")
    try:
        with open(backup_file, "w", encoding="utf-8") as f:
            json.dump(backup_data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.warning(f"Failed to save Chrome audio backup: {e}")
        return False


def _load_backup(profile_dir: str) -> Optional[Dict]:
    """Loads the backup of Chrome audio settings for one profile."""
    backup_dir = _get_backup_dir()
    backup_file = os.path.join(backup_dir, f"{_backup_key(profile_dir)}.json")
    try:
        if os.path.isfile(backup_file):
            with open(backup_file, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.debug(f"Failed to load Chrome audio backup: {e}")
    return None


def _delete_backup(profile_dir: str) -> None:
    """Deletes the backup file after a successful restore."""
    backup_dir = _get_backup_dir()
    backup_file = os.path.join(backup_dir, f"{_backup_key(profile_dir)}.json")
    try:
        if os.path.isfile(backup_file):
            os.remove(backup_file)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# CABLE Output device name patterns used by Chrome
# ---------------------------------------------------------------------------

CABLE_OUTPUT_NAMES = [
    "CABLE Output (VB-Audio Virtual Cable)",
    "Comunicaciones - CABLE Output (VB-Audio Virtual Cable)",
    "CABLE Output",
]


def _is_cable_output_name(name: str) -> bool:
    """Checks if a device name refers to VB-Audio CABLE Output."""
    name_lower = name.lower()
    return "cable output" in name_lower or ("cable" in name_lower and "vb-audio" in name_lower)


# ---------------------------------------------------------------------------
# Core routing logic
# ---------------------------------------------------------------------------

def chrome_swap_to_cable(cable_endpoint_guid: str) -> Tuple[int, int]:
    """
    Updates all Chrome profiles to use CABLE Output as the default microphone.

    Args:
        cable_endpoint_guid: The Windows CoreAudio endpoint GUID for CABLE Output,
                             e.g. "{0.0.1.00000000}.{xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx}"

    Returns:
        (profiles_updated, profiles_total) tuple.
    """
    profiles = _get_all_chrome_profiles()
    if not profiles:
        logger.info("Chrome routing: No Chrome profiles found.")
        return 0, 0

    updated = 0
    for profile_dir in profiles:
        prefs = _read_prefs(profile_dir)
        if prefs is None:
            continue

        # Ensure media section exists
        if "media" not in prefs:
            prefs["media"] = {}
        media = prefs["media"]

        # --- Backup current state ---
        backup_data = {
            "default_audio_capture_device": media.get("default_audio_capture_device"),
            "user_preference_ranking": None,
        }
        if "audio_input" in media and "user_preference_ranking" in media["audio_input"]:
            backup_data["user_preference_ranking"] = list(media["audio_input"]["user_preference_ranking"])

        # Only save backup if we don't already have one (don't overwrite backup with our own changes)
        if _load_backup(profile_dir) is None:
            _save_backup(profile_dir, backup_data)

        # --- Set default_audio_capture_device to CABLE Output GUID ---
        media["default_audio_capture_device"] = cable_endpoint_guid

        # --- Promote CABLE Output in user_preference_ranking ---
        if "audio_input" not in media:
            media["audio_input"] = {}
        audio_input = media["audio_input"]

        ranking = audio_input.get("user_preference_ranking", [])
        if isinstance(ranking, list):
            # Remove all existing CABLE Output entries
            new_ranking = [name for name in ranking if not _is_cable_output_name(name)]
            # Insert CABLE Output names at position 0 (highest priority)
            cable_names_to_insert = []
            for cable_name in CABLE_OUTPUT_NAMES:
                if cable_name not in new_ranking:
                    cable_names_to_insert.append(cable_name)
            # Put the standard name first
            if cable_names_to_insert:
                new_ranking = cable_names_to_insert[:1] + new_ranking
            else:
                # Already removed, just prepend the standard name
                new_ranking = [CABLE_OUTPUT_NAMES[0]] + new_ranking
            audio_input["user_preference_ranking"] = new_ranking

        # Write back
        if _write_prefs(profile_dir, prefs):
            updated += 1
            logger.info(f"Chrome routing: Updated profile '{os.path.basename(profile_dir)}' "
                        f"to use CABLE Output ({cable_endpoint_guid})")

    return updated, len(profiles)


def chrome_restore_original() -> Tuple[int, int]:
    """
    Restores all Chrome profiles to their original microphone settings
    from the backup created during swap_to_cable.

    Returns:
        (profiles_restored, profiles_total) tuple.
    """
    profiles = _get_all_chrome_profiles()
    if not profiles:
        return 0, 0

    restored = 0
    for profile_dir in profiles:
        backup = _load_backup(profile_dir)
        if backup is None:
            continue

        prefs = _read_prefs(profile_dir)
        if prefs is None:
            continue

        if "media" not in prefs:
            prefs["media"] = {}
        media = prefs["media"]

        # Restore default_audio_capture_device
        original_device = backup.get("default_audio_capture_device")
        if original_device is not None:
            media["default_audio_capture_device"] = original_device
        elif "default_audio_capture_device" in media:
            # Original had no setting — remove it so Chrome uses OS default
            del media["default_audio_capture_device"]

        # Restore user_preference_ranking
        original_ranking = backup.get("user_preference_ranking")
        if original_ranking is not None:
            if "audio_input" not in media:
                media["audio_input"] = {}
            media["audio_input"]["user_preference_ranking"] = original_ranking
        elif "audio_input" in media and "user_preference_ranking" in media["audio_input"]:
            # If there was no ranking before, check if we should clean up
            # Only remove CABLE Output entries we added
            ranking = media["audio_input"]["user_preference_ranking"]
            if isinstance(ranking, list) and len(ranking) > 0 and _is_cable_output_name(ranking[0]):
                media["audio_input"]["user_preference_ranking"] = [
                    name for name in ranking if not _is_cable_output_name(name)
                ]

        if _write_prefs(profile_dir, prefs):
            restored += 1
            _delete_backup(profile_dir)
            logger.info(f"Chrome routing: Restored profile '{os.path.basename(profile_dir)}' "
                        f"to original microphone settings")

    return restored, len(profiles)


def chrome_has_pending_backup() -> bool:
    """
    Checks if there are any pending Chrome audio backups
    (indicating a previous unclean shutdown left Chrome pointed at CABLE Output).
    """
    backup_dir = _get_backup_dir()
    if not os.path.isdir(backup_dir):
        return False
    return any(f.endswith(".json") for f in os.listdir(backup_dir))


# ---------------------------------------------------------------------------
# Convenience: Check if Chrome is running
# ---------------------------------------------------------------------------

def is_chrome_running() -> bool:
    """Returns True if any chrome.exe process is currently running."""
    if sys.platform != "win32":
        return False
    try:
        import subprocess
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/NH"],
            capture_output=True, text=True, startupinfo=startupinfo, timeout=5
        )
        return "chrome.exe" in result.stdout.lower()
    except Exception:
        return False
