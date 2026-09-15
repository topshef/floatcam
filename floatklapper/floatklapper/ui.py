"""tkinter user interface: docked edge control, slates and beacons.

The control is a borderless always-on-top window docked to a screen edge.
Collapsed it is a thin coloured tab; hovering expands it to show START /
STOP / BREAK. It auto-collapses after the pointer leaves or a button is used.

Markers (slate and beacon) are separate borderless topmost windows shown for
a fixed duration; the recorder is told the exact session time at which each
became visible.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont

from . import APP_NAME, APP_VERSION, win32
from .config import config_path, output_dir
from .markers import format_session_time, make_qr_image

COLOR_BG = "#1e1e24"
COLOR_FG = "#f2f2f2"
COLOR_MUTED = "#9aa0a6"
COLOR_IDLE = "#546e7a"
COLOR_REC = "#e53935"
COLOR_REC_ALT = "#ff6f60"
COLOR_START = "#2e7d32"
COLOR_STOP = "#c62828"
COLOR_BREAK = "#f9a825"
COLOR_MENU = "#37474f"


def _geometry(w: int, h: int, x: int, y: int) -> str:
    # Tk accepts "+-100+20" for negative virtual-screen coordinates.
    return f"{w}x{h}+{x}+{y}"


class SidecarUI:
    def __init__(self, cfg: dict, recorder, hooks, monitors: list[dict], log=None) -> None:
        self.cfg = cfg
        self.recorder = recorder
        self.hooks = hooks
        self.monitors = monitors or [{"index": 0, "bounds": [0, 0, 1920, 1080], "workArea": [0, 0, 1920, 1040], "primary": True, "dpi": 96, "scale": 1.0}]
        self.log = log or (lambda *a: None)
        self.ui_queue: queue.Queue = queue.Queue()
        self.expanded = False
        self._collapse_job = None
        self._collapse_forced = False
        self._pulse = False
        self._marker_windows: list = []

        self.monitor = self._pick_monitor(cfg.get("monitor", "primary"))
        self.scale = float(self.monitor.get("scale") or 1.0)

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=COLOR_BG)
        try:
            self.root.tk.call("tk", "scaling", self.monitor.get("dpi", 96) / 72.0)
        except tk.TclError:
            pass
        self.font = tkfont.Font(family="Segoe UI", size=9)
        self.font_bold = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.font_status = tkfont.Font(family="Consolas", size=10, weight="bold")

        self._build()
        self._apply_geometry()
        self.root.deiconify()
        self.root.bind("<Enter>", self._on_enter)
        self.root.bind("<Leave>", self._on_leave)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.after(50, self._poll)
        self.root.after(500, self._pulse_tick)

    # ------------------------------------------------------------ layout
    def _pick_monitor(self, choice) -> dict:
        if isinstance(choice, int) and 0 <= choice < len(self.monitors):
            return self.monitors[choice]
        for m in self.monitors:
            if m.get("primary"):
                return m
        return self.monitors[0]

    def px(self, v: float) -> int:
        return int(round(v * self.scale))

    def _sizes(self) -> tuple[tuple[int, int], tuple[int, int]]:
        edge = self.cfg.get("edge", "right")
        if edge == "bottom":
            collapsed = (self.px(180), self.px(10))
        else:
            collapsed = (self.px(10), self.px(180))
        expanded = (self.px(190), self.px(215))
        return collapsed, expanded

    def _place(self, w: int, h: int) -> tuple[int, int]:
        mx, my, mw, mh = self.monitor["bounds"]
        edge = self.cfg.get("edge", "right")
        if edge == "left":
            return mx, my + (mh - h) // 2
        if edge == "bottom":
            return mx + (mw - w) // 2, my + mh - h
        return mx + mw - w, my + (mh - h) // 2

    def _apply_geometry(self) -> None:
        collapsed, expanded = self._sizes()
        w, h = expanded if self.expanded else collapsed
        x, y = self._place(w, h)
        self.root.geometry(_geometry(w, h, x, y))
        if self.expanded:
            self.tab.pack_forget()
            self.panel.pack(fill="both", expand=True)
        else:
            self.panel.pack_forget()
            self.tab.pack(fill="both", expand=True)
        self.root.lift()
        self.root.attributes("-topmost", True)

    def bounds(self) -> list[int]:
        self.root.update_idletasks()
        return [self.root.winfo_rootx(), self.root.winfo_rooty(), self.root.winfo_width(), self.root.winfo_height()]

    def _build(self) -> None:
        self.tab = tk.Frame(self.root, bg=COLOR_IDLE)
        self.panel = tk.Frame(self.root, bg=COLOR_BG, highlightbackground=COLOR_IDLE, highlightthickness=2)
        pad = self.px(6)

        header = tk.Frame(self.panel, bg=COLOR_BG)
        header.pack(fill="x", padx=pad, pady=(pad, 0))
        tk.Label(header, text=APP_NAME, bg=COLOR_BG, fg=COLOR_FG, font=self.font_bold).pack(side="left")
        tk.Button(
            header, text="⋯", bg=COLOR_MENU, fg=COLOR_FG, activebackground=COLOR_MENU, activeforeground=COLOR_FG,
            relief="flat", bd=0, font=self.font_bold, width=3, command=self._popup_menu,
        ).pack(side="right")

        self.status = tk.Label(self.panel, text="IDLE", bg=COLOR_BG, fg=COLOR_MUTED, font=self.font_status, anchor="w")
        self.status.pack(fill="x", padx=pad)
        self.detail = tk.Label(self.panel, text="", bg=COLOR_BG, fg=COLOR_MUTED, font=self.font, anchor="w")
        self.detail.pack(fill="x", padx=pad)

        def button(text, color, cmd):
            b = tk.Button(
                self.panel, text=text, bg=color, fg="white", activebackground=color, activeforeground="white",
                relief="flat", bd=0, font=self.font_bold, command=cmd, cursor="hand2",
            )
            b.pack(fill="x", padx=pad, pady=(pad // 2, 0), ipady=self.px(4))
            return b

        self.btn_start = button("START", COLOR_START, lambda: self.action("start"))
        self.btn_stop = button("STOP", COLOR_STOP, lambda: self.action("stop"))
        self.btn_break = button("BREAK", COLOR_BREAK, lambda: self.action("break"))

        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Open sessions folder", command=self._open_sessions)
        self.menu.add_command(label="Open config file", command=self._open_config)
        self.menu.add_separator()
        self.menu.add_command(label=f"{APP_NAME} {APP_VERSION}", state="disabled")
        self.menu.add_command(label="Quit", command=self.quit)
        self._refresh_buttons()

    # ----------------------------------------------------------- expand
    def _on_enter(self, event=None) -> None:
        if self._collapse_job:
            self.root.after_cancel(self._collapse_job)
            self._collapse_job = None
        if not self.expanded:
            self.expanded = True
            self._apply_geometry()
            if self.recorder.recording:
                self.recorder.emit_sidecar("sidecar.ui.open", {"bounds": self.bounds()})

    def _on_leave(self, event=None) -> None:
        self.schedule_collapse()

    def schedule_collapse(self, forced: bool = False) -> None:
        """Collapse after the configured delay. forced=True collapses even if the
        pointer is still over the control (used after a button was clicked)."""
        if self._collapse_job:
            self.root.after_cancel(self._collapse_job)
        self._collapse_forced = forced
        delay = int(self.cfg.get("autoCollapseDelayMs", 1500))
        self._collapse_job = self.root.after(delay, self._maybe_collapse)

    def _pointer_inside(self) -> bool:
        x, y = self.root.winfo_pointerxy()
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        return rx <= x < rx + self.root.winfo_width() and ry <= y < ry + self.root.winfo_height()

    def _maybe_collapse(self) -> None:
        self._collapse_job = None
        if not self.expanded:
            return
        if self._pointer_inside() and not self._collapse_forced:
            self.schedule_collapse()
            return
        self._collapse_forced = False
        self.expanded = False
        self._apply_geometry()
        if self.recorder.recording:
            self.recorder.emit_sidecar("sidecar.ui.close", {"bounds": self.bounds()})

    # ----------------------------------------------------------- actions
    def action(self, name: str, trigger: str = "button") -> None:
        if name == "start":
            if not self.recorder.recording:
                self.recorder.start(trigger=trigger, control_bounds=self.bounds())
        elif name == "stop":
            self.recorder.stop(trigger=trigger)
        elif name == "break":
            if self.recorder.recording:
                self.recorder.scene_break(trigger=trigger)
        self._refresh_buttons()
        if trigger == "button":
            self.schedule_collapse(forced=True)

    def _refresh_buttons(self) -> None:
        rec = self.recorder.recording
        self.btn_start.configure(state="disabled" if rec else "normal")
        self.btn_stop.configure(state="normal" if rec else "disabled")
        self.btn_break.configure(state="normal" if rec else "disabled")
        color = COLOR_REC if rec else COLOR_IDLE
        self.tab.configure(bg=color)
        self.panel.configure(highlightbackground=color)

    def _popup_menu(self) -> None:
        try:
            self.menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            self.menu.grab_release()
        self.schedule_collapse()

    def _open_sessions(self) -> None:
        path = output_dir(self.cfg)
        path.mkdir(parents=True, exist_ok=True)
        self._open_path(path)

    def _open_config(self) -> None:
        self._open_path(config_path())

    @staticmethod
    def _open_path(path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError:
            pass

    def quit(self) -> None:
        self.recorder.shutdown()
        try:
            self.hooks.stop()
        except Exception:
            pass
        self.root.after(100, self.root.destroy)

    # -------------------------------------------------------------- poll
    def request(self, fn) -> None:
        """Thread-safe: run fn on the UI thread."""
        self.ui_queue.put(fn)

    def _poll(self) -> None:
        try:
            while True:
                fn = self.ui_queue.get_nowait()
                try:
                    fn()
                except Exception as exc:  # never let a marker failure kill the loop
                    self.log({"type": "ui.error", "error": repr(exc)})
        except queue.Empty:
            pass
        try:
            while True:
                _, name = self.hooks.hotkeys.get_nowait()
                if self.recorder.recording:
                    self.recorder.emit_sidecar("sidecar.shortcut", {"action": name})
                self.action(name, trigger="shortcut")
        except queue.Empty:
            pass
        self._refresh_status()
        self.root.after(50, self._poll)

    def _refresh_status(self) -> None:
        if self.recorder.recording:
            self.status.configure(text=f"REC {format_session_time(self.recorder.elapsed())[:-4]}", fg=COLOR_REC)
            self.detail.configure(text=f"{self.recorder.session_id}  scene {self.recorder.scene}")
        else:
            self.status.configure(text="IDLE", fg=COLOR_MUTED)
            shortcuts = self.hooks.registered_shortcuts
            self.detail.configure(text=f"start: {shortcuts.get('start', '-')}" if shortcuts else "")
        if self.recorder.recording != (str(self.btn_stop.cget("state")) == "normal"):
            self._refresh_buttons()

    def _pulse_tick(self) -> None:
        if self.recorder.recording and not self.expanded:
            self._pulse = not self._pulse
            self.tab.configure(bg=COLOR_REC if self._pulse else COLOR_REC_ALT)
        self.root.after(500, self._pulse_tick)

    # ----------------------------------------------------------- markers
    def _live_monitors(self) -> list[dict]:
        query = getattr(self.recorder, "query", None)
        monitors = getattr(query, "monitors", None)
        if monitors:
            self.monitors = monitors
        return self.monitors

    def _marker_monitor(self) -> dict:
        self._live_monitors()
        choice = self.cfg.get("slateMonitor", "cursor")
        if choice == "cursor" and win32.IS_WINDOWS:
            try:
                x, y = win32.cursor_pos()
                idx = win32.monitor_index_from_point(self.monitors, x, y)
                if idx is not None:
                    return self.monitors[idx]
            except Exception:
                pass
        if isinstance(choice, int) and 0 <= choice < len(self.monitors):
            return self.monitors[choice]
        if choice in ("cursor", "primary"):
            for m in self.monitors:
                if m.get("primary"):
                    return m
        return self.monitor

    def show_marker(self, request: dict) -> None:
        """Show a slate (start/stop/break) or beacon (sync) for the requested duration."""
        try:
            win, bounds, monitor = self._build_slate(request) if request["slate"] else self._build_beacon(request)
        except Exception as exc:
            self.recorder.marker_failed(request, repr(exc))
            return
        # update_idletasks lays out and paints the just-mapped window without
        # re-entering the event loop (no nested button/hotkey handling).
        win.update_idletasks()
        self.recorder.marker_shown(request, bounds, monitor)
        self._marker_windows.append(win)

        def hide():
            try:
                win.destroy()
            except tk.TclError:
                pass
            if win in self._marker_windows:
                self._marker_windows.remove(win)
            self.recorder.marker_hidden(request)

        win.after(int(request["durationMs"]), hide)

    def _new_marker_window(self) -> tk.Toplevel:
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="white")
        return win

    def _qr_photo(self, payload: str, module_px: int):
        from PIL import ImageTk

        image = make_qr_image(payload, module_px=module_px, border_modules=2).convert("RGB")
        photo = ImageTk.PhotoImage(image)
        return photo, image.size

    def _build_slate(self, request: dict):
        mon = self._marker_monitor()
        mx, my, mw, mh = mon["bounds"]
        scale = float(mon.get("scale") or 1.0)
        side = int(min(mw, mh) * 0.55)
        w, h = side, side
        x, y = mx + (mw - w) // 2, my + (mh - h) // 2

        win = self._new_marker_window()
        frame = tk.Frame(win, bg="white", highlightbackground="black", highlightthickness=max(4, int(8 * scale)))
        frame.pack(fill="both", expand=True)

        # Point sizes: `tk scaling` already maps points to the monitor's DPI.
        big = tkfont.Font(family="Segoe UI", size=20, weight="bold")
        mid = tkfont.Font(family="Consolas", size=14, weight="bold")
        small = tkfont.Font(family="Consolas", size=9)
        kind = request["kind"]
        headline = {"start": "SESSION START", "stop": "SESSION END", "break": f"SCENE BREAK {request.get('scene')}"}.get(kind, kind.upper())
        tk.Label(frame, text="KLIPPA SIDECAR", bg="white", fg="black", font=big).pack(pady=(int(10 * scale), 0))
        tk.Label(frame, text=headline, bg="white", fg="black", font=big).pack()
        tk.Label(frame, text=f"Session: {request['session']}", bg="white", fg="black", font=mid).pack()
        tk.Label(frame, text=f"Sidecar time: {format_session_time(request['markerT'])}", bg="white", fg="black", font=mid).pack()

        qr_target = int(side * 0.48)
        photo, (pw, ph) = self._qr_photo(request["payload"], max(3, qr_target // 33))
        qr = tk.Label(frame, image=photo, bg="white", bd=0)
        qr.image = photo
        qr.pack(pady=(int(6 * scale), 0))
        tk.Label(frame, text=request["payload"], bg="white", fg="black", font=small).pack()

        win.geometry(_geometry(w, h, x, y))
        win.deiconify()
        win.lift()
        return win, [x, y, w, h], mon.get("index")

    def _build_beacon(self, request: dict):
        mon = self.monitor
        scale = self.scale
        module_px = max(3, int(5 * scale))
        photo, (pw, ph) = self._qr_photo(request["payload"], module_px)
        border = max(3, int(4 * scale))
        w, h = pw + 2 * border, ph + 2 * border
        mx, my, mw, mh = mon["bounds"]
        edge = self.cfg.get("edge", "right")
        cw, ch = self.bounds()[2], self.bounds()[3]
        if edge == "left":
            x, y = mx, my + (mh - h) // 2 - ch // 2 - h
        elif edge == "bottom":
            x, y = mx + (mw - w) // 2 - cw // 2 - w, my + mh - h
        else:
            x, y = mx + mw - w, my + (mh - h) // 2 - ch // 2 - h
        y = max(my, min(y, my + mh - h))
        x = max(mx, min(x, mx + mw - w))

        win = self._new_marker_window()
        frame = tk.Frame(win, bg="white", highlightbackground="black", highlightthickness=border)
        frame.pack(fill="both", expand=True)
        qr = tk.Label(frame, image=photo, bg="white", bd=0)
        qr.image = photo
        qr.pack()
        win.geometry(_geometry(w, h, x, y))
        win.deiconify()
        win.lift()
        return win, [x, y, w, h], mon.get("index")

    def run(self) -> None:
        self.root.mainloop()
