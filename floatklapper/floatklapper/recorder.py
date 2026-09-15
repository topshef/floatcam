"""Recorder: owns a telemetry session and turns raw hook input into records.

Threads
  * HookThread (hooks.py) timestamps raw input and enqueues it.
  * Recorder's processor thread drains that queue, runs the mouse/keyboard/
    window trackers, enriches events and writes them.
  * BrowserTabDetector (uia.py) answers "which tab is selected" requests.
  * The tkinter UI thread shows slates/beacons on request and reports back the
    exact time a marker became visible.
"""

from __future__ import annotations

import getpass
import hashlib
import os
import queue
import socket
import sys
import threading

from . import APP_NAME, APP_VERSION, MARKER_PROTOCOL, SCHEMA_VERSION, win32
from .clock import SessionClock
from .config import output_dir
from .hooks import RAW_KEY, RAW_MOUSE_BUTTON, RAW_MOUSE_MOVE, RAW_MOUSE_WHEEL, RAW_WINEVENT, HookThread
from .keyboard import BROWSER_TAB_CHORDS, KeyboardTracker
from .markers import KIND_BREAK, KIND_END, KIND_START, KIND_SYNC, encode_marker
from .mouse import MouseTracker
from .session import SessionWriter, generate_session_id
from .uia import BrowserTabDetector, browser_for_process
from .windows import WindowTracker

SOURCE_WINDOWS = "windows"
SOURCE_SIDECAR = "sidecar"

# Height (at 96 DPI) of the browser strip where clicks probably hit tabs.
TAB_BAR_HEIGHT_96 = 60


