"""
DeepNoise Router CoreAudio COM Type Definitions.
ctypes structures, property keys, CLSIDs/IIDs, ole32 setup, and the
DeviceBusType hardware bus enumerator constants.
"""
import ctypes
from ctypes import wintypes


# --- NATIVE COREAUDIO COM DEFINITIONS ---
# Use windll (not oledll) so non-zero HRESULTs (e.g. S_FALSE or RPC_E_CHANGED_MODE)
# do not raise unhandled Python OSErrors on threads where COM is already initialized.
ole32 = getattr(ctypes, 'windll', None)
if ole32:
    ole32 = ole32.ole32
    if hasattr(ole32, 'CoTaskMemFree'):
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
    if hasattr(ole32, 'PropVariantClear'):
        ole32.PropVariantClear.argtypes = [ctypes.c_void_p]
        ole32.PropVariantClear.restype = ctypes.c_long


def _safe_co_initialize() -> None:
    """Safely initializes COM in MTA mode without raising if already initialized."""
    if ole32:
        try:
            # 0x0 = COINIT_MULTITHREADED
            ole32.CoInitializeEx(None, 0)
        except Exception:
            pass


class GUID(ctypes.Structure):
    _fields_ = [
        ('Data1', wintypes.DWORD),
        ('Data2', wintypes.WORD),
        ('Data3', wintypes.WORD),
        ('Data4', wintypes.BYTE * 8)
    ]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [
        ('fmtid', GUID),
        ('pid', wintypes.DWORD)
    ]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ('vt', wintypes.WORD),
        ('wReserved1', wintypes.WORD),
        ('wReserved2', wintypes.WORD),
        ('wReserved3', wintypes.WORD),
        ('pwszVal', wintypes.LPWSTR),
        ('_pad', ctypes.c_uint64),  # Pad to full 24-byte canonical Windows PROPVARIANT
    ]


PKEY_Device_FriendlyName = PROPERTYKEY(
    GUID(0xa45c254e, 0xdf1c, 0x4efd, (wintypes.BYTE * 8)(0x80, 0x20, 0x67, 0xd1, 0x46, 0xa8, 0x50, 0xe0)),
    14
)

# Hardware Bus Enumerator Property Key: DEVPKEY_Device_EnumeratorName
PKEY_Device_EnumeratorName = PROPERTYKEY(
    GUID(0xa45c254e, 0xdf1c, 0x4efd, (wintypes.BYTE * 8)(0x80, 0x20, 0x67, 0xd1, 0x46, 0xa8, 0x50, 0xe0)),
    24
)


class DeviceBusType:
    BLUETOOTH_HFP = "BTHHFENUM"   # Bluetooth Hands-Free Profile (Mic + Bidirectional)
    BLUETOOTH_A2DP = "BTHENUM"    # Bluetooth High-Quality Stereo Playback
    BLUETOOTH_LE = "BTHLEENUM"    # Windows 11 Bluetooth Low Energy (LC3)
    USB = "USB"                   # Dedicated USB Audio / 2.4GHz Dongles
    INTERNAL_HD = "HDAUDIO"       # High Definition Audio (Realtek / Motherboard)
    INTEL_AUDIO = "INTELAUDIO"   # Intel Smart Sound / High Definition
    VIRTUAL = "SWD"               # Software Virtual Drivers (VB-Audio, VoiceMeeter)
    UNKNOWN = "UNKNOWN"

# CoreAudio Device Enumerator
CLSID_MMDeviceEnumerator = GUID(0xBCDE0395, 0xE52F, 0x467C, (wintypes.BYTE * 8)(0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E))
IID_IMMDeviceEnumerator = GUID(0xA95664D2, 0x9614, 0x4F35, (wintypes.BYTE * 8)(0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6))

# Windows 10 / 11 PolicyConfig Client
CLSID_PolicyConfigClient = GUID(0x870af99c, 0x171d, 0x4f9e, (wintypes.BYTE * 8)(0xaf, 0x0d, 0xe6, 0x3d, 0xf4, 0x0c, 0x2b, 0xc9))
IID_IPolicyConfig = GUID(0xf8679f50, 0x850a, 0x41cf, (wintypes.BYTE * 8)(0x9c, 0x72, 0x43, 0x0f, 0x29, 0x02, 0x90, 0xc8))


def _release_com_ptr(ptr) -> None:
    """Safely calls IUnknown::Release on a COM interface pointer."""
    if ptr and ole32:
        try:
            vtable = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)).contents, ctypes.POINTER(ctypes.c_void_p))
            Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
            Release(ptr)
        except Exception:
            pass
