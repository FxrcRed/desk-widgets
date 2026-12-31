import ctypes
import json
import os
import re
import sys
import winreg
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# DWM attributes
DWMWA_NCRENDERING_POLICY = 2
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34

DWMNCRP_USEWINDOWSTYLE = 0
DWMWCP_DONOTROUND = 1
DWMWA_COLOR_NONE = 0xFFFFFFFE

# Window style constants
GCL_STYLE = -26
CS_DROPSHADOW = 0x00020000
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

# Window messages & Z-order constants
WM_WINDOWPOSCHANGING = 0x0046
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
HWND_BOTTOM = 1

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4

WCA_ACCENT_POLICY = 19
ACCENT_DISABLED = 0

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

VALID_POINTER_EDGES = frozenset({"move", "n", "s", "w", "e", "nw", "ne", "sw", "se"})

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "DeskWidgets"
LEGACY_NAMES = ("TokenGlassWidget", "HealthGlassWidget", "DdlGlassWidget")
APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_SCRIPT = os.path.join(APP_ROOT, "desk_widgets.py")

PEER_SPECS = (
    (
        "AI Token 液态玻璃小组件",
        ("widget_config.json", os.path.join("token-glass-widget", "widget_config.json")),
    ),
    (
        "每日运动与健康 液态玻璃小组件",
        (
            os.path.join("health-widget", "widget_config.json"),
            os.path.join("health-glass-widget", "widget_config.json"),
        ),
    ),
)


class MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_long),
        ("y", ctypes.c_long),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class WINDOWPOS(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("hwndInsertAfter", ctypes.c_void_p),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
        ("flags", ctypes.c_uint),
    ]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


_LONG_PTR = ctypes.c_ssize_t

dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

dwmapi.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(MARGINS)]
dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.c_long

_GetWindowLongPtrW = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
_GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_GetWindowLongPtrW.restype = _LONG_PTR

_SetWindowLongPtrW = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
_SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, _LONG_PTR]
_SetWindowLongPtrW.restype = _LONG_PTR

_GetClassLongPtrW = getattr(user32, "GetClassLongPtrW", user32.GetClassLongW)
_GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_GetClassLongPtrW.restype = ctypes.c_size_t

_SetClassLongPtrW = getattr(user32, "SetClassLongPtrW", user32.SetClassLongW)
_SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_size_t]
_SetClassLongPtrW.restype = ctypes.c_size_t

user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL

user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL

_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumChildWindows.argtypes = [wintypes.HWND, _WNDENUMPROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL

user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND

user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND

user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = wintypes.BOOL

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR

user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR

user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL

user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
user32.SystemParametersInfoW.restype = wintypes.BOOL

user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL

user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.OpenInputDesktop.restype = wintypes.HANDLE

user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.CloseDesktop.restype = wintypes.BOOL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL

kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL

try:
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
except AttributeError:
    pass

try:
    user32.SetWindowCompositionAttribute.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWCOMPOSITIONATTRIBDATA)]
    user32.SetWindowCompositionAttribute.restype = wintypes.BOOL
except AttributeError:
    pass

kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD


def _hwnd_ptr(val: int) -> wintypes.HWND:
    if val < 0:
        return wintypes.HWND(ctypes.c_void_p(val).value)
    return wintypes.HWND(val)


def _dwm_set_int(hwnd: int, attr: int, value: int) -> int:
    val = ctypes.c_int(value)
    return dwmapi.DwmSetWindowAttribute(
        _hwnd_ptr(hwnd),
        wintypes.DWORD(attr),
        ctypes.byref(val),
        ctypes.sizeof(val),
    )


def _dwm_set_uint(hwnd: int, attr: int, value: int) -> int:
    val = ctypes.c_uint32(value)
    return dwmapi.DwmSetWindowAttribute(
        _hwnd_ptr(hwnd),
        wintypes.DWORD(attr),
        ctypes.byref(val),
        ctypes.sizeof(val),
    )


def get_idle_seconds() -> float:
    """Return seconds elapsed since the last keyboard or mouse input."""
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    now_ms = int(kernel32.GetTickCount()) & 0xFFFFFFFF
    last_ms = int(lii.dwTime) & 0xFFFFFFFF
    diff_ms = (now_ms - last_ms) & 0xFFFFFFFF
    return diff_ms / 1000.0