class Recorder:
    def __init__(self, cfg: dict, hook_thread: HookThread, ui_request, dpi_awareness: str = "unknown", log=None) -> None:
        self.cfg = cfg
        self.hooks = hook_thread
        self.ui_request = ui_request  # callable(fn) -> run fn on the UI thread
        self.dpi_awareness = dpi_awareness
        self.log = log or (lambda *a: None)
        self.query = win32.WindowQuery() if win32.IS_WINDOWS else None
        self.own_pid = os.getpid()

        self.recording = False
        self.session_id: str | None = None
        self.clock: SessionClock | None = None
        self.writer: SessionWriter | None = None
        self.scene = 1
        self.marker_seq = 0
        self.sync_count = 0

        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._detector: BrowserTabDetector | None = None
        self._finalized = threading.Event()
        self._finalize_timer: threading.Timer | None = None
        self._lock = threading.RLock()
        self._stop_trigger = "button"
        self.on_state_change = None  # callable(recording: bool)

    # ------------------------------------------------------------ helpers
    def elapsed(self) -> float:
        return self.clock.now() if self.clock else 0.0

    def _emit(self, type_: str, data: dict | None = None, source: str = SOURCE_WINDOWS, t: float | None = None):
        writer = self.writer
        if writer is None:
            return None
        rec = writer.emit(type_, data, source=source, t=t)
        if rec is not None:
            self.log(rec)
        return rec

    def emit_sidecar(self, type_: str, data: dict | None = None, t: float | None = None):
        return self._emit(type_, data, source=SOURCE_SIDECAR, t=t)

    def _device_id(self) -> str:
        raw = f"{socket.gethostname()}|{getpass.getuser()}"
        return hashlib.sha256(raw.encode("utf-8", "ignore")).hexdigest()[:12]

    def _manifest(self) -> dict:
        monitors = self.query.monitors if self.query else []
        manifest = {
            "windows": win32.windows_version(),
            "deviceId": self._device_id(),
            "monitors": monitors,
            "virtualScreen": win32.virtual_screen(),
            "coordinateSystem": "virtual-screen physical pixels, origin at primary monitor top-left",
            "dpiAwareness": self.dpi_awareness,
            "python": sys.version.split()[0],
            "frozen": bool(getattr(sys, "frozen", False)),
            "syncIntervalSeconds": self.cfg["syncIntervalSeconds"],
            "sources": [SOURCE_WINDOWS, SOURCE_SIDECAR],
            "telemetry": {
                "mouse": True,
                "mouseSampling": self.cfg["mouse"]["sampling"],
                "keyboardActivity": True,
                "keyboardStructuralKeys": bool(self.cfg["keyboard"]["structuralKeys"]),
                "keyboardText": False,
                "windows": True,
                "browserUia": bool(self.cfg["browser"]["uiaEnabled"]) and win32.IS_WINDOWS,
                "browserUrl": bool(self.cfg["browser"]["captureUrl"]),
            },
        }
        if self.cfg["session"].get("includeHostname"):
            manifest["hostname"] = socket.gethostname()
        return manifest

    # ------------------------------------------------------------ control
    def start(self, trigger: str = "button", control_bounds: list[int] | None = None) -> str | None:
        with self._lock:
            if self.recording:
                return None
            if self.writer is not None:
                self._finalize()  # previous session still showing its END slate
            self.clock = SessionClock()
            self.session_id = generate_session_id()
            if self.query:
                self.query.refresh_monitors()
            self.writer = SessionWriter(
                output_dir(self.cfg),
                self.session_id,
                self.clock,
                manifest=self._manifest(),
                fsync_interval=float(self.cfg["session"].get("fsyncIntervalSeconds", 2.0)),
            )
            self.scene = 1
            self.marker_seq = 0
            self.sync_count = 0
            self._finalized.clear()
            self.recording = True

            self._emit(
                "session.start",
                {
                    "sessionId": self.session_id,
                    "app": {"name": APP_NAME, "version": APP_VERSION},
                    "schemaVersion": SCHEMA_VERSION,
                    "markerProtocol": MARKER_PROTOCOL,
                    "monitors": self.writer.manifest.get("monitors"),
                    "virtualScreen": self.writer.manifest.get("virtualScreen"),
                    "sessionDir": str(self.writer.dir),
                },
                source=SOURCE_SIDECAR,
            )
            self.emit_sidecar("sidecar.start", {"trigger": trigger, "controlBounds": control_bounds})
            self._request_marker(KIND_START, "start")

            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, name="floatklapper-recorder", daemon=True)
            self._thread.start()
            if self.on_state_change:
                self.on_state_change(True)
            return self.session_id

    def scene_break(self, trigger: str = "button") -> int | None:
        with self._lock:
            if not self.recording:
                return None
            self.scene += 1
            t = self.clock.now()
            self.emit_sidecar("sidecar.break", {"trigger": trigger, "scene": self.scene}, t=t)
            self._emit("scene.break", {"scene": self.scene}, source=SOURCE_SIDECAR, t=t)
            self._request_marker(KIND_BREAK, "break", scene=self.scene)
            return self.scene

    def stop(self, trigger: str = "button") -> None:
        """Stop capturing. Returns immediately; the processor thread writes its
        tail records, then `_after_capture()` shows the END slate and the
        session is finalised once that slate is hidden (or on a timeout)."""
        with self._lock:
            if not self.recording:
                return
            self.recording = False
            self._stop_trigger = trigger
            self._stop_event.set()
            if self.on_state_change:
                self.on_state_change(False)
            if self._thread is None or not self._thread.is_alive():
                self._after_capture()

    def _after_capture(self) -> None:
        """Called on the processor thread after hooks are gone and trackers flushed."""
        with self._lock:
            if self._finalized.is_set() or self.writer is None:
                return
            self.emit_sidecar("sidecar.stop", {"trigger": self._stop_trigger})
            self._request_marker(KIND_END, "stop")
            # Finalise once the slate is hidden, or after a timeout if the UI stalls.
            self._finalize_timer = threading.Timer(max(3.0, self.cfg["slateDurationMs"] / 1000.0 + 2.0), self._finalize)
            self._finalize_timer.daemon = True
            self._finalize_timer.start()

    def _finalize(self) -> None:
        with self._lock:
            if self._finalized.is_set():
                return
            self._finalized.set()
            if self._finalize_timer:
                self._finalize_timer.cancel()
            if self.writer:
                self._emit(
                    "session.stop",
                    {"scenes": self.scene, "syncMarkers": self.sync_count, "markers": self.marker_seq + 1},
                    source=SOURCE_SIDECAR,
                )
                self.writer.close(extra={"scenes": self.scene, "syncMarkers": self.sync_count})
                self.log({"type": "session.closed", "dir": str(self.writer.dir)})
            self.writer = None

    def shutdown(self) -> None:
        if self.recording:
            self.stop(trigger="shutdown")
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(3.0)
        self._finalize()

    # ------------------------------------------------------------ markers
    def _request_marker(self, kind: str, kind_name: str, scene: int | None = None) -> None:
        with self._lock:  # markers are requested from the UI and processor threads
            seq = self.marker_seq
            self.marker_seq += 1
            t_request = self.clock.now()
        payload = encode_marker(kind, self.session_id, t_request, seq)
        duration = self.cfg["beaconDurationMs"] if kind == KIND_SYNC else self.cfg["slateDurationMs"]
        request = {
            "kind": kind_name,
            "seq": seq,
            "payload": payload,
            "markerT": round(t_request, 6),
            "session": self.session_id,
            "scene": scene if scene is not None else self.scene,
            "durationMs": int(duration),
            "slate": kind != KIND_SYNC,
        }
        self.ui_request(lambda: self._ui_show_marker(request))

    def _ui_show_marker(self, request: dict) -> None:
        # Bound by the UI; replaced at construction by app.py.
        raise NotImplementedError

    def _current(self, request: dict) -> bool:
        return self.clock is not None and request.get("session") == self.session_id

    def marker_shown(self, request: dict, bounds: list[int], monitor: int | None) -> None:
        """Called by the UI right after the marker window became visible."""
        if not self._current(request):
            return
        t = self.clock.now()
        data = {
            "kind": request["kind"],
            "seq": request["seq"],
            "payload": request["payload"],
            "markerT": request["markerT"],
            "bounds": bounds,
            "monitor": monitor,
            "durationMs": request["durationMs"],
            "scene": request.get("scene"),
        }
        self._emit("sync.visual", data, source=SOURCE_SIDECAR, t=t)
        if request["kind"] == "sync":
            self.emit_sidecar("sidecar.sync", {"seq": request["seq"], "count": self.sync_count}, t=t)

    def marker_hidden(self, request: dict) -> None:
        if not self._current(request):
            return
        self._emit("sync.visual.end", {"kind": request["kind"], "seq": request["seq"]}, source=SOURCE_SIDECAR)
        if request["kind"] == "stop":
            self._finalize()

    def marker_failed(self, request: dict, error: str) -> None:
        if not self._current(request):
            return
        self.emit_sidecar("sidecar.marker.failed", {"kind": request["kind"], "seq": request["seq"], "error": error})
        if request["kind"] == "stop":
            self._finalize()

    # ---------------------------------------------------------- processor
    def _run(self) -> None:
        cfg = self.cfg
        clock = self.clock
        pipeline = _Pipeline(self, cfg, clock)
        errors = 0
        try:
            pipeline.begin()
            q = self.hooks.queue
            self.hooks.install()
            while not self._stop_event.is_set():
                try:
                    item = q.get(timeout=0.02)
                except queue.Empty:
                    item = None
                try:
                    if item is not None:
                        pipeline.handle(item)
                    pipeline.tick(clock.now())
                except Exception as exc:  # keep recording; report the fault
                    errors += 1
                    self.emit_sidecar("sidecar.error", {"where": "processor", "error": repr(exc), "count": errors})
                    if errors > 50:
                        raise
        except Exception as exc:
            self.emit_sidecar("sidecar.error", {"where": "processor", "fatal": True, "error": repr(exc)})
            self.log({"type": "recorder.fatal", "error": repr(exc)})
            with self._lock:
                self.recording = False
                self._stop_trigger = "error"
                if self.on_state_change:
                    self.on_state_change(False)
        finally:
            self.hooks.uninstall()
            try:
                pipeline.end(clock.now())
            except Exception as exc:
                self.emit_sidecar("sidecar.error", {"where": "flush", "error": repr(exc)})
            # Drop anything queued after the hooks went away.
            try:
                while True:
                    self.hooks.queue.get_nowait()
            except queue.Empty:
                pass
            self._after_capture()


