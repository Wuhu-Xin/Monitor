"""Windows 本地采集 API 封装。

纯本地：不联网、不截图、不记录按键内容。
窗口标题只在内存中用于判断浏览器与无痕状态，用完即丢弃，绝不落盘。
"""

import ctypes
from ctypes import wintypes as wt

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text):
    g = GUID()
    ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(GUID)]
    ole32.CLSIDFromString.restype = ctypes.c_long
    ole32.CLSIDFromString(text, ctypes.byref(g))
    return g


def _vfunc(ptr, index, restype, argtypes):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtbl[index])


def get_foreground():
    """返回前台窗口的进程信息与标题；标题仅用于即时判断，不落盘。"""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    title = buf.value or ""
    try:
        p = psutil.Process(pid.value)
        proc = p.name() or ""
        try:
            cmdline = " ".join(p.cmdline())
        except Exception:
            cmdline = ""
    except Exception:
        proc, cmdline = "unknown.exe", ""
    return {"hwnd": hwnd, "pid": pid.value, "title": title,
            "proc": proc, "cmdline": cmdline}


def idle_seconds():
    """距最后一次键鼠输入的秒数。"""
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    elapsed = kernel32.GetTickCount() - lii.dwTime
    return max(0.0, elapsed / 1000.0)


def is_session_locked(info):
    if info is None:
        return True
    return info["proc"].lower() in ("logonui.exe", "lockapp.exe")


def is_audio_playing():
    """系统是否正在播放声音（Core Audio 峰值）。

    看视频 / 听音乐时人可能长时间不动键鼠；此时不应判为离开。
    任何 COM 调用失败都安全退化为 False（即按普通键鼠空闲判定）。
    """
    try:
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
        ole32.CoInitializeEx(None, 0)
        clsid = _guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
        iid_enum = _guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        iid_meter = _guid("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")

        p_enum = ctypes.c_void_p()
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID), ctypes.c_void_p, wt.DWORD,
            ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 23,
                                    ctypes.byref(iid_enum), ctypes.byref(p_enum))
        if hr != 0 or not p_enum:
            return False
        try:
            get_default = _vfunc(p_enum, 4, ctypes.c_long,
                                 [ctypes.c_int, ctypes.c_int,
                                  ctypes.POINTER(ctypes.c_void_p)])
            p_dev = ctypes.c_void_p()
            hr = get_default(p_enum, 0, 1, ctypes.byref(p_dev))
            if hr != 0 or not p_dev:
                return False
            try:
                activate = _vfunc(p_dev, 3, ctypes.c_long,
                                  [ctypes.POINTER(GUID), wt.DWORD,
                                   ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)])
                p_meter = ctypes.c_void_p()
                hr = activate(p_dev, ctypes.byref(iid_meter), 23, None,
                              ctypes.byref(p_meter))
                if hr != 0 or not p_meter:
                    return False
                try:
                    get_peak = _vfunc(p_meter, 3, ctypes.c_long,
                                      [ctypes.c_void_p,
                                       ctypes.POINTER(ctypes.c_float)])
                    peak = ctypes.c_float()
                    hr = get_peak(p_meter, ctypes.byref(peak))
                    return hr == 0 and peak.value > 0.0005
                finally:
                    _vfunc(p_meter, 2, ctypes.c_ulong, [])(p_meter)
            finally:
                _vfunc(p_dev, 2, ctypes.c_ulong, [])(p_dev)
        finally:
            _vfunc(p_enum, 2, ctypes.c_ulong, [])(p_enum)
    except Exception:
        return False
    finally:
        try:
            ole32.CoUninitialize()
        except Exception:
            pass
