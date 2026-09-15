"""Hook thread: low-level mouse/keyboard hooks, WinEvent hooks and hotkeys.

Windows requires hooks to be installed from, and serviced by, a thread that
pumps a message loop. `HookThread` owns such a loop for the whole app
lifetime. Global hotkeys (RegisterHotKey) are registered on it at startup;
the observation hooks are (un)installed on demand via thread messages so no
global input hook exists while not recording.

Callbacks do the absolute minimum (timestamp + enqueue): Windows silently
removes low-level hooks whose callback is slow.
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time

from . import win32
from .keyboard import parse_shortcut
from .windows import (
    CHILDID_SELF,
    EVENT_OBJECT_DESTROY,
    EVENT_OBJECT_NAMECHANGE,
    EVENT_SYSTEM_FOREGROUND,
    EVENT_SYSTEM_MINIMIZEEND,
    OBJID_WINDOW,
)

WM_INSTALL = win32.WM_APP + 1
WM_UNINSTALL = win32.WM_APP + 2

# Raw event kinds pushed onto the queue as (perf_time, kind, payload).
RAW_MOUSE_MOVE = "mm"
RAW_MOUSE_BUTTON = "mb"
RAW_MOUSE_WHEEL = "mw"
RAW_KEY = "kb"
RAW_WINEVENT = "we"


class HookThread(threading.Thread):
    def __init__(self, shortcuts: dict[str, str] | None = None) -> None:
        super().__init__(name="floatklapper-hooks", daemon=True)
        self.queue: queue.Queue = queue.Queue()
        self.hotkeys: queue.Queue = queue.Queue()
        self.shortcuts = shortcuts or {}
        self.registered_shortcuts: dict[str, str] = {}
        self.failed_shortcuts: dict[str, str] = {}
        self.thread_id: int | None = None
        self._ready = threading.Event()
        self._installed = False
        self._hooks: list = []
        self._winevent_hooks: list = []
        self._procs: list = []  # keep ctypes callbacks alive
        self._hotkey_ids: dict[int, str] = {}
        self.capturing = threading.Event()

    # ------------------------------------------------------------ public
    def start(self) -> None:  # type: ignore[override]
        super().start()
        self._ready.wait(5.0)

    def install(self) -> None:
        self.capturing.set()
        self._post(WM_INSTALL)

    def uninstall(self) -> None:
        self.capturing.clear()
        self._post(WM_UNINSTALL)

    def stop(self) -> None:
        self.capturing.clear()
        self._post(win32.WM_QUIT)

    def _post(self, msg: int) -> bool:
        if self.thread_id is None:
            return False
        return bool(win32.user32.PostThreadMessageW(self.thread_id, msg, 0, 0))

    # ---------------------------------------------------------- callbacks
    def _mouse_proc(self, code, wparam, lparam):
        try:
            if code >= 0 and self.capturing.is_set():
                self._on_mouse(wparam, lparam)
        except Exception:  # never let an error drop the hook chain
            pass
        return win32.user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, wparam, lparam):
        if True:
            t = time.perf_counter()
            info = ctypes.cast(lparam, ctypes.POINTER(win32.MSLLHOOKSTRUCT)).contents
            x, y = info.pt.x, info.pt.y
            msg = int(wparam)
            if msg == win32.WM_MOUSEMOVE:
                self.queue.put((t, RAW_MOUSE_MOVE, (x, y)))
            elif msg in win32.MOUSE_BUTTON_MESSAGES:
                button, down = win32.MOUSE_BUTTON_MESSAGES[msg]
                self.queue.put((t, RAW_MOUSE_BUTTON, (button, down, x, y)))
            elif msg in (win32.WM_XBUTTONDOWN, win32.WM_XBUTTONUP):
                which = (info.mouseData >> 16) & 0xFFFF
                button = "x1" if which == 1 else "x2"
                self.queue.put((t, RAW_MOUSE_BUTTON, (button, msg == win32.WM_XBUTTONDOWN, x, y)))
            elif msg in (win32.WM_MOUSEWHEEL, win32.WM_MOUSEHWHEEL):
                delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                self.queue.put((t, RAW_MOUSE_WHEEL, (x, y, delta, msg == win32.WM_MOUSEHWHEEL)))

    def _keyboard_proc(self, code, wparam, lparam):
        try:
            if code >= 0 and self.capturing.is_set():
                t = time.perf_counter()
                info = ctypes.cast(lparam, ctypes.POINTER(win32.KBDLLHOOKSTRUCT)).contents
                msg = int(wparam)
                down = msg in (win32.WM_KEYDOWN, win32.WM_SYSKEYDOWN)
                # Only the virtual-key code and modifier state leave this callback;
                # the tracker discards everything that is not structural.
                self.queue.put((t, RAW_KEY, (int(info.vkCode), down, win32.modifier_state())))
        except Exception:
            pass
        return win32.user32.CallNextHookEx(None, code, wparam, lparam)

    def _winevent_proc(self, hook, event, hwnd, id_object, id_child, thread_id, event_time):
        # Cursor/caret location changes and child-object events are the bulk
        # of the traffic; drop them here rather than queueing them.
        try:
            if hwnd and id_object == OBJID_WINDOW and id_child == CHILDID_SELF and self.capturing.is_set():
                self.queue.put((time.perf_counter(), RAW_WINEVENT, (int(event), int(hwnd), OBJID_WINDOW, CHILDID_SELF)))
        except Exception:
            pass

    # --------------------------------------------------------------- loop
    def run(self) -> None:
        self.thread_id = win32.kernel32.GetCurrentThreadId()
        msg = win32.MSG()
        # Force creation of this thread's message queue before anyone posts to it.
        win32.user32.PeekMessageW(ctypes.byref(msg), None, win32.WM_USER, win32.WM_USER, win32.PM_NOREMOVE)
        try:
            self._register_hotkeys()
        except Exception as exc:
            self.failed_shortcuts["*"] = repr(exc)
        self._ready.set()
        try:
            while True:
                rc = win32.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if rc <= 0:
                    break
                try:
                    if msg.message == WM_INSTALL:
                        self._install_hooks()
                    elif msg.message == WM_UNINSTALL:
                        self._uninstall_hooks()
                    elif msg.message == win32.WM_HOTKEY:
                        name = self._hotkey_ids.get(int(msg.wParam))
                        if name:
                            self.hotkeys.put((time.perf_counter(), name))
                    else:
                        win32.user32.TranslateMessage(ctypes.byref(msg))
                        win32.user32.DispatchMessageW(ctypes.byref(msg))
                except Exception:
                    continue
        finally:
            self._uninstall_hooks()
            for hk_id in list(self._hotkey_ids):
                win32.user32.UnregisterHotKey(None, hk_id)

    def _register_hotkeys(self) -> None:
        next_id = 1
        for name, spec in self.shortcuts.items():
            parsed = parse_shortcut(spec) if spec else None
            if parsed is None:
                if spec:
                    self.failed_shortcuts[name] = f"unparseable shortcut {spec!r}"
                continue
            mods, vk = parsed
            flags = win32.MOD_NOREPEAT
            for m in mods:
                flags |= win32.MOD_FLAGS[m]
            if win32.user32.RegisterHotKey(None, next_id, flags, vk):
                self._hotkey_ids[next_id] = name
                self.registered_shortcuts[name] = spec
                next_id += 1
            else:
                self.failed_shortcuts[name] = f"RegisterHotKey failed for {spec!r} (already in use?)"

    def _install_hooks(self) -> None:
        if self._installed:
            return
        mouse_proc = win32.HOOKPROC(self._mouse_proc)
        key_proc = win32.HOOKPROC(self._keyboard_proc)
        winevent_proc = win32.WINEVENTPROC(self._winevent_proc)
        self._procs = [mouse_proc, key_proc, winevent_proc]
        module = win32.kernel32.GetModuleHandleW(None)
        for hook_id, proc in ((win32.WH_MOUSE_LL, mouse_proc), (win32.WH_KEYBOARD_LL, key_proc)):
            h = win32.user32.SetWindowsHookExW(hook_id, proc, module, 0)
            if h:
                self._hooks.append(h)
        # One hook for the system range (foreground, move/size, minimize) and
        # one for the object range (destroy..namechange; CREATE is deliberately
        # excluded as it fires for every child control). Own-process events
        # are kept so Sidecar's own windows can be tagged, not hidden.
        for lo, hi in ((EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_MINIMIZEEND), (EVENT_OBJECT_DESTROY, EVENT_OBJECT_NAMECHANGE)):
            h = win32.user32.SetWinEventHook(lo, hi, None, winevent_proc, 0, 0, win32.WINEVENT_OUTOFCONTEXT)
            if h:
                self._winevent_hooks.append(h)
        self._installed = True

    def _uninstall_hooks(self) -> None:
        if not self._installed:
            return
        for h in self._hooks:
            win32.user32.UnhookWindowsHookEx(h)
        for h in self._winevent_hooks:
            win32.user32.UnhookWinEvent(h)
        self._hooks.clear()
        self._winevent_hooks.clear()
        self._procs.clear()
        self._installed = False