def is_workstation_locked() -> bool:
    """Return True when Windows lock screen / secure desktop is active."""
    try:
        DESKTOP_SWITCHDESKTOP = 0x0100
        hdesk = user32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
        if not hdesk:
            return True
        user32.CloseDesktop(hdesk)
        return False
    except Exception:
        return False


def is_windows_dark_mode() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            0,
            winreg.KEY_READ,
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return val == 0
    except Exception:
        return True


def set_clipboard_text(text: str) -> bool:
    """Copy Unicode text reliably to Windows clipboard even from unfocused frameless WebView2."""
    raw = (str(text or "") + "\0").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        return False
    hmem = None
    try:
        if not user32.EmptyClipboard():
            return False
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            hmem = None
            return False
        try:
            ctypes.memmove(ptr, raw, len(raw))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            hmem = None
            return False
        hmem = None
        return True
    finally:
        if hmem:
            kernel32.GlobalFree(hmem)
        user32.CloseClipboard()


def apply_per_pixel_glass(hwnd: int) -> dict:
    """Configure true Per-Pixel Alpha frameless transparency with ZERO external drop shadow."""
    result = {"per_pixel_alpha": False, "shadow_disabled": False}
    if not hwnd:
        return result

    try:
        cls_style = _GetClassLongPtrW(_hwnd_ptr(hwnd), GCL_STYLE)
        if cls_style & CS_DROPSHADOW:
            _SetClassLongPtrW(_hwnd_ptr(hwnd), GCL_STYLE, cls_style & (~CS_DROPSHADOW))
    except Exception:
        pass

    if hasattr(user32, "SetWindowCompositionAttribute"):
        try:
            accent = ACCENT_POLICY()
            accent.AccentState = ACCENT_DISABLED
            accent.AccentFlags = 0
            accent.GradientColor = 0
            data = WINDOWCOMPOSITIONATTRIBDATA()
            data.Attribute = WCA_ACCENT_POLICY
            data.Data = ctypes.addressof(accent)
            data.SizeOfData = ctypes.sizeof(accent)
            user32.SetWindowCompositionAttribute(_hwnd_ptr(hwnd), ctypes.byref(data))
        except Exception:
            pass

    _dwm_set_int(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND)
    _dwm_set_uint(hwnd, DWMWA_BORDER_COLOR, DWMWA_COLOR_NONE)
    hr_nc = int(_dwm_set_int(hwnd, DWMWA_NCRENDERING_POLICY, DWMNCRP_USEWINDOWSTYLE))
    result["shadow_disabled"] = hr_nc == 0

    margins = MARGINS(-1, -1, -1, -1)
    hr_ext = int(dwmapi.DwmExtendFrameIntoClientArea(_hwnd_ptr(hwnd), ctypes.byref(margins)))
    result["per_pixel_alpha"] = hr_ext == 0
    return result


def hide_from_taskbar_and_alttab(hwnd: int) -> None:
    if not hwnd:
        return
    ex_style = _GetWindowLongPtrW(_hwnd_ptr(hwnd), GWL_EXSTYLE)
    new_style = (ex_style | WS_EX_TOOLWINDOW) & (~WS_EX_APPWINDOW)
    if new_style != ex_style:
        _SetWindowLongPtrW(_hwnd_ptr(hwnd), GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            _hwnd_ptr(hwnd),
            None,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )


def configure_topmost_noactivate_popup(hwnd: int) -> None:
    """Make reminder popup always-on-top, hidden from taskbar/Alt-Tab, and never steal keyboard focus."""
    if not hwnd:
        return
    ex_style = _GetWindowLongPtrW(_hwnd_ptr(hwnd), GWL_EXSTYLE)
    new_style = (ex_style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST) & (~WS_EX_APPWINDOW)
    if new_style != ex_style:
        _SetWindowLongPtrW(_hwnd_ptr(hwnd), GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            _hwnd_ptr(hwnd),
            _hwnd_ptr(HWND_TOPMOST),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )


