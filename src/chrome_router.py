"""
Chromium Browser Microphone Auto-Routing for DeepNoise.

Manages internal audio input preferences for all Chromium-based browsers
(Chrome, Edge, Brave, Opera, Vivaldi) so that when DeepNoise swaps the
Windows default to CABLE Output, every browser also picks up the change
automatically — even if the user had previously pinned a specific microphone
in chrome://settings/content/microphone or edge://settings/content/microphone.

Strategy:
  ON START (swap_to_cable):
    1. Discover all installed Chromium browsers and their profiles.
    2. Backup each profile's media.default_audio_capture_device and
       media.audio_input.user_preference_ranking.
    3. Set default_audio_capture_device to the CABLE Output endpoint GUID.
    4. Move "CABLE Output (VB-Audio Virtual Cable)" to position 0 in
       user_preference_ranking so the browser treats it as the preferred device.

  ON STOP / EXIT (restore_original):
    1. Restore backed-up values to every profile of every browser.

  SAFETY:
    - Chromium browsers cache Preferences in memory and flush on exit.
      If the browser is running, edits take effect on next restart.
    - All writes use atomic temp-file rename to prevent corruption.
    - Backups are stored per-browser in DeepNoise's %APPDATA% config directory.
"""

import os
import sys
import json
import logging
from typing import Optional, Dict, List, Tuple

logger = logging.getLogger("DeepNoiseRouter")


# ---------------------------------------------------------------------------
# Supported Chromium-based browsers
# ---------------------------------------------------------------------------

# Each entry: (browser_key, display_name, relative_path_under_LOCALAPPDATA, process_name)
CHROMIUM_BROWSERS = [
    ("chrome",  "Chrome",  os.path.join("Google", "Chrome", "User Data"),           "chrome.exe"),
    ("edge",    "Edge",    os.path.join("Microsoft", "Edge", "User Data"),           "msedge.exe"),
    ("brave",   "Brave",   os.path.join("BraveSoftware", "Brave-Browser", "User Data"), "brave.exe"),
    ("opera",   "Opera",   os.path.join("Opera Software", "Opera Stable"),          "opera.exe"),
    ("operagx", "OperaGX", os.path.join("Opera Software", "Opera GX Stable"),      "opera.exe"),
    ("vivaldi", "Vivaldi", os.path.join("Vivaldi", "User Data"),                    "vivaldi.exe"),
]


# ---------------------------------------------------------------------------
# Browser & profile discovery
# ---------------------------------------------------------------------------

def _get_browser_user_data_dir(browser_rel_path: str) -> Optional[str]:
    """Returns the User Data directory for a Chromium browser on Windows."""
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if not local_appdata:
        return None
    browser_dir = os.path.join(local_appdata, browser_rel_path)
    if os.path.isdir(browser_dir):
        return browser_dir
    return None


def _get_profiles_for_browser(browser_rel_path: str) -> List[str]:
    """
    Returns absolute paths to all profile directories containing a Preferences
    file for one Chromium browser (Default, Profile 1, Profile 2, etc.).
    """
    user_data = _get_browser_user_data_dir(browser_rel_path)
    if not user_data:
        return []
    profiles = []
    try:
        for entry in os.listdir(user_data):
            if entry == "Default" or entry.startswith("Profile "):
                pref_file = os.path.join(user_data, entry, "Preferences")
                if os.path.isfile(pref_file):
                    profiles.append(os.path.join(user_data, entry))
    except OSError:
        pass
    return profiles


def _get_all_browser_profiles() -> List[Tuple[str, str, str]]:
    """
    Discovers all installed Chromium browsers and their profiles.
    Returns list of (browser_key, browser_display_name, profile_dir_path).
    """
    all_profiles = []
    for browser_key, display_name, rel_path, _proc in CHROMIUM_BROWSERS:
        for profile_dir in _get_profiles_for_browser(rel_path):
            all_profiles.append((browser_key, display_name, profile_dir))
    return all_profiles


# ---------------------------------------------------------------------------
# Safe JSON read / write
# ---------------------------------------------------------------------------

