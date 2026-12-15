"""The system volume and the audio output devices.

Windows exposes the master volume through the Core Audio COM API.  Calling it
with ctypes keeps the project dependency-free, so the launcher installs with
nothing but PySide6.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_IAUDIO_ENDPOINT_VOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"
E_NOTFOUND = 0x80070490


@dataclass(frozen=True)
class AudioDevice:
    """One audio output device."""

    id: str
    name: str
    is_default: bool = False

    @property
    def key(self) -> str:
        return f"audio:{self.id}"


def available() -> bool:
    """True when the Core Audio API can be used on this machine."""
    if sys.platform != "win32":
        return False
    try:
        _com().imported
        return True
    except Exception:
        log.debug("the Core Audio API is not available", exc_info=True)
        return False


class _Com:
    """The bits of COM this module needs: CoCreateInstance and the vtable calls."""

    def __init__(self):
        import ctypes
        from ctypes import POINTER, WINFUNCTYPE, byref, c_void_p, windll  # noqa: F401

        self.ctypes = ctypes
        self.windll = windll
        self.ole32 = windll.ole32
        self.ole32.CoInitializeEx(None, 2)          # COINIT_APARTMENTTHREADED
        self.CoCreateInstance = self.ole32.CoCreateInstance
        self.CoCreateInstance.restype = ctypes.c_long
        self.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                          ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]


_COM: _Com | None = None


def _com() -> _Com:
    global _COM
    if _COM is None:
        _COM = _Com()
    return _COM


def _guid(text: str) -> object:
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_byte * 8)]

    g = GUID()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))  # type: ignore[attr-defined]
    return g


def _vtable(obj, index: int):
    """The function at `index` of a COM object's vtable."""
    import ctypes
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.cast(vtbl[index], ctypes.c_void_p)


def _enum_devices() -> tuple[object, list[AudioDevice]]:
    """Enumerate the render (output) devices and remember the default one."""
    import ctypes

    com = _com()
    enumerator = ctypes.c_void_p()
    hr = com.CoCreateInstance(ctypes.byref(_guid(CLSID_MM_DEVICE_ENUMERATOR)), None, 1,
                              ctypes.byref(_guid(IID_IMM_DEVICE_ENUMERATOR)),
                              ctypes.byref(enumerator))
    if hr != 0:
        raise OSError(f"couldn't reach the audio devices (0x{hr & 0xFFFFFFFF:08X})")

    # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender=0, eMultimedia=0)
    get_default = _vtable(enumerator, 4)
    default = ctypes.c_void_p()
    get_default(ctypes.byref(enumerator), 0, 0, ctypes.byref(default))

    # IMMDeviceEnumerator::EnumAudioEndpoints(eRender=0, eAll=0)
    enum_endpoints = _vtable(enumerator, 5)
    collection = ctypes.c_void_p()
    enum_endpoints(ctypes.byref(enumerator), 0, 0, ctypes.byref(collection))
    if not collection:
        return enumerator, []

    devices: list[AudioDevice] = []
    # IMMDeviceCollection::GetCount
    get_count = _vtable(collection, 3)
    count = ctypes.c_uint32()
    get_count(ctypes.byref(collection), ctypes.byref(count))
    # IMMDeviceCollection::Item(index)
    item = _vtable(collection, 4)
    for i in range(count.value):
        device = ctypes.c_void_p()
        if item(ctypes.byref(collection), i, ctypes.byref(device)) != 0 or not device:
            continue
        # IMMDevice::GetId
        get_id = _vtable(device, 3)
        wid = ctypes.c_wchar_p()
        if get_id(ctypes.byref(device), ctypes.byref(wid)) != 0 or not wid.value:
            continue
        # IMMDevice::OpenPropertyStore to read the friendly name
        name = ""
        try:
            name = _device_name(device)
        except Exception:
            log.debug("couldn't read an audio device name", exc_info=True)
        is_default = bool(default) and _same_device(device, default)
        devices.append(AudioDevice(wid.value, name or wid.value, is_default))
    return enumerator, devices


def _device_name(device) -> str:
    """The friendly name of a device, read from its property store."""
    import ctypes
    from ctypes import wintypes

    PROPERTY_STORE = ctypes.c_void_p()
    # IMMDevice::OpenPropertyStore(stgmRead=0)
    open_store = _vtable(device, 5)
    if open_store(ctypes.byref(device), 0, ctypes.byref(PROPERTY_STORE)) != 0:
        return ""
    try:
        # IPropertyStore::GetValue
        get_value = _vtable(PROPERTY_STORE, 6)
        key = ctypes.c_void_p()
        # PKEY_Device_FriendlyName = {a45c254e-df1c-4efd-8020-67d146a850e0}, 14
        from ctypes import POINTER, Structure

        class PROPERTYKEY(Structure):
            _fields_ = [("fmtid", ctypes.c_ubyte * 16), ("pid", wintypes.DWORD)]

        pk = PROPERTYKEY()
        import uuid
        fmt = uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le
        ctypes.memmove(pk.fmtid, fmt, 16)
        pk.pid = 14
        propvar = ctypes.c_void_p()
        get_value(ctypes.byref(PROPERTY_STORE), ctypes.byref(pk), ctypes.byref(propvar))
        if not propvar:
            return ""
        # PROPVARIANT: vt at 0, then the value; VT_LPWSTR = 31
        vt = ctypes.cast(propvar, POINTER(ctypes.c_int))[0]
        if vt == 31:
            text = ctypes.cast(propvar, POINTER(ctypes.c_wchar_p))[0]
            return text or ""
        return ""
    finally:
        release = _vtable(PROPERTY_STORE, 2)
        release(ctypes.byref(PROPERTY_STORE))


