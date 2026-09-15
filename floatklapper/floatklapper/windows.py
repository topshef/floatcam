"""Window / foreground context tracking driven by WinEvent hook callbacks.

`WindowTracker` is pure logic. It is fed (t, event, hwnd, idObject, idChild)
tuples and asks a `query` object for facts about windows. The query object is
`win32.WindowQuery` in production and a fake in tests. It must provide:

    is_top_level(hwnd) -> bool
    window_info(hwnd) -> dict | None      (see win32.WindowQuery.window_info)
    enum_top_level() -> list[int]
    foreground() -> int
"""

from __future__ import annotations

# WinEvent constants (winuser.h)
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MOVESIZESTART = 0x000A
EVENT_SYSTEM_MOVESIZEEND = 0x000B
EVENT_SYSTEM_MINIMIZESTART = 0x0016
EVENT_SYSTEM_MINIMIZEEND = 0x0017
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_HIDE = 0x8003
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
EVENT_OBJECT_NAMECHANGE = 0x800C

OBJID_WINDOW = 0
CHILDID_SELF = 0

# Fields copied from window_info() into compact move/resize records.
_GEOMETRY_FIELDS = ("hwnd", "title", "process", "bounds", "frame", "client", "state", "monitor", "dpi")


def _geometry(info: dict) -> dict:
    return {k: info.get(k) for k in _GEOMETRY_FIELDS}


