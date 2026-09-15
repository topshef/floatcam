"""Selected browser tab detection through Windows UI Automation (comtypes).

No browser extension is used. When a supported browser window is foreground
(or its title changes, a tab chord is pressed, the tab bar is clicked, or a
periodic sanity check is due) the detector inspects that window's UIA tree:

  * a depth-limited breadth-first walk from the window element finds the tab
    strip (ControlType.Tab) while skipping Document subtrees, so the web
    content tree is never traversed;
  * the selected TabItem is found with a SelectionItem.IsSelected condition;
  * the address bar (an Edit control whose name contains "address") is read
    through the Value pattern when `captureUrl` is enabled.

Elements are cached per window handle so later checks cost a couple of
cross-process calls. Any failure degrades gracefully: the window keeps its
ordinary title/geometry telemetry and a single `browser.uia.status` record
explains why tab detection is unavailable.

Requests are coalesced (latest wins per window) and rate limited, so the
detector never runs more than a few times per second.
"""

from __future__ import annotations

import queue
import threading
import time

BROWSERS = {
    "chrome.exe": "chrome",
    "msedge.exe": "edge",
    "firefox.exe": "firefox",
    "brave.exe": "brave",
    "vivaldi.exe": "vivaldi",
    "chromium.exe": "chromium",
    "opera.exe": "opera",
}

# UIA identifiers (UIAutomationClient.h)
UIA_ControlTypePropertyId = 30003
UIA_NamePropertyId = 30005
UIA_AutomationIdPropertyId = 30011
UIA_SelectionItemIsSelectedPropertyId = 30079
UIA_ValuePatternId = 10002
UIA_SelectionItemPatternId = 10010
UIA_EditControlTypeId = 50004
UIA_TabControlTypeId = 50018
UIA_TabItemControlTypeId = 50019
UIA_DocumentControlTypeId = 50030
UIA_PaneControlTypeId = 50033
TreeScope_Element, TreeScope_Children, TreeScope_Descendants = 1, 2, 4

MAX_DEPTH_TABSTRIP = 8
MAX_DEPTH_ADDRESS = 10
MAX_VISITED = 400


def browser_for_process(process_name: str | None) -> str | None:
    if not process_name:
        return None
    return BROWSERS.get(process_name.lower())


def looks_like_url(value: str | None) -> bool:
    if not value:
        return False
    v = value.strip()
    if " " in v or len(v) > 2048:
        return False
    return ("." in v or "/" in v or ":" in v) and not v.startswith("?")


