"""Thin ctypes wrappers over the Win32 APIs FloatKlapper needs.

Everything here is Windows-only; the module imports on other platforms but
`WindowQuery` and the hook helpers will not work there. No third-party
package is required (pywin32 is deliberately not used).
"""

from __future__ import annotations

import ctypes
import os
import platform
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
    except OSError:  # pragma: no cover
        shcore = None
else:  # pragma: no cover
    user32 = kernel32 = dwmapi = shcore = None

_FUNCTYPE = ctypes.WINFUNCTYPE if IS_WINDOWS else ctypes.CFUNCTYPE

# ---------------------------------------------------------------- constants
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_APP = 0x8000
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x020B, 0x020C
WM_MOUSEHWHEEL = 0x020E
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105

MOUSE_BUTTON_MESSAGES = {
    WM_LBUTTONDOWN: ("left", True), WM_LBUTTONUP: ("left", False),
    WM_RBUTTONDOWN: ("right", True), WM_RBUTTONUP: ("right", False),
    WM_MBUTTONDOWN: ("middle", True), WM_MBUTTONUP: ("middle", False),
}

WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
MOD_FLAGS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "shift": MOD_SHIFT, "win": MOD_WIN}

GA_ROOT = 2
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_VISIBLE = 0x10000000
WS_EX_TOOLWINDOW = 0x00000080
SW_SHOWNORMAL, SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED = 1, 2, 3
DWMWA_CLOAKED = 14
DWMWA_EXTENDED_FRAME_BOUNDS = 9
MONITOR_DEFAULTTONEAREST = 2
MONITORINFOF_PRIMARY = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WM_USER = 0x0400
PM_NOREMOVE = 0
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SM_CXDRAG, SM_CYDRAG, SM_CXDOUBLECLK, SM_CYDOUBLECLK = 68, 69, 36, 37
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
MDT_EFFECTIVE_DPI = 0
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

# ---------------------------------------------------------------- structs
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    def as_xywh(self) -> list[int]:
        return [self.left, self.top, self.right - self.left, self.bottom - self.top]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", POINT),
        ("ptMaxPosition", POINT),
        ("rcNormalPosition", RECT),
    ]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


HOOKPROC = _FUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
WINEVENTPROC = _FUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD
)
MONITORENUMPROC = _FUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)
WNDENUMPROC = _FUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

if IS_WINDOWS:
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.CallNextHookEx.restype = LRESULT
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.SetWinEventHook.restype = wintypes.HANDLE
    user32.SetWinEventHook.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD
    ]
    user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [POINT]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.InternalGetWindowText.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
    user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    try:
        user32.GetDpiForWindow.restype = wintypes.UINT
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    except AttributeError:  # pragma: no cover
        pass
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetDoubleClickTime.restype = wintypes.UINT
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    if shcore is not None:
        try:
            shcore.GetDpiForMonitor.argtypes = [wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)]
            shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        except AttributeError:  # pragma: no cover
            pass
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    except AttributeError:  # pragma: no cover
        pass


# ---------------------------------------------------------------- process
def set_dpi_awareness() -> str:
    """Make the process per-monitor-v2 DPI aware so all coordinates are physical pixels.

    Returns the awareness actually in effect (the calls fail harmlessly when an
    exe manifest already set it), queried back from Windows.
    """
    if not IS_WINDOWS:
        return "n/a"
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
    except (AttributeError, OSError):
        try:
            if shcore:
                shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            try:
                user32.SetProcessDPIAware()
            except (AttributeError, OSError):
                pass
    return current_dpi_awareness()


def current_dpi_awareness() -> str:
    if not IS_WINDOWS:
        return "n/a"
    try:
        user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.GetAwarenessFromDpiAwarenessContext.restype = ctypes.c_int
        ctx = user32.GetThreadDpiAwarenessContext()
        awareness = user32.GetAwarenessFromDpiAwarenessContext(ctx)
        if awareness == 2:
            try:
                user32.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                if user32.AreDpiAwarenessContextsEqual(ctx, ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)):
                    return "perMonitorV2"
            except (AttributeError, OSError):
                pass
            return "perMonitor"
        return {0: "unaware", 1: "system"}.get(awareness, "unknown")
    except (AttributeError, OSError):
        pass
    try:
        value = ctypes.c_int(0)
        if shcore and shcore.GetProcessDpiAwareness(None, ctypes.byref(value)) == 0:
            return {0: "unaware", 1: "system", 2: "perMonitor"}.get(value.value, "unknown")
    except (AttributeError, OSError):
        pass
    return "unknown"