def align_webview_child_windows(hwnd: int) -> int:
    """Reset any drifted Chromium Intermediate D3D Window child back to (0, 0) in its parent."""
    if not hwnd:
        return 0
    children = []

    def _collect(child, _lparam):
        children.append(int(child))
        return True

    try:
        user32.EnumChildWindows(_hwnd_ptr(hwnd), _WNDENUMPROC(_collect), 0)
    except Exception:
        return 0

    aligned = 0
    buf = ctypes.create_unicode_buffer(128)
    for child in children:
        try:
            if not user32.GetClassNameW(_hwnd_ptr(child), buf, len(buf)):
                continue
            if buf.value != "Intermediate D3D Window":
                continue
            parent = user32.GetParent(_hwnd_ptr(child))
            if not parent:
                continue
            origin = POINT(0, 0)
            if not user32.ClientToScreen(_hwnd_ptr(int(parent)), ctypes.byref(origin)):
                continue
            rect = RECT()
            if not user32.GetWindowRect(_hwnd_ptr(child), ctypes.byref(rect)):
                continue
            if rect.left != origin.x or rect.top != origin.y:
                user32.SetWindowPos(
                    _hwnd_ptr(child),
                    None,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
                )
                aligned += 1
        except Exception:
            continue
    return aligned


def show_topmost_noactivate(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    if not hwnd:
        return
    user32.SetWindowPos(
        _hwnd_ptr(hwnd),
        _hwnd_ptr(HWND_TOPMOST),
        int(x),
        int(y),
        int(w),
        int(h),
        SWP_NOACTIVATE | SWP_SHOWWINDOW,
    )
    user32.ShowWindow(_hwnd_ptr(hwnd), SW_SHOWNOACTIVATE)
    align_webview_child_windows(hwnd)


def hide_window(hwnd: int) -> None:
    if not hwnd:
        return
    user32.ShowWindow(_hwnd_ptr(hwnd), SW_HIDE)


def pin_to_desktop_bottom(hwnd: int) -> None:
    if not hwnd:
        return
    user32.SetWindowPos(
        _hwnd_ptr(hwnd),
        _hwnd_ptr(HWND_NOTOPMOST),
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
    )
    user32.SetWindowPos(
        _hwnd_ptr(hwnd),
        _hwnd_ptr(HWND_BOTTOM),
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
    )


def show_window_at_bottom(hwnd: int) -> None:
    if not hwnd:
        return
    pin_to_desktop_bottom(hwnd)
    user32.ShowWindow(_hwnd_ptr(hwnd), SW_SHOWNOACTIVATE)
    pin_to_desktop_bottom(hwnd)
    align_webview_child_windows(hwnd)


def get_cursor_pos():
    pt = POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def get_window_rect(hwnd: int):
    r = RECT()
    if hwnd and user32.GetWindowRect(_hwnd_ptr(hwnd), ctypes.byref(r)):
        return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    return 0, 0, 0, 0


def is_desktop_foreground() -> bool:
    """Return True when the Windows desktop shell (Progman / WorkerW) has foreground focus."""
    try:
        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        buf = ctypes.create_unicode_buffer(128)
        if not user32.GetClassNameW(_hwnd_ptr(int(fg)), buf, len(buf)):
            return False
        return buf.value in ("Progman", "WorkerW")
    except Exception:
        return False


def set_window_bounds(hwnd: int, x: int, y: int, w: int, h: int) -> bool:
    if not hwnd:
        return False
    return bool(
        user32.SetWindowPos(
            _hwnd_ptr(hwnd),
            _hwnd_ptr(HWND_BOTTOM),
            int(x),
            int(y),
            int(w),
            int(h),
            SWP_NOACTIVATE,
        )
    )


def get_primary_work_area():
    rect = RECT()
    SPI_GETWORKAREA = 0x0030
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def get_monitor_work_area_for_point(x: int, y: int):
    MONITOR_DEFAULTTONEAREST = 2
    hmon = user32.MonitorFromPoint(POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
    if hmon:
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return int(r.left), int(r.top), int(r.right), int(r.bottom)
    return get_primary_work_area()


def get_monitor_bounds_for_window(hwnd: int, *, work_only=False):
    if hwnd:
        MONITOR_DEFAULTTONEAREST = 2
        hmon = user32.MonitorFromWindow(_hwnd_ptr(hwnd), MONITOR_DEFAULTTONEAREST)
        if hmon:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork if work_only else mi.rcMonitor
                return int(r.left), int(r.top), int(r.right), int(r.bottom)
    return get_primary_work_area()


def get_monitor_work_area_for_window(hwnd: int):
    return get_monitor_bounds_for_window(hwnd, work_only=True)


def get_virtual_screen_bounds():
    x = user32.GetSystemMetrics(76)
    y = user32.GetSystemMetrics(77)
    w = user32.GetSystemMetrics(78)
    h = user32.GetSystemMetrics(79)
    return x, y, x + w, y + h


def get_dpi_scale(hwnd: int) -> float:
    try:
        dpi = user32.GetDpiForWindow(_hwnd_ptr(hwnd))
        if dpi and dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def clamp_position_to_work_area(x: int, y: int, width: int, height: int, work_area=None):
    if work_area is None:
        ml, mt, mr, mb = get_primary_work_area()
    else:
        ml, mt, mr, mb = work_area
    max_x = max(ml, mr - width)
    max_y = max(mt, mb - height)
    cx = max(ml, min(int(x), max_x))
    cy = max(mt, min(int(y), max_y))
    return int(cx), int(cy)


def token_window_rect():
    hwnd = user32.FindWindowW(None, "AI Token 液态玻璃小组件")
    if hwnd and user32.IsWindowVisible(hwnd):
        rect = get_window_rect(hwnd)
        if rect[2] > 0 and rect[3] > 0:
            return rect
    return None


def monitor_bounds(x, y):
    monitor = user32.MonitorFromPoint(POINT(int(x), int(y)), 2)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        r = info.rcMonitor
        return r.left, r.top, r.right, r.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def compact_position(x, y, w, h, wa):
    l, t, r, b = wa
    if x >= r or y >= b or x + w <= l or y + h <= t:
        return clamp_position_to_work_area(x, y, w, h, wa)
    return x, y


def lookup_peer(title, paths, scale, api, read_rect):
    hwnd = api.FindWindowW(None, title)
    if hwnd and api.IsWindowVisible(hwnd):
        rect = read_rect(hwnd)
        if min(rect[2:]) > 0:
            return rect
    for path in paths:
        try:
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
            values = data["x"], data["y"], data.get("compact_width", 252), data.get("compact_height", 276)
            if any(isinstance(v, bool) for v in values):
                continue
            rect = tuple(round(float(v) * scale) for v in values)
            if min(rect[2:]) > 0:
                return rect
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            continue
    return None


def get_health_rect(scale, base=APP_ROOT, api=None, read_rect=None):
    title, _ = PEER_SPECS[1]
    paths = (
        os.path.join(base, "health-widget", "widget_config.json"),
        os.path.join(base, "..", "health-glass-widget", "widget_config.json"),
    )
    return lookup_peer(title, paths, scale, api or user32, read_rect or get_window_rect)


def get_peer_rects(scale: float) -> list[tuple[int, int, int, int]]:
    """Standalone DDL companion lookup. Managed cards use the host registry."""
    result = []
    for title, candidates in PEER_SPECS:
        paths = (os.path.join(APP_ROOT, rel) for rel in candidates)
        rect = lookup_peer(title, paths, scale, user32, get_window_rect)
        if rect:
            result.append(rect)
    return result


def _normalize_peers(peer_rects) -> list[tuple[int, int, int, int]]:
    if not peer_rects:
        return []
    if (
        isinstance(peer_rects, (tuple, list))
        and len(peer_rects) == 4
        and all(isinstance(v, (int, float)) for v in peer_rects)
    ):
        return [tuple(int(v) for v in peer_rects)]
    out = []
    for r in peer_rects:
        if r and len(r) == 4:
            out.append(tuple(int(v) for v in r))
    return out


def compute_expanded_rect(compact_rect, exp_size, work_area, peer_rects=None, gap=14, *, peer_rect=None):
    """Multi-card aware expanded placement. All inputs use identical coordinate units (physical or logical)."""
    x, y, w, h = compact_rect
    left, top, right, bottom = work_area
    ew, eh = min(exp_size[0], right - left), min(exp_size[1], bottom - top)
    xs = (x, x + w - ew)
    ys = (y, y + h - eh)

    def clamp(a, b):
        return clamp_position_to_work_area(a, b, ew, eh, work_area)

    nx, ny = clamp(xs[x + ew > right], ys[y + eh > bottom])
    # Legacy single-rectangle callers keep their natural anchor when already clear.
    if peer_rect is not None:
        peer_rects = peer_rect
    peers = _normalize_peers(peer_rects)
    single = len(peers) == 1 and isinstance(peer_rects, tuple)
    if not peers:
        return nx, ny, ew, eh

    candidates = [(nx, ny)]
    candidates.extend(clamp(a, b) for a in xs for b in ys)
    y_anchors = list(ys)
    x_anchors = list(xs)
    for px, py, pw, ph in peers:
        y_anchors.extend((py, py + ph - eh))
        x_anchors.extend((px, px + pw - ew))

    for px, py, pw, ph in peers:
        pr, pb = px + pw, py + ph
        for a in (px - gap - ew, pr + gap):
            candidates.extend(clamp(a, b) for b in y_anchors)
        for b in (py - gap - eh, pb + gap):
            candidates.extend(clamp(a, b) for a in x_anchors)

    candidates.extend((a, b) for a in (left, right - ew) for b in (top, bottom - eh))
    deduped = list(dict.fromkeys(candidates))

    def score(pos):
        a, b = pos
        direct_overlap = 0
        padded_overlap = 0
        for px, py, pw, ph in peers:
            pr, pb = px + pw, py + ph
            dx = max(0, min(a + ew, pr) - max(a, px))
            dy = max(0, min(b + eh, pb) - max(b, py))
            direct_overlap += dx * dy
            pdx = max(0, min(a + ew, pr + gap) - max(a, px - gap))
            pdy = max(0, min(b + eh, pb + gap) - max(b, py - gap))
            padded_overlap += pdx * pdy
        return direct_overlap, 0 if single else padded_overlap, (a - nx) ** 2 + (b - ny) ** 2

    best_a, best_b = min(deduped, key=score)
    return best_a, best_b, ew, eh


def get_autostart_enabled(script_path=APP_SCRIPT, value_name=RUN_VALUE_NAME, registry=None) -> bool:
    reg = registry if registry is not None else winreg
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, reg.KEY_READ) as key:
            val, _ = reg.QueryValueEx(key, value_name)
            match = re.fullmatch(r'\s*(?:"([^"]+)"|(\S+))\s+(?:"([^"]+)"|(\S+))\s*', val)
            if not match:
                return False
            exe, script = match[1] or match[2], match[3] or match[4]
            expected = os.path.abspath(script_path)
            return (
                os.path.isabs(exe)
                and os.path.isfile(exe)
                and os.path.basename(exe).lower() in ("python.exe", "pythonw.exe")
                and os.path.isabs(script)
                and os.path.normcase(os.path.normpath(script)) == os.path.normcase(expected)
            )
    except FileNotFoundError:
        return False
    except Exception:
        return False


def cleanup_legacy_autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            for name in LEGACY_NAMES:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def set_autostart_enabled(enabled: bool, script_path=APP_SCRIPT, value_name=RUN_VALUE_NAME) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                py_dir = os.path.dirname(sys.executable)
                pythonw = os.path.join(py_dir, "pythonw.exe")
                exe = pythonw if os.path.isfile(pythonw) else sys.executable
                cmd = f'"{exe}" "{os.path.abspath(script_path)}"'
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, value_name)
                except FileNotFoundError:
                    pass
        if enabled and value_name == RUN_VALUE_NAME:
            return cleanup_legacy_autostart()
        return True
    except Exception:
        return False


