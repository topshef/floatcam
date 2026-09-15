"""Pure mouse event logic: sampling, click / double-click and drag detection.

The tracker is fed raw pointer facts (already timestamped on the monotonic
session clock) and returns (type, data) tuples. It has no Windows
dependencies so it can be unit-tested anywhere. Coordinates are Windows
virtual-screen physical pixels (origin at the primary monitor's top-left;
negative values are possible on multi-monitor setups).
"""

from __future__ import annotations

import math

# sampling level -> (move interval s, move min distance px, drag interval s)
SAMPLING = {
    "low": (0.100, 8, 0.050),
    "medium": (0.050, 4, 0.025),
    "high": (0.016, 1, 0.008),
}

BUTTONS = ("left", "right", "middle", "x1", "x2")


class MouseTracker:
    def __init__(
        self,
        sampling: str = "medium",
        double_click_s: float = 0.5,
        double_click_px: int = 4,
        drag_px: int = 5,
        idle_flush_s: float = 0.100,
    ) -> None:
        interval, dist, drag_interval = SAMPLING.get(sampling, SAMPLING["medium"])
        self.move_interval = interval
        self.move_min_dist = dist
        self.drag_interval = drag_interval
        self.double_click_s = double_click_s
        self.double_click_px = double_click_px
        self.drag_px = drag_px
        self.idle_flush_s = idle_flush_s

        self.pos: tuple[int, int] | None = None
        self._last_move_emit: tuple[float, int, int] | None = None
        self._pending: tuple[str, float, dict] | None = None
        self._down: dict[str, dict] = {}
        self._drag: dict | None = None
        self._last_click: dict[str, tuple[float, int, int]] = {}

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _dist(x1, y1, x2, y2) -> float:
        return math.hypot(x2 - x1, y2 - y1)

    def _flush_pending(self) -> list[tuple[str, dict]]:
        if not self._pending:
            return []
        type_, t, data = self._pending
        self._pending = None
        self._last_move_emit = (t, data["x"], data["y"])
        if self._drag and type_ == "mouse.drag.move":
            self._drag["moves"] += 1
        return [(type_, data)]

    # ------------------------------------------------------------- inputs
    def on_move(self, t: float, x: int, y: int) -> list[tuple[str, dict]]:
        events: list[tuple[str, dict]] = []
        self.pos = (x, y)

        # Drag start detection: any held button moving past the threshold.
        if self._drag is None and self._down:
            for button, d in self._down.items():
                if self._dist(d["x"], d["y"], x, y) >= self.drag_px:
                    self._drag = {
                        "button": button,
                        "startX": d["x"],
                        "startY": d["y"],
                        "downT": d["t"],
                        "moves": 0,
                    }
                    events.extend(self._flush_pending())
                    events.append(
                        (
                            "mouse.drag.start",
                            {
                                "button": button,
                                "x": d["x"],
                                "y": d["y"],
                                "downT": round(d["t"], 6),
                            },
                        )
                    )
                    # Anchor sampling at the press so the current position is
                    # emitted immediately as the first drag.move sample.
                    self._last_move_emit = (d["t"], d["x"], d["y"])
                    break

        if self._drag is not None:
            type_ = "mouse.drag.move"
            interval, min_dist = self.drag_interval, 1
            data = {"button": self._drag["button"], "x": x, "y": y}
        else:
            type_ = "mouse.move"
            interval, min_dist = self.move_interval, self.move_min_dist
            data = {"x": x, "y": y}

        last = self._last_move_emit
        if last is None:
            due = True
        else:
            lt, lx, ly = last
            due = (t - lt) >= interval and self._dist(lx, ly, x, y) >= min_dist
        if due:
            self._pending = None
            self._last_move_emit = (t, x, y)
            if self._drag is not None:
                self._drag["moves"] += 1
            events.append((type_, data))
        else:
            # Remember the latest position so an idle flush can close the path.
            if last is None or (last[1], last[2]) != (x, y):
                self._pending = (type_, t, data)
        return events

    def on_button(self, t: float, button: str, down: bool, x: int, y: int) -> list[tuple[str, dict]]:
        events: list[tuple[str, dict]] = []
        self.pos = (x, y)
        events.extend(self._flush_pending())
        if down:
            self._down[button] = {"t": t, "x": x, "y": y}
            events.append(("mouse.down", {"button": button, "x": x, "y": y}))
            return events

        d = self._down.pop(button, None)
        up_data = {"button": button, "x": x, "y": y}
        if d is not None:
            up_data["heldMs"] = int(round((t - d["t"]) * 1000))
        events.append(("mouse.up", up_data))

        drag = self._drag
        if drag is not None and drag["button"] == button:
            self._drag = None
            events.append(
                (
                    "mouse.drag.end",
                    {
                        "button": button,
                        "startX": drag["startX"],
                        "startY": drag["startY"],
                        "endX": x,
                        "endY": y,
                        "durationMs": int(round((t - drag["downT"]) * 1000)),
                        "distance": round(self._dist(drag["startX"], drag["startY"], x, y), 1),
                        "moves": drag["moves"],
                    },
                )
            )
            self._last_move_emit = (t, x, y)
            return events

        if d is None:
            return events  # button was pressed before recording started

        click = {
            "button": button,
            "x": d["x"],
            "y": d["y"],
            "durationMs": int(round((t - d["t"]) * 1000)),
        }
        events.append(("mouse.click", click))
        prev = self._last_click.get(button)
        if (
            prev is not None
            and (t - prev[0]) <= self.double_click_s
            and self._dist(prev[1], prev[2], d["x"], d["y"]) <= self.double_click_px
        ):
            events.append(("mouse.doubleclick", {"button": button, "x": d["x"], "y": d["y"]}))
            self._last_click.pop(button, None)
        else:
            self._last_click[button] = (t, d["x"], d["y"])
        return events

    def on_wheel(self, t: float, x: int, y: int, delta: int, horizontal: bool = False) -> list[tuple[str, dict]]:
        self.pos = (x, y)
        events = self._flush_pending()
        events.append(
            (
                "mouse.wheel",
                {
                    "x": x,
                    "y": y,
                    "axis": "horizontal" if horizontal else "vertical",
                    "delta": int(delta),
                    "ticks": round(delta / 120.0, 3),
                },
            )
        )
        return events

    def tick(self, t: float) -> list[tuple[str, dict]]:
        """Called periodically: flush a suppressed sample once the pointer rests."""
        if self._pending and (t - self._pending[1]) >= self.idle_flush_s:
            return self._flush_pending()
        return []

    @property
    def dragging(self) -> bool:
        return self._drag is not None

    @property
    def buttons_down(self) -> list[str]:
        return list(self._down)