def windows_version() -> dict:
    info = {"platform": platform.system(), "release": platform.release(), "version": platform.version()}
    if IS_WINDOWS:
        try:
            wv = sys.getwindowsversion()
            info.update({"major": wv.major, "minor": wv.minor, "build": wv.build})
        except AttributeError:  # pragma: no cover
            pass
    return info


def system_metric(index: int) -> int:
    return int(user32.GetSystemMetrics(index)) if IS_WINDOWS else 0


def double_click_time_s() -> float:
    return (user32.GetDoubleClickTime() / 1000.0) if IS_WINDOWS else 0.5


def drag_threshold_px() -> int:
    if not IS_WINDOWS:
        return 5
    return max(system_metric(SM_CXDRAG), system_metric(SM_CYDRAG), 2)


def double_click_px() -> int:
    if not IS_WINDOWS:
        return 4
    return max(system_metric(SM_CXDOUBLECLK), system_metric(SM_CYDOUBLECLK), 2)


def modifier_state() -> set[str]:
    mods: set[str] = set()
    if not IS_WINDOWS:
        return mods
    if user32.GetAsyncKeyState(VK_CONTROL) & 0x8000:
        mods.add("ctrl")
    if user32.GetAsyncKeyState(VK_MENU) & 0x8000:
        mods.add("alt")
    if user32.GetAsyncKeyState(VK_SHIFT) & 0x8000:
        mods.add("shift")
    if (user32.GetAsyncKeyState(VK_LWIN) | user32.GetAsyncKeyState(VK_RWIN)) & 0x8000:
        mods.add("win")
    return mods


def cursor_pos() -> tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


# ---------------------------------------------------------------- monitors
def enum_monitors() -> list[dict]:
    """Monitor topology in virtual-screen physical pixels."""
    monitors: list[dict] = []
    if not IS_WINDOWS:
        return monitors

    def _cb(hmon, hdc, rect, lparam):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            dpi = 96
            if shcore:
                dx, dy = wintypes.UINT(), wintypes.UINT()
                try:
                    if shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                        dpi = int(dx.value)
                except (AttributeError, OSError):
                    pass
            monitors.append(
                {
                    "index": len(monitors),
                    "handle": int(hmon),
                    "device": mi.szDevice,
                    "bounds": mi.rcMonitor.as_xywh(),
                    "workArea": mi.rcWork.as_xywh(),
                    "primary": bool(mi.dwFlags & MONITORINFOF_PRIMARY),
                    "dpi": dpi,
                    "scale": round(dpi / 96.0, 3),
                }
            )
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
    return monitors


def virtual_screen() -> list[int]:
    if not IS_WINDOWS:
        return [0, 0, 0, 0]
    return [
        system_metric(SM_XVIRTUALSCREEN), system_metric(SM_YVIRTUALSCREEN),
        system_metric(SM_CXVIRTUALSCREEN), system_metric(SM_CYVIRTUALSCREEN),
    ]


def monitor_index_from_point(monitors: list[dict], x: int, y: int) -> int | None:
    if not IS_WINDOWS:
        return None
    hmon = user32.MonitorFromPoint(POINT(x, y), MONITOR_DEFAULTTONEAREST)
    for m in monitors:
        if m["handle"] == int(hmon or 0):
            return m["index"]
    return None