def _same_device(a, b) -> bool:
    import ctypes
    get_id = _vtable(a, 3)
    ida, idb = ctypes.c_wchar_p(), ctypes.c_wchar_p()
    get_id(ctypes.byref(a), ctypes.byref(ida))
    get_id(ctypes.byref(b), ctypes.byref(idb))
    return bool(ida.value) and ida.value == idb.value


def list_devices() -> list[AudioDevice]:
    """The audio output devices, with the default one marked."""
    if not available():
        return []
    try:
        _enumerator, devices = _enum_devices()
        return devices
    except Exception:
        log.exception("couldn't list the audio devices")
        return []


def default_device() -> AudioDevice | None:
    for d in list_devices():
        if d.is_default:
            return d
    return None


def _endpoint_volume(device_id: str | None = None):
    """The IAudioEndpointVolume of a device (the default one when no id is given)."""
    import ctypes

    com = _com()
    enumerator = ctypes.c_void_p()
    hr = com.CoCreateInstance(ctypes.byref(_guid(CLSID_MM_DEVICE_ENUMERATOR)), None, 1,
                              ctypes.byref(_guid(IID_IMM_DEVICE_ENUMERATOR)),
                              ctypes.byref(enumerator))
    if hr != 0:
        raise OSError("couldn't reach the audio devices")

    device = ctypes.c_void_p()
    if device_id:
        # IMMDeviceEnumerator::GetDevice(id)
        get_device = _vtable(enumerator, 3)
        if get_device(ctypes.byref(enumerator), ctypes.c_wchar_p(device_id),
                      ctypes.byref(device)) != 0:
            raise OSError("that audio device is not available")
    else:
        get_default = _vtable(enumerator, 4)
        if get_default(ctypes.byref(enumerator), 0, 0, ctypes.byref(device)) != 0:
            raise OSError("there is no default audio device")

    # IMMDevice::Activate(IID_IAudioEndpointVolume, CLSCTX_ALL=23, ...)
    activate = _vtable(device, 3)
    volume = ctypes.c_void_p()
    hr = activate(ctypes.byref(device), ctypes.byref(_guid(IID_IAUDIO_ENDPOINT_VOLUME)), 23, None,
                  ctypes.byref(volume))
    if hr != 0 or not volume:
        raise OSError("couldn't open the audio volume control")
    return volume


def get_volume() -> int:
    """The master volume, 0-100."""
    if not available():
        return 0
    try:
        import ctypes
        volume = _endpoint_volume()
        get_master = _vtable(volume, 3)
        level = ctypes.c_float()
        get_master(ctypes.byref(volume), ctypes.byref(level))
        return max(0, min(100, int(round(level.value * 100))))
    except Exception:
        log.exception("couldn't read the volume")
        return 0


def set_volume(level: int) -> bool:
    """Set the master volume, 0-100."""
    if not available():
        return False
    try:
        import ctypes
        volume = _endpoint_volume()
        set_master = _vtable(volume, 4)
        value = ctypes.c_float(max(0.0, min(1.0, level / 100.0)))
        hr = set_master(ctypes.byref(volume), ctypes.byref(value), ctypes.c_void_p())
        return hr == 0
    except Exception:
        log.exception("couldn't set the volume")
        return False


def is_muted() -> bool:
    if not available():
        return False
    try:
        import ctypes
        volume = _endpoint_volume()
        get_mute = _vtable(volume, 7)
        muted = ctypes.c_int()
        get_mute(ctypes.byref(volume), ctypes.byref(muted))
        return bool(muted.value)
    except Exception:
        log.exception("couldn't read the mute state")
        return False


def set_muted(muted: bool) -> bool:
    """Mute or unmute the sound."""
    if not available():
        return False
    try:
        import ctypes
        volume = _endpoint_volume()
        set_mute = _vtable(volume, 8)
        hr = set_mute(ctypes.byref(volume), ctypes.c_int(1 if muted else 0), ctypes.c_void_p())
        return hr == 0
    except Exception:
        log.exception("couldn't change the mute state")
        return False


def switch_device(device_id: str) -> bool:
    """Make another output device the default one."""
    if not available():
        return False
    try:
        import ctypes
        com = _com()
        enumerator = ctypes.c_void_p()
        hr = com.CoCreateInstance(ctypes.byref(_guid(CLSID_MM_DEVICE_ENUMERATOR)), None, 1,
                                  ctypes.byref(_guid(IID_IMM_DEVICE_ENUMERATOR)),
                                  ctypes.byref(enumerator))
        if hr != 0:
            return False
        # IMMDeviceEnumerator::SetDefaultAudioEndpoint(id, eRender=0, eConsole=0)
        set_default = _vtable(enumerator, 6)
        return set_default(ctypes.byref(enumerator), ctypes.c_wchar_p(device_id), 0, 0) == 0
    except Exception:
        log.exception("couldn't switch the audio device")
        return False