class _Pipeline:
    """Per-session processing state: trackers, browser detection and sync timing."""

    def __init__(self, rec: Recorder, cfg: dict, clock: SessionClock) -> None:
        self.rec = rec
        self.cfg = cfg
        self.clock = clock
        self.perf0 = clock.perf0
        self.query = rec.query
        self.own_pid = rec.own_pid
        self.mouse = MouseTracker(
            sampling=cfg["mouse"]["sampling"],
            double_click_s=win32.double_click_time_s(),
            double_click_px=win32.double_click_px(),
            drag_px=win32.drag_threshold_px(),
        )
        self.keyboard = KeyboardTracker(
            structural_keys=bool(cfg["keyboard"]["structuralKeys"]),
            idle_stop_s=cfg["keyboard"]["idleStopMs"] / 1000.0,
        )
        self.windows = WindowTracker(self.query, self.own_pid, location_interval_s=cfg["windows"]["locationIntervalMs"] / 1000.0)
        self.detector: BrowserTabDetector | None = None
        if cfg["browser"]["uiaEnabled"] and win32.IS_WINDOWS:
            self.detector = BrowserTabDetector(
                lambda type_, data: rec._emit(type_, data, source=SOURCE_WINDOWS),
                capture_url=bool(cfg["browser"]["captureUrl"]),
            )
        rec._detector = self.detector
        self.browser_check_interval = float(cfg["browser"]["checkIntervalSeconds"])
        self.next_browser_check: float | None = None
        self.foreground_browser: dict | None = None
        self.sync_interval = float(cfg["syncIntervalSeconds"])
        self.next_sync: float | None = self.sync_interval if self.sync_interval > 0 else None
        self.last_tick = 0.0

    # -- lifecycle
    def begin(self) -> None:
        if self.detector:
            self.detector.start()
        t0 = self.clock.now()
        if self.query:
            self.emit_windows(t0, self.windows.snapshot(t0))

    def end(self, now: float) -> None:
        for type_, data in self.mouse.tick(now + 10):
            self.rec._emit(type_, data, t=now)
        for type_, data in self.keyboard.flush(now):
            self.rec._emit(type_, data, t=now)
        self.emit_windows(now, self.windows.flush(now))
        if self.detector:
            self.detector.stop()

    # -- helpers
    def request_browser(self, reason: str) -> None:
        fb = self.foreground_browser
        if self.detector and fb:
            self.detector.request(fb["hwnd"], fb["browser"], reason, pid=fb.get("pid"), title=fb.get("title"))
            self.next_browser_check = self.clock.now() + self.browser_check_interval

    def target_at(self, x: int, y: int) -> dict:
        if self.query:
            return self.query.target_at(x, y, self.own_pid)
        return {"hwnd": 0, "sidecar": False}

    def emit_windows(self, t: float, events) -> None:
        for type_, data in events:
            self.rec._emit(type_, data, source=SOURCE_WINDOWS, t=t)
            self.on_window_event(type_, data)

    def on_window_event(self, type_: str, data: dict) -> None:
        fb = self.foreground_browser
        if type_ == "window.foreground":
            browser = browser_for_process(data.get("process"))
            if data.get("sidecar"):
                return  # attention on the control does not change the demonstrated app
            if browser:
                self.foreground_browser = {
                    "hwnd": data["hwnd"], "browser": browser, "pid": data.get("pid"), "title": data.get("title"),
                    "bounds": data.get("frame") or data.get("bounds"), "dpi": data.get("dpi") or 96,
                }
                self.request_browser("foreground")
            else:
                self.foreground_browser = None
        elif fb and data.get("hwnd") == fb["hwnd"]:
            if type_ == "window.title":
                fb["title"] = data.get("title")
                self.request_browser("title")
            elif type_ in ("window.moved", "window.resized"):
                fb["bounds"] = data.get("frame") or data.get("bounds")
            elif type_ == "window.closed":
                self.foreground_browser = None
        if type_ == "window.closed" and self.detector:
            self.detector.forget(data.get("hwnd", 0))

    def in_tab_bar(self, target: dict, y: int) -> bool:
        fb = self.foreground_browser
        if not fb or target.get("hwnd") != fb["hwnd"] or not fb.get("bounds"):
            return False
        return (y - fb["bounds"][1]) <= TAB_BAR_HEIGHT_96 * fb["dpi"] / 96.0

    # -- input
    def handle(self, item) -> None:
        perf_t, kind, payload = item
        t = perf_t - self.perf0
        emit = self.rec._emit
        if kind == RAW_MOUSE_MOVE:
            x, y = payload
            for type_, data in self.mouse.on_move(t, x, y):
                if self.query and self.query.sidecar_at(data["x"], data["y"], self.own_pid):
                    data["sidecar"] = True
                emit(type_, data, t=t)
        elif kind == RAW_MOUSE_BUTTON:
            button, down, x, y = payload
            target = self.target_at(x, y)
            for type_, data in self.mouse.on_button(t, button, down, x, y):
                data["target"] = target
                emit(type_, data, t=t)
                if type_ == "mouse.down" and self.in_tab_bar(target, y):
                    self.request_browser("click")
        elif kind == RAW_MOUSE_WHEEL:
            x, y, delta, horizontal = payload
            target = self.target_at(x, y)
            for type_, data in self.mouse.on_wheel(t, x, y, delta, horizontal):
                data["target"] = target
                emit(type_, data, t=t)
        elif kind == RAW_KEY:
            vk, down, mods = payload
            for type_, data in self.keyboard.on_key(t, vk, down, mods):
                emit(type_, data, t=t)
                if type_ == "keyboard.key" and data.get("chord") in BROWSER_TAB_CHORDS:
                    self.request_browser("keyboard")
        elif kind == RAW_WINEVENT:
            event, hwnd, id_object, id_child = payload
            self.emit_windows(t, self.windows.on_winevent(t, event, hwnd, id_object, id_child))

    def tick(self, now: float) -> None:
        if now - self.last_tick < 0.02:
            return
        self.last_tick = now
        emit = self.rec._emit
        for type_, data in self.mouse.tick(now):
            emit(type_, data, t=now)
        for type_, data in self.keyboard.tick(now):
            emit(type_, data, t=now)
        self.emit_windows(now, self.windows.tick(now))
        if self.next_sync is not None and now >= self.next_sync:
            self.next_sync += self.sync_interval
            self.rec.sync_count += 1
            self.rec._request_marker(KIND_SYNC, "sync")
        if self.foreground_browser and self.next_browser_check is not None and now >= self.next_browser_check:
            self.request_browser("periodic")