# ---------------------------------------------------------------- windows
class WindowQuery:
    """Facts about windows; the concrete `query` for WindowTracker."""

    def __init__(self, monitors: list[dict] | None = None, own_pid: int | None = None) -> None:
        self.own_pid = own_pid if own_pid is not None else os.getpid()
        self.monitors = monitors if monitors is not None else enum_monitors()
        self._monitor_by_handle = {m["handle"]: m["index"] for m in self.monitors}
        self._process_cache: dict[int, tuple[str | None, str | None]] = {}

    def refresh_monitors(self) -> None:
        self.monitors = enum_monitors()
        self._monitor_by_handle = {m["handle"]: m["index"] for m in self.monitors}

    # -- basic
    @staticmethod
    def is_top_level(hwnd: int) -> bool:
        return bool(hwnd) and int(user32.GetAncestor(hwnd, GA_ROOT) or 0) == int(hwnd)

    @staticmethod
    def root_window(hwnd: int) -> int:
        return int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd or 0)

    @staticmethod
    def foreground() -> int:
        return int(user32.GetForegroundWindow() or 0)

    @staticmethod
    def window_from_point(x: int, y: int) -> int:
        return int(user32.WindowFromPoint(POINT(x, y)) or 0)

    @staticmethod
    def pid_of(hwnd: int) -> int:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def title_of(self, hwnd: int, pid: int | None = None) -> str:
        if pid is None:
            pid = self.pid_of(hwnd)
        if pid == self.own_pid:
            # GetWindowText would SendMessage(WM_GETTEXT) to our own UI thread,
            # which may be busy; read the cached text without messaging.
            buf = ctypes.create_unicode_buffer(512)
            user32.InternalGetWindowText(hwnd, buf, 512)
            return buf.value
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    @staticmethod
    def class_of(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def process_of(self, pid: int) -> tuple[str | None, str | None]:
        """(exe name lower-case, full path) for a PID, cached."""
        if pid in self._process_cache:
            return self._process_cache[pid]
        name = path = None
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            try:
                size = wintypes.DWORD(1024)
                buf = ctypes.create_unicode_buffer(size.value)
                if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    path = buf.value
                    name = os.path.basename(path).lower()
            finally:
                kernel32.CloseHandle(handle)
        self._process_cache[pid] = (name, path)
        return name, path

    @staticmethod
    def is_cloaked(hwnd: int) -> bool:
        value = wintypes.DWORD(0)
        try:
            dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
        except OSError:
            return False
        return bool(value.value)

    @staticmethod
    def frame_bounds(hwnd: int) -> list[int] | None:
        rect = RECT()
        try:
            if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)) == 0:
                return rect.as_xywh()
        except OSError:
            pass
        return None

    @staticmethod
    def state_of(hwnd: int) -> str:
        if user32.IsIconic(hwnd):
            return "minimized"
        if user32.IsZoomed(hwnd):
            return "maximized"
        return "normal"

    def monitor_of(self, hwnd: int) -> int | None:
        hmon = int(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) or 0)
        return self._monitor_by_handle.get(hmon)

    @staticmethod
    def dpi_of(hwnd: int) -> int | None:
        try:
            return int(user32.GetDpiForWindow(hwnd)) or None
        except (AttributeError, OSError):
            return None

    def window_info(self, hwnd: int) -> dict | None:
        """Everything Klippa needs to know about a window at this instant."""
        if not hwnd or not user32.IsWindow(hwnd):
            return None
        pid = self.pid_of(hwnd)
        name, path = self.process_of(pid)
        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        client = RECT()
        client_xywh = None
        if user32.GetClientRect(hwnd, ctypes.byref(client)):
            origin = POINT(0, 0)
            user32.ClientToScreen(hwnd, ctypes.byref(origin))
            client_xywh = [origin.x, origin.y, client.right - client.left, client.bottom - client.top]
        return {
            "hwnd": int(hwnd),
            "title": self.title_of(hwnd, pid),
            "className": self.class_of(hwnd),
            "pid": pid,
            "process": name,
            "path": path,
            "bounds": rect.as_xywh(),
            "frame": self.frame_bounds(hwnd),
            "client": client_xywh,
            "state": self.state_of(hwnd),
            "monitor": self.monitor_of(hwnd),
            "dpi": self.dpi_of(hwnd),
            "visible": bool(user32.IsWindowVisible(hwnd)),
            "cloaked": self.is_cloaked(hwnd),
        }

    def target_at(self, x: int, y: int, own_pid: int) -> dict:
        """Compact description of the top-level window under a point."""
        hwnd = self.window_from_point(x, y)
        if not hwnd:
            return {"hwnd": 0, "sidecar": False}
        root = self.root_window(hwnd)
        pid = self.pid_of(root)
        name, _ = self.process_of(pid)
        return {
            "hwnd": root,
            "pid": pid,
            "process": name,
            "title": self.title_of(root, pid),
            "sidecar": pid == own_pid,
        }

    def sidecar_at(self, x: int, y: int, own_pid: int) -> bool:
        hwnd = self.window_from_point(x, y)
        return bool(hwnd) and self.pid_of(hwnd) == own_pid

    @staticmethod
    def enum_top_level() -> list[int]:
        result: list[int] = []

        def _cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd):
                result.append(int(hwnd))
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return result