class SingleInstanceLock:
    """Hold a named mutex for the lifetime of the host."""

    def __init__(self, name="Local\\DeskWidgets_Unified_SingleInstance_v1"):
        self.name = name
        self.handle = None

    def acquire(self) -> bool:
        ctypes.set_last_error(0)
        self.handle = kernel32.CreateMutexW(None, False, self.name)
        err = ctypes.get_last_error()
        ERROR_ALREADY_EXISTS = 183
        if not self.handle:
            return False
        if err == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(self.handle)
            self.handle = None
            return False
        return True

    def release(self):
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


def attach_desktop_bottom_hook(form):
    """Subclass WinForms HWND to intercept WM_WINDOWPOSCHANGING and lock Z-order permanently to HWND_BOTTOM."""
    import System.Windows.Forms as WinForms

    class DesktopBottomHook(WinForms.NativeWindow):
        def WndProc(self, m):
            if m.Msg == WM_WINDOWPOSCHANGING:
                try:
                    ptr = int(m.LParam.ToInt64())
                    if ptr:
                        wp = ctypes.cast(ptr, ctypes.POINTER(WINDOWPOS)).contents
                        if not (wp.flags & SWP_NOZORDER):
                            wp.hwndInsertAfter = HWND_BOTTOM
                except Exception:
                    pass
            super().WndProc(m)

    hook = DesktopBottomHook()
    hook.AssignHandle(form.Handle)
    return hook