class WindowTracker:
    def __init__(self, query, own_pid: int, location_interval_s: float = 0.05) -> None:
        self.query = query
        self.own_pid = own_pid
        self.location_interval_s = location_interval_s
        self.known: dict[int, dict] = {}
        self.foreground_hwnd: int | None = None
        self._pending: dict[int, tuple[float, dict]] = {}
        self._last_emit: dict[int, float] = {}

    # ------------------------------------------------------------ helpers
    def _tag(self, info: dict) -> dict:
        if info.get("pid") == self.own_pid:
            info["sidecar"] = True
        return info

    def _info(self, hwnd: int) -> dict | None:
        info = self.query.window_info(hwnd)
        if info is None:
            return None
        return self._tag(dict(info))

    @property
    def foreground_info(self) -> dict | None:
        if self.foreground_hwnd is None:
            return None
        return self.known.get(self.foreground_hwnd)

    # ---------------------------------------------------------- snapshot
    def snapshot(self, t: float) -> list[tuple[str, dict]]:
        """Initial inventory of visible top-level windows plus the foreground."""
        windows = []
        for hwnd in self.query.enum_top_level():
            info = self._info(hwnd)
            if not info or not info.get("visible") or info.get("cloaked"):
                continue
            if not info.get("title") and info.get("pid") != self.own_pid:
                continue
            self.known[hwnd] = info
            windows.append(info)
        events = [("window.snapshot", {"count": len(windows), "windows": windows})]
        fg = self.query.foreground()
        if fg:
            events.extend(self._foreground(t, fg))
        return events

    # ------------------------------------------------------------ events
    def on_winevent(self, t: float, event: int, hwnd: int, id_object: int = 0, id_child: int = 0) -> list[tuple[str, dict]]:
        if not hwnd or id_object != OBJID_WINDOW or id_child != CHILDID_SELF:
            return []
        if event == EVENT_SYSTEM_FOREGROUND:
            return self._foreground(t, hwnd)
        if event == EVENT_OBJECT_DESTROY:
            return self._destroy(t, hwnd)
        if event == EVENT_OBJECT_LOCATIONCHANGE:
            return self._location(t, hwnd)
        if event == EVENT_OBJECT_NAMECHANGE:
            return self._name(t, hwnd)
        if event in (EVENT_OBJECT_SHOW, EVENT_OBJECT_HIDE):
            return self._show_hide(t, hwnd, event == EVENT_OBJECT_SHOW)
        if event in (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND):
            return self._location(t, hwnd, force=True)
        if event in (EVENT_SYSTEM_MOVESIZESTART, EVENT_SYSTEM_MOVESIZEEND):
            return self._movesize(t, hwnd, event == EVENT_SYSTEM_MOVESIZESTART)
        return []

    def _foreground(self, t: float, hwnd: int) -> list[tuple[str, dict]]:
        info = self._info(hwnd)
        if info is None:
            return []
        previous = self.foreground_hwnd
        self.foreground_hwnd = hwnd
        self.known[hwnd] = info
        self._last_emit[hwnd] = t
        data = dict(info)
        data["previousHwnd"] = previous
        return [("window.foreground", data)]

    def _destroy(self, t: float, hwnd: int) -> list[tuple[str, dict]]:
        info = self.known.pop(hwnd, None)
        self._pending.pop(hwnd, None)
        self._last_emit.pop(hwnd, None)
        if info is None:
            return []
        if self.foreground_hwnd == hwnd:
            self.foreground_hwnd = None
        data = {"hwnd": hwnd, "title": info.get("title"), "process": info.get("process"), "pid": info.get("pid")}
        if info.get("sidecar"):
            data["sidecar"] = True
        return [("window.closed", data)]

    def _show_hide(self, t: float, hwnd: int, shown: bool) -> list[tuple[str, dict]]:
        if not self.query.is_top_level(hwnd):
            return []
        if shown:
            info = self._info(hwnd)
            if info is None or info.get("cloaked") or info.get("pid") == self.own_pid:
                return []
            if not info.get("title"):
                return []
            first = hwnd not in self.known
            self.known[hwnd] = info
            self._last_emit[hwnd] = t
            data = dict(info)
            data["firstSeen"] = first
            return [("window.shown", data)]
        info = self.known.get(hwnd)
        if info is None or info.get("sidecar"):
            return []
        return [("window.hidden", {"hwnd": hwnd, "title": info.get("title"), "process": info.get("process"), "pid": info.get("pid")})]

    def _name(self, t: float, hwnd: int) -> list[tuple[str, dict]]:
        prev = self.known.get(hwnd)
        if prev is None:
            return []
        info = self._info(hwnd)
        if info is None or info.get("title") == prev.get("title"):
            return []
        self.known[hwnd] = info
        data = {
            "hwnd": hwnd,
            "title": info.get("title"),
            "previousTitle": prev.get("title"),
            "process": info.get("process"),
            "pid": info.get("pid"),
            "foreground": hwnd == self.foreground_hwnd,
        }
        if info.get("sidecar"):
            data["sidecar"] = True
        return [("window.title", data)]

    def _movesize(self, t: float, hwnd: int, start: bool) -> list[tuple[str, dict]]:
        info = self._info(hwnd)
        if info is None or info.get("pid") == self.own_pid:
            return []
        events: list[tuple[str, dict]] = []
        if not start:
            events.extend(self._location(t, hwnd, force=True))
        data = _geometry(info)
        data["phase"] = "start" if start else "end"
        events.append(("window.movesize", data))
        return events

    def _location(self, t: float, hwnd: int, force: bool = False) -> list[tuple[str, dict]]:
        if not self.query.is_top_level(hwnd):
            return []
        prev = self.known.get(hwnd)
        info = self._info(hwnd)
        if info is None or info.get("pid") == self.own_pid:
            return []
        if prev is None:
            # Unknown window changing geometry: only track it if it is a real
            # visible titled window; its first record is then window.moved.
            if not info.get("visible") or info.get("cloaked") or not info.get("title"):
                return []
            self.known[hwnd] = info
            self._last_emit[hwnd] = t
            data = _geometry(info)
            data["firstSeen"] = True
            return [("window.moved", data)]
        if not force and (t - self._last_emit.get(hwnd, -1.0)) < self.location_interval_s:
            self._pending[hwnd] = (t, info)
            return []
        self._pending.pop(hwnd, None)
        return self._emit_change(t, hwnd, prev, info)

    def _emit_change(self, t: float, hwnd: int, prev: dict, info: dict) -> list[tuple[str, dict]]:
        events: list[tuple[str, dict]] = []
        pb, nb = prev.get("bounds"), info.get("bounds")
        moved = pb is not None and nb is not None and (pb[0], pb[1]) != (nb[0], nb[1])
        resized = pb is not None and nb is not None and (pb[2], pb[3]) != (nb[2], nb[3])
        state_changed = prev.get("state") != info.get("state")
        if not (moved or resized or state_changed):
            return events
        self.known[hwnd] = info
        self._last_emit[hwnd] = t
        if resized:
            data = _geometry(info)
            data["previousBounds"] = pb
            data["moved"] = moved
            events.append(("window.resized", data))
        elif moved:
            data = _geometry(info)
            data["previousBounds"] = pb
            events.append(("window.moved", data))
        if state_changed:
            data = _geometry(info)
            data["previousState"] = prev.get("state")
            events.append(("window.state", data))
        return events

    def tick(self, t: float) -> list[tuple[str, dict]]:
        """Flush coalesced geometry changes once their interval has elapsed."""
        events: list[tuple[str, dict]] = []
        for hwnd in list(self._pending):
            pt, info = self._pending[hwnd]
            if (t - self._last_emit.get(hwnd, -1.0)) < self.location_interval_s:
                continue
            self._pending.pop(hwnd, None)
            prev = self.known.get(hwnd)
            if prev is None:
                continue
            events.extend(self._emit_change(pt, hwnd, prev, info))
        return events

    def flush(self, t: float) -> list[tuple[str, dict]]:
        events: list[tuple[str, dict]] = []
        for hwnd, (pt, info) in list(self._pending.items()):
            prev = self.known.get(hwnd)
            if prev is not None:
                events.extend(self._emit_change(pt, hwnd, prev, info))
        self._pending.clear()
        return events