class BrowserTabDetector(threading.Thread):
    """Worker thread; `emit(type, data)` must be thread-safe."""

    def __init__(self, emit, capture_url: bool = True, min_interval_s: float = 0.15) -> None:
        super().__init__(name="floatklapper-uia", daemon=True)
        self.emit = emit
        self.capture_url = capture_url
        self.min_interval_s = min_interval_s
        self._requests: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._uia = None
        self._walker = None
        self._cond_tabitem = None
        self._cond_selected = None
        self._tabstrip: dict[int, object] = {}
        self._address: dict[int, object] = {}
        self._last: dict[int, tuple] = {}
        self._failures: dict[int, int] = {}
        self._backoff_until: dict[int, float] = {}
        self._reported: set[int] = set()
        self.available: bool | None = None
        self.unavailable_reason: str | None = None

    # ------------------------------------------------------------ public
    def request(self, hwnd: int, browser: str, reason: str, pid: int | None = None, title: str | None = None) -> None:
        self._requests.put((hwnd, browser, reason, pid, title))

    def forget(self, hwnd: int) -> None:
        for d in (self._tabstrip, self._address, self._last, self._failures, self._backoff_until):
            d.pop(hwnd, None)
        self._reported.discard(hwnd)

    def stop(self) -> None:
        self._stop.set()
        self._requests.put(None)

    # -------------------------------------------------------------- init
    def _init_uia(self) -> bool:
        try:
            import sys

            # comtypes initialises COM on the importing thread using this flag;
            # 0 = COINIT_MULTITHREADED, the recommended apartment for UIA clients.
            if "comtypes" not in sys.modules:
                sys.coinit_flags = 0  # type: ignore[attr-defined]
            import comtypes
            import comtypes.client

            try:
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            except OSError:
                pass  # already initialised on this thread (e.g. by the import)
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as UIAC  # type: ignore

            self._UIAC = UIAC
            self._uia = comtypes.CoCreateInstance(
                UIAC.CUIAutomation._reg_clsid_, interface=UIAC.IUIAutomation, clsctx=comtypes.CLSCTX_INPROC_SERVER
            )
            self._walker = self._uia.ControlViewWalker
            self._cond_tabitem = self._uia.CreatePropertyCondition(UIA_ControlTypePropertyId, UIA_TabItemControlTypeId)
            self._cond_selected = self._uia.CreateAndCondition(
                self._cond_tabitem,
                self._uia.CreatePropertyCondition(UIA_SelectionItemIsSelectedPropertyId, True),
            )
            self.available = True
            return True
        except Exception as exc:  # comtypes missing, COM failure...
            self.available = False
            self.unavailable_reason = f"{type(exc).__name__}: {exc}"
            self.emit("browser.uia.status", {"status": "unavailable", "reason": self.unavailable_reason})
            return False

    # -------------------------------------------------------------- loop
    def run(self) -> None:
        if not self._init_uia():
            # Drain requests so callers never block; nothing else to do.
            while not self._stop.is_set():
                item = self._requests.get()
                if item is None:
                    break
            return
        last_run = 0.0
        while not self._stop.is_set():
            item = self._requests.get()
            if item is None:
                break
            # Debounce: wait briefly, then coalesce everything queued (latest wins per hwnd).
            wait = self.min_interval_s - (time.monotonic() - last_run)
            if wait > 0:
                time.sleep(wait)
            batch: dict[int, tuple] = {item[0]: item}
            try:
                while True:
                    more = self._requests.get_nowait()
                    if more is None:
                        self._stop.set()
                        break
                    batch[more[0]] = more
            except queue.Empty:
                pass
            for hwnd, (_, browser, reason, pid, title) in batch.items():
                self._check(hwnd, browser, reason, pid, title)
            last_run = time.monotonic()
        try:
            import comtypes

            comtypes.CoUninitialize()
        except Exception:
            pass

    # ------------------------------------------------------------ checks
    def _check(self, hwnd: int, browser: str, reason: str, pid: int | None, title: str | None) -> None:
        now = time.monotonic()
        if self._backoff_until.get(hwnd, 0.0) > now:
            return
        try:
            result = self._inspect(hwnd)
        except Exception as exc:
            self._tabstrip.pop(hwnd, None)
            self._address.pop(hwnd, None)
            self._failures[hwnd] = self._failures.get(hwnd, 0) + 1
            if self._failures[hwnd] >= 3:
                self._backoff_until[hwnd] = now + 30.0
                if hwnd not in self._reported:
                    self._reported.add(hwnd)
                    self.emit(
                        "browser.uia.status",
                        {"status": "failed", "browser": browser, "hwnd": hwnd, "reason": f"{type(exc).__name__}: {exc}"},
                    )
            return
        self._failures[hwnd] = 0
        if result is None:
            if hwnd not in self._reported:
                self._reported.add(hwnd)
                self.emit(
                    "browser.uia.status",
                    {"status": "noTabStrip", "browser": browser, "hwnd": hwnd, "reason": "tab strip not found in UIA tree"},
                )
            return
        key = (result["tabTitle"], result["tabIndex"], result.get("url"))
        if self._last.get(hwnd) == key and reason not in ("foreground",):
            return
        self._last[hwnd] = key
        data = {"browser": browser, "hwnd": hwnd, "pid": pid, "windowTitle": title, "method": "uia", "reason": reason}
        data.update(result)
        self.emit("browser.tab.selected", data)

    def _inspect(self, hwnd: int) -> dict | None:
        root = self._uia.ElementFromHandle(hwnd)
        tabstrip = self._tabstrip.get(hwnd)
        if tabstrip:
            try:
                tabstrip.CurrentControlType  # stale element check
            except Exception:
                tabstrip = None
        if not tabstrip:
            tabstrip = self._find_first(root, lambda ct, name: ct == UIA_TabControlTypeId, MAX_DEPTH_TABSTRIP)
            if not tabstrip:
                return None
            self._tabstrip[hwnd] = tabstrip

        selected = tabstrip.FindFirst(TreeScope_Children, self._cond_selected)
        if not selected:
            selected = tabstrip.FindFirst(TreeScope_Descendants, self._cond_selected)
        if not selected:
            return None
        tabs = tabstrip.FindAll(TreeScope_Children, self._cond_tabitem)
        count = tabs.Length if tabs else None
        index = None
        if tabs:
            for i in range(tabs.Length):
                if self._uia.CompareElements(tabs.GetElement(i), selected):
                    index = i
                    break
        result = {
            "tabTitle": selected.CurrentName,
            "tabIndex": index,
            "tabCount": count,
            "tabAutomationId": selected.CurrentAutomationId or None,
        }
        if self.capture_url:
            url = self._read_url(hwnd, root)
            if url:
                result["url"] = url
        return result

    def _read_url(self, hwnd: int, root) -> str | None:
        edit = self._address.get(hwnd)
        if edit:
            try:
                edit.CurrentControlType
            except Exception:
                edit = None
        if not edit:
            edit = self._find_first(
                root,
                lambda ct, name: ct == UIA_EditControlTypeId and name and "address" in name.lower(),
                MAX_DEPTH_ADDRESS,
            )
            if not edit:
                return None
            self._address[hwnd] = edit
        try:
            pattern = edit.GetCurrentPattern(UIA_ValuePatternId)
            if not pattern:
                return None
            value = pattern.QueryInterface(self._UIAC.IUIAutomationValuePattern).CurrentValue
        except Exception:
            return None
        return value.strip() if looks_like_url(value) else None

    def _find_first(self, root, predicate, max_depth: int):
        """Breadth-first search over the control view, skipping Document subtrees."""
        cache = self._uia.CreateCacheRequest()
        cache.AddProperty(UIA_ControlTypePropertyId)
        cache.AddProperty(UIA_NamePropertyId)
        cache.TreeScope = TreeScope_Element
        walker = self._walker
        frontier = [(root, 0)]
        visited = 0
        while frontier:
            element, depth = frontier.pop(0)
            child = walker.GetFirstChildElementBuildCache(element, cache)
            while child:
                visited += 1
                if visited > MAX_VISITED:
                    return None
                try:
                    ct = child.CachedControlType
                    name = child.CachedName
                except Exception:
                    ct, name = None, None
                if predicate(ct, name):
                    return child
                if ct != UIA_DocumentControlTypeId and depth + 1 < max_depth:
                    frontier.append((child, depth + 1))
                child = walker.GetNextSiblingElementBuildCache(child, cache)
        return None