def _read_prefs(profile_dir: str) -> Optional[Dict]:
    """Reads and parses the Preferences JSON file for a browser profile."""
    pref_path = os.path.join(profile_dir, "Preferences")
    try:
        with open(pref_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.debug(f"Failed to read prefs at {pref_path}: {e}")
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
        logger.warning(f"Failed to write prefs at {pref_path}: {e}")
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        return False


# ---------------------------------------------------------------------------
# Backup / Restore helpers (per-browser subdirectories)
# ---------------------------------------------------------------------------

def _get_backup_dir(browser_key: str = "") -> str:
    """Returns the directory where browser audio backups are stored."""
    appdata = os.path.join(
        os.environ.get("APPDATA", os.path.expanduser("~")),
        "DeepNoise", "browser_audio_backup"
    )
    if browser_key:
        appdata = os.path.join(appdata, browser_key)
    os.makedirs(appdata, exist_ok=True)
    return appdata


def _backup_key(profile_dir: str) -> str:
    """Generates a safe filename key from a profile directory path."""
    profile_name = os.path.basename(profile_dir).lower().replace(" ", "_")
    return profile_name


def _save_backup(browser_key: str, profile_dir: str, backup_data: Dict) -> bool:
    """Saves the backup of audio settings for one browser profile."""
    backup_dir = _get_backup_dir(browser_key)
    backup_file = os.path.join(backup_dir, f"{_backup_key(profile_dir)}.json")
    try:
        with open(backup_file, "w", encoding="utf-8") as f:
            json.dump(backup_data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.warning(f"Failed to save {browser_key} audio backup: {e}")
        return False


def _load_backup(browser_key: str, profile_dir: str) -> Optional[Dict]:
    """Loads the backup of audio settings for one browser profile."""
    backup_dir = _get_backup_dir(browser_key)
    backup_file = os.path.join(backup_dir, f"{_backup_key(profile_dir)}.json")
    try:
        if os.path.isfile(backup_file):
            with open(backup_file, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.debug(f"Failed to load {browser_key} audio backup: {e}")
    return None


def _delete_backup(browser_key: str, profile_dir: str) -> None:
    """Deletes the backup file after a successful restore."""
    backup_dir = _get_backup_dir(browser_key)
    backup_file = os.path.join(backup_dir, f"{_backup_key(profile_dir)}.json")
    try:
        if os.path.isfile(backup_file):
            os.remove(backup_file)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# CABLE Output device name patterns used by Chromium browsers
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
# Core routing logic (unified for all Chromium browsers)
# ---------------------------------------------------------------------------

def _swap_profile(browser_key: str, profile_dir: str, cable_endpoint_guid: str) -> bool:
    """Swaps one browser profile to use CABLE Output. Returns True on success."""
    prefs = _read_prefs(profile_dir)
    if prefs is None:
        return False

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

    # Only save backup if we don't already have one
    if _load_backup(browser_key, profile_dir) is None:
        _save_backup(browser_key, profile_dir, backup_data)

    # --- Set default_audio_capture_device to CABLE Output GUID ---
    media["default_audio_capture_device"] = cable_endpoint_guid

    # --- Promote CABLE Output in user_preference_ranking ---
    if "audio_input" not in media:
        media["audio_input"] = {}
    audio_input = media["audio_input"]

    ranking = audio_input.get("user_preference_ranking", [])
    if isinstance(ranking, list):
        new_ranking = [name for name in ranking if not _is_cable_output_name(name)]
        new_ranking = [CABLE_OUTPUT_NAMES[0]] + new_ranking
        audio_input["user_preference_ranking"] = new_ranking

    return _write_prefs(profile_dir, prefs)


def _restore_profile(browser_key: str, profile_dir: str) -> bool:
    """Restores one browser profile to its original mic settings. Returns True on success."""
    backup = _load_backup(browser_key, profile_dir)
    if backup is None:
        return False

    prefs = _read_prefs(profile_dir)
    if prefs is None:
        return False

    if "media" not in prefs:
        prefs["media"] = {}
    media = prefs["media"]

    # Restore default_audio_capture_device
    original_device = backup.get("default_audio_capture_device")
    if original_device is not None:
        media["default_audio_capture_device"] = original_device
    elif "default_audio_capture_device" in media:
        del media["default_audio_capture_device"]

    # Restore user_preference_ranking
    original_ranking = backup.get("user_preference_ranking")
    if original_ranking is not None:
        if "audio_input" not in media:
            media["audio_input"] = {}
        media["audio_input"]["user_preference_ranking"] = original_ranking
    elif "audio_input" in media and "user_preference_ranking" in media["audio_input"]:
        ranking = media["audio_input"]["user_preference_ranking"]
        if isinstance(ranking, list) and len(ranking) > 0 and _is_cable_output_name(ranking[0]):
            media["audio_input"]["user_preference_ranking"] = [
                name for name in ranking if not _is_cable_output_name(name)
            ]

    if _write_prefs(profile_dir, prefs):
        _delete_backup(browser_key, profile_dir)
        return True
    return False


# ---------------------------------------------------------------------------
# Public API (called by SmartMicRouter in router.py)
# ---------------------------------------------------------------------------

def chrome_swap_to_cable(cable_endpoint_guid: str) -> Tuple[int, int]:
    """
    Updates all Chromium browser profiles (Chrome, Edge, Brave, etc.)
    to use CABLE Output as the default microphone.

    Args:
        cable_endpoint_guid: The Windows CoreAudio endpoint GUID for CABLE Output.

    Returns:
        (profiles_updated, profiles_total) tuple.
    """
    all_profiles = _get_all_browser_profiles()
    if not all_profiles:
        logger.info("Browser routing: No Chromium browser profiles found.")
        return 0, 0

    updated = 0
    browsers_touched = set()
    for browser_key, display_name, profile_dir in all_profiles:
        if _swap_profile(browser_key, profile_dir, cable_endpoint_guid):
            updated += 1
            browsers_touched.add(display_name)
            logger.info(f"Browser routing: Updated {display_name} profile "
                        f"'{os.path.basename(profile_dir)}' to CABLE Output")

    if browsers_touched:
        browser_list = ", ".join(sorted(browsers_touched))
        logger.info(f"Browser routing: {updated}/{len(all_profiles)} profiles updated "
                    f"across [{browser_list}]")

    return updated, len(all_profiles)


def chrome_restore_original() -> Tuple[int, int]:
    """
    Restores all Chromium browser profiles to their original microphone settings.

    Returns:
        (profiles_restored, profiles_total) tuple.
    """
    all_profiles = _get_all_browser_profiles()
    if not all_profiles:
        return 0, 0

    restored = 0
    browsers_touched = set()
    for browser_key, display_name, profile_dir in all_profiles:
        if _restore_profile(browser_key, profile_dir):
            restored += 1
            browsers_touched.add(display_name)
            logger.info(f"Browser routing: Restored {display_name} profile "
                        f"'{os.path.basename(profile_dir)}'")

    if browsers_touched:
        browser_list = ", ".join(sorted(browsers_touched))
        logger.info(f"Browser routing: {restored}/{len(all_profiles)} profiles restored "
                    f"across [{browser_list}]")

    return restored, len(all_profiles)


def chrome_has_pending_backup() -> bool:
    """
    Checks if there are any pending browser audio backups
    (indicating a previous unclean shutdown left browsers pointed at CABLE Output).
    """
    backup_root = _get_backup_dir()
    if not os.path.isdir(backup_root):
        return False
    # Check all browser subdirectories
    for entry in os.listdir(backup_root):
        subdir = os.path.join(backup_root, entry)
        if os.path.isdir(subdir):
            if any(f.endswith(".json") for f in os.listdir(subdir)):
                return True
    return False


# ---------------------------------------------------------------------------
# Convenience: Check if any Chromium browser is running
# ---------------------------------------------------------------------------

def is_chrome_running() -> bool:
    """Returns True if any supported Chromium browser process is currently running."""
    if sys.platform != "win32":
        return False
    try:
        import subprocess
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        result = subprocess.run(
            ["tasklist", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, startupinfo=startupinfo, timeout=5
        )
        output_lower = result.stdout.lower()
        process_names = {proc for _, _, _, proc in CHROMIUM_BROWSERS}
        return any(proc in output_lower for proc in process_names)
    except Exception:
        return False


def get_running_browsers() -> List[str]:
    """Returns display names of currently running Chromium browsers."""
    if sys.platform != "win32":
        return []
    try:
        import subprocess
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        result = subprocess.run(
            ["tasklist", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, startupinfo=startupinfo, timeout=5
        )
        output_lower = result.stdout.lower()
        running = []
        for _key, display_name, _path, proc in CHROMIUM_BROWSERS:
            if proc in output_lower:
                running.append(display_name)
        return running
    except Exception:
        return []


def clean_stale_browser_pins(valid_capture_guids: Optional[List[str]]) -> int:
    """
    Clears browser mic pins that are GUIDs no longer resolving to an active capture
    device. A virtual-cable reinstall changes the endpoint GUID, leaving stale pins
    that make the browser fall back to a physical mic (bypassing DeepNoise routing).

    Runs across ALL profiles (running or not). Returns the number of pins cleared.
    """
    if not valid_capture_guids:
        return 0
    valid_lower = {g.lower() for g in valid_capture_guids}
    cleaned = 0
    for browser_key, display_name, profile_dir in _get_all_browser_profiles():
        prefs = _read_prefs(profile_dir)
        if prefs is None:
            continue
        media = prefs.get("media", {})
        default_device = media.get("default_audio_capture_device", "")
        dev_lower = default_device.lower()
        # Only GUID-format pins can be validated; empty or cable-named pins are left alone
        if dev_lower.startswith("{") and dev_lower not in valid_lower and not _is_cable_output_name(default_device):
            media["default_audio_capture_device"] = ""
            if _write_prefs(profile_dir, prefs):
                cleaned += 1
                logger.info(f"Browser routing: cleared stale mic pin in {display_name} "
                            f"profile '{os.path.basename(profile_dir)}'")
    return cleaned


def check_browsers_need_manual_change(cable_guid: Optional[str] = None) -> List[str]:
    """
    Checks which running browsers have a specific (non-Default, non-cable) microphone
    pinned. Those browsers won't follow the Windows system default change and need the
    user to set mic to "Default".

    FIX (bug 2): compares the pin against the actual cable endpoint GUID (and cable
    names) instead of a "cable" substring — the swap writes a GUID
    ({0.0.1.00000000}.{...}) that does not contain the word "cable", which previously
    caused false positives flagging correctly-routed browsers.

    Returns list of browser display names that need manual change.
    """
    needs_change = []
    running = get_running_browsers()
    if not running:
        return []

    cable_lower = cable_guid.lower() if cable_guid else None
    running_set = set(running)
    for browser_key, display_name, rel_path, _proc in CHROMIUM_BROWSERS:
        if display_name not in running_set:
            continue
        # Check if any profile has a non-default mic pinned
        for profile_dir in _get_profiles_for_browser(rel_path):
            prefs = _read_prefs(profile_dir)
            if prefs is None:
                continue
            media = prefs.get("media", {})
            default_device = media.get("default_audio_capture_device", "")
            # Empty string or missing = using system default (good!)
            if not default_device:
                continue
            dev_lower = default_device.lower()
            # Already routed to the cable (GUID match or cable name) = good
            if (cable_lower and dev_lower == cable_lower) or _is_cable_output_name(default_device):
                continue
            # Pinned to a specific current mic -> needs manual change
            if display_name not in needs_change:
                needs_change.append(display_name)
            break
    return needs_change


# ---------------------------------------------------------------------------
# Browser restart: graceful close → modify prefs → relaunch
# ---------------------------------------------------------------------------

def _get_browser_exe_path(browser_key: str) -> Optional[str]:
    """
    Finds the executable path for a Chromium browser from the Windows registry
    or standard install locations.
    """
    import winreg
    # Registry paths where browsers register their exe
    reg_paths = {
        "chrome":  r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
        "edge":    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
        "brave":   r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe",
        "opera":   r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
        "operagx": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
        "vivaldi": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\vivaldi.exe",
    }
    reg_key = reg_paths.get(browser_key)
    if reg_key:
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, reg_key) as key:
                    exe_path, _ = winreg.QueryValueEx(key, "")
                    if exe_path and os.path.isfile(exe_path):
                        return exe_path
            except OSError:
                continue

    # Fallback: common install locations
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    fallbacks = {
        "chrome": [
            os.path.join(program_files, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(program_files_x86, "Google", "Chrome", "Application", "chrome.exe"),
        ],
        "edge": [
            os.path.join(program_files, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(program_files_x86, "Microsoft", "Edge", "Application", "msedge.exe"),
        ],
        "brave": [
            os.path.join(program_files, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(local_appdata, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ],
    }
    for path in fallbacks.get(browser_key, []):
        if os.path.isfile(path):
            return path
    return None


def _graceful_close_browser(process_name: str, timeout: float = 8.0) -> bool:
    """
    Gracefully closes a browser by sending WM_CLOSE to its windows.
    Falls back to taskkill if needed. Returns True if the browser exited.
    """
    import subprocess
    import time
    import ctypes

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = 0

    # First check if the browser is actually running
    result = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {process_name}", "/NH"],
        capture_output=True, text=True, startupinfo=startupinfo, timeout=5
    )
    if process_name.lower() not in result.stdout.lower():
        return True  # Already not running

    # Graceful close via taskkill (sends WM_CLOSE, allows session save)
    subprocess.run(
        ["taskkill", "/IM", process_name],
        capture_output=True, startupinfo=startupinfo, timeout=5
    )

    # Wait for browser to fully exit
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.5)
        check = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {process_name}", "/NH"],
            capture_output=True, text=True, startupinfo=startupinfo, timeout=5
        )
        if process_name.lower() not in check.stdout.lower():
            # Give filesystem an extra moment to flush
            time.sleep(0.3)
            return True

    # Force kill as last resort
    subprocess.run(
        ["taskkill", "/F", "/IM", process_name],
        capture_output=True, startupinfo=startupinfo, timeout=5
    )
    time.sleep(0.5)
    return True


def _relaunch_browser(browser_key: str) -> bool:
    """Relaunches a browser. It will auto-restore its previous session."""
    import subprocess

    exe_path = _get_browser_exe_path(browser_key)
    if not exe_path:
        logger.warning(f"Browser routing: Cannot find {browser_key} executable to relaunch")
        return False

    try:
        # --restore-last-session ensures tabs are restored
        subprocess.Popen(
            [exe_path, "--restore-last-session"],
            creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        )
        logger.info(f"Browser routing: Relaunched {browser_key} from {exe_path}")
        return True
    except Exception as e:
        logger.warning(f"Browser routing: Failed to relaunch {browser_key}: {e}")
        return False


def restart_browsers_for_routing(cable_endpoint_guid: str) -> Tuple[int, int]:
    """
    Full browser restart cycle for live mic routing:
      1. Detect which Chromium browsers are running
      2. Gracefully close each one (session is saved automatically)
      3. Modify their Preferences files with CABLE Output
      4. Relaunch each browser (restores previous session/tabs)

    Returns (browsers_restarted, browsers_attempted).
    """
    if sys.platform != "win32":
        return 0, 0

    # Find which browsers are actually running
    running_browsers = {}  # browser_key -> (display_name, process_name)
    try:
        import subprocess
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        result = subprocess.run(
            ["tasklist", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, startupinfo=startupinfo, timeout=5
        )
        output_lower = result.stdout.lower()
        for bkey, display_name, _rel_path, proc_name in CHROMIUM_BROWSERS:
            if proc_name in output_lower:
                running_browsers[bkey] = (display_name, proc_name)
    except Exception as e:
        logger.warning(f"Browser routing: Failed to enumerate processes: {e}")
        return 0, 0

    if not running_browsers:
        logger.info("Browser routing: No Chromium browsers running, skip restart")
        return 0, 0

    restarted = 0
    for bkey, (display_name, proc_name) in running_browsers.items():
        logger.info(f"Browser routing: Restarting {display_name} for mic routing...")

        # Step 1: Graceful close
        if not _graceful_close_browser(proc_name):
            logger.warning(f"Browser routing: Failed to close {display_name}")
            continue

        # Step 2: Modify preferences (browser is now closed, changes will stick)
        profiles = _get_profiles_for_browser(
            next(rp for bk, _, rp, _ in CHROMIUM_BROWSERS if bk == bkey)
        )
        for profile_dir in profiles:
            _swap_profile(bkey, profile_dir, cable_endpoint_guid)

        # Step 3: Relaunch
        if _relaunch_browser(bkey):
            restarted += 1
            logger.info(f"Browser routing: {display_name} restarted with CABLE Output mic")
        else:
            logger.warning(f"Browser routing: {display_name} closed but failed to relaunch")

    return restarted, len(running_browsers)
