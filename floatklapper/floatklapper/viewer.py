"""Simple console viewer / debug tools for sidecar sessions.

    py -m floatklapper view <session dir | events.jsonl> [--all] [--follow]
    py -m floatklapper timeline <session dir | events.jsonl>
    py -m floatklapper list [sessions dir]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .config import load_config, output_dir
from .session import EVENTS_FILENAME, MANIFEST_FILENAME, iter_records, read_manifest

# A tab detected this soon after a foreground change is attributed to it.
TAB_SETTLE_S = 1.0

HIDDEN_BY_DEFAULT = {"mouse.move", "mouse.drag.move", "mouse.down", "mouse.up", "sync.visual.end"}


def fmt_t(t: float) -> str:
    total_ms = int(round((t or 0) * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, ms = divmod(rem, 1000)
    if hours:
        return f"{hours:d}:{minutes:02d}:{seconds:02d}.{ms:03d}"
    return f"{minutes:02d}:{seconds:02d}.{ms:03d}"


def _bounds(b) -> str:
    if not b:
        return "[-]"
    return "[" + ",".join(str(int(v)) for v in b) + "]"


def _short(text, n: int = 48) -> str:
    text = (text or "").replace("\n", " ")
    return text if len(text) <= n else text[: n - 1] + "…"


def _sidecar_suffix(d: dict) -> str:
    target = d.get("target") or {}
    return "  (sidecar)" if d.get("sidecar") or target.get("sidecar") else ""


def format_record(rec: dict) -> str:
    """One human-readable line per record, in the spirit of the spec sample."""
    t = fmt_t(rec.get("t", 0.0))
    type_ = rec.get("type", "?")
    d = rec.get("data") or {}
    label, detail = type_.upper(), ""

    if type_ == "window.foreground":
        label, detail = "FOREGROUND", f"{d.get('process') or '?'}  \"{_short(d.get('title'))}\"  {_bounds(d.get('frame') or d.get('bounds'))}{'  (sidecar)' if d.get('sidecar') else ''}"
    elif type_ == "browser.tab.selected":
        idx = d.get("tabIndex")
        pos = f"  #{idx + 1}/{d.get('tabCount')}" if isinstance(idx, int) else ""
        url = f"  {d.get('url')}" if d.get("url") else ""
        label, detail = "TAB", f"{_short(d.get('tabTitle'))}{pos}{url}"
    elif type_ == "browser.uia.status":
        label, detail = "UIA", f"{d.get('status')}  {d.get('browser') or ''}  {d.get('reason') or ''}"
    elif type_ in ("mouse.click", "mouse.doubleclick"):
        label = "CLICK" if type_ == "mouse.click" else "DBLCLICK"
        btn = "" if d.get("button") == "left" else f"  {d.get('button')}"
        detail = f"{d.get('x')},{d.get('y')}{btn}{_sidecar_suffix(d)}"
    elif type_ in ("mouse.down", "mouse.up"):
        label, detail = type_.split(".")[1].upper(), f"{d.get('x')},{d.get('y')}  {d.get('button')}{_sidecar_suffix(d)}"
    elif type_ == "mouse.move":
        label, detail = "MOVE", f"{d.get('x')},{d.get('y')}{_sidecar_suffix(d)}"
    elif type_ == "mouse.drag.start":
        label, detail = "DRAG START", f"{d.get('x')},{d.get('y')}  {d.get('button')}"
    elif type_ == "mouse.drag.move":
        label, detail = "DRAG MOVE", f"{d.get('x')},{d.get('y')}"
    elif type_ == "mouse.drag.end":
        label, detail = "DRAG END", f"{d.get('endX')},{d.get('endY')}  {d.get('durationMs')}ms  {d.get('distance')}px{_sidecar_suffix(d)}"
    elif type_ == "mouse.wheel":
        label, detail = "WHEEL", f"{d.get('ticks'):+}  {d.get('axis')}  at {d.get('x')},{d.get('y')}{_sidecar_suffix(d)}"
    elif type_ == "window.moved":
        label, detail = "WINDOW MOVE", f"{d.get('process') or '?'} → {_bounds(d.get('frame') or d.get('bounds'))}"
    elif type_ == "window.resized":
        label, detail = "WINDOW RESIZE", f"{d.get('process') or '?'} → {_bounds(d.get('frame') or d.get('bounds'))}"
    elif type_ == "window.state":
        label, detail = "WINDOW STATE", f"{d.get('process') or '?'}  {d.get('previousState')} → {d.get('state')}"
    elif type_ == "window.movesize":
        label, detail = "MOVESIZE", f"{d.get('phase')}  {d.get('process') or '?'}"
    elif type_ in ("window.shown", "window.hidden", "window.closed"):
        label, detail = "WINDOW " + type_.split(".")[1].upper(), f"{d.get('process') or '?'}  \"{_short(d.get('title'))}\""
    elif type_ == "window.title":
        label, detail = "TITLE", f"{d.get('process') or '?'}  \"{_short(d.get('title'))}\""
    elif type_ == "window.snapshot":
        label, detail = "SNAPSHOT", f"{d.get('count')} visible windows"
    elif type_ == "sync.visual":
        label, detail = "SYNC", f"#{d.get('seq')}  {d.get('kind')}  {_bounds(d.get('bounds'))}"
    elif type_ == "scene.break":
        label, detail = "BREAK", f"scene {d.get('scene')}"
    elif type_ == "keyboard.activity":
        label = "KEYS"
        detail = "start" if d.get("state") == "start" else f"stop  {d.get('keys')} keys  {d.get('durationMs')}ms"
    elif type_ == "keyboard.key":
        label, detail = "KEY", d.get("chord") or d.get("key") or ""
    elif type_ in ("session.start", "session.stop"):
        label = "SESSION " + type_.split(".")[1].upper()
        detail = rec.get("session", "") if type_ == "session.start" else f"{d.get('scenes')} scenes, {d.get('syncMarkers')} syncs"
    elif type_.startswith("sidecar."):
        label, detail = "SIDECAR", type_[len("sidecar."):] + ("  " + json.dumps(d) if d else "")
    else:
        detail = json.dumps(d)[:80]
    return f"{t}  {label:<13} {detail}".rstrip()


def resolve_events_path(target: str | Path) -> Path:
    p = Path(target)
    if p.is_dir():
        return p / EVENTS_FILENAME
    return p


def view(target, show_all: bool = False, follow: bool = False, types: set[str] | None = None, out=None) -> int:
    out = out or sys.stdout
    path = resolve_events_path(target)
    if not path.exists():
        print(f"no events file at {path}", file=sys.stderr)
        return 1

    def wanted(rec) -> bool:
        if types:
            return any(rec.get("type", "").startswith(t) for t in types)
        return show_all or rec.get("type") not in HIDDEN_BY_DEFAULT

    count = 0
    try:
        count = _stream(path, wanted, follow, out)
    except BrokenPipeError:
        return 0
    if not follow:
        print(f"-- {count} records", file=out)
    return 0


def _stream(path, wanted, follow, out) -> int:
    count = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        while True:
            line = fh.readline()
            if not line:
                if not follow:
                    break
                time.sleep(0.2)
                continue
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            count += 1
            if wanted(rec):
                print(format_record(rec), file=out)
    return count


def build_timeline(records) -> list[dict]:
    """Reconstruct foreground intervals: which app/window/tab, where, and how many interactions."""
    intervals: list[dict] = []
    current: dict | None = None
    tabs: dict[int, str] = {}
    geometry: dict[int, list] = {}
    last_t = 0.0

    def close(t: float) -> None:
        nonlocal current
        if current is not None:
            current["end"] = t
            intervals.append(current)
            current = None

    for rec in records:
        t = rec.get("t", 0.0)
        last_t = max(last_t, t)
        type_ = rec.get("type")
        d = rec.get("data") or {}
        hwnd = d.get("hwnd")
        if type_ == "window.foreground":
            close(t)
            geometry[hwnd] = d.get("frame") or d.get("bounds")
            current = {
                "start": t, "end": None, "hwnd": hwnd, "process": d.get("process"), "title": d.get("title"),
                "bounds": geometry.get(hwnd), "tab": tabs.get(hwnd), "clicks": 0, "drags": 0, "wheels": 0,
                "sidecar": bool(d.get("sidecar")),
            }
        elif type_ == "browser.tab.selected":
            tabs[hwnd] = d.get("tabTitle")
            if current and current["hwnd"] == hwnd and current["tab"] != d.get("tabTitle"):
                if current["tab"] is None and t - current["start"] <= TAB_SETTLE_S:
                    # Detection answering the foreground change: same interval.
                    current["tab"] = d.get("tabTitle")
                else:
                    close(t)
                    current = {**intervals[-1], "start": t, "end": None, "tab": d.get("tabTitle"), "clicks": 0, "drags": 0, "wheels": 0}
        elif type_ in ("window.moved", "window.resized"):
            geometry[hwnd] = d.get("frame") or d.get("bounds")
            if current and current["hwnd"] == hwnd:
                current["bounds"] = geometry[hwnd]
        elif type_ == "window.title" and current and current["hwnd"] == hwnd:
            current["title"] = d.get("title")
        elif current is not None:
            target = d.get("target") or {}
            if target.get("sidecar") or d.get("sidecar"):
                continue
            if type_ in ("mouse.click", "mouse.doubleclick"):
                current["clicks"] += 1
            elif type_ == "mouse.drag.end":
                current["drags"] += 1
            elif type_ == "mouse.wheel":
                current["wheels"] += 1
    close(last_t)
    return intervals


def timeline(target, out=None) -> int:
    out = out or sys.stdout
    path = resolve_events_path(target)
    if not path.exists():
        print(f"no events file at {path}", file=sys.stderr)
        return 1
    for iv in build_timeline(iter_records(path)):
        tab = f"  tab: {_short(iv['tab'], 40)}" if iv.get("tab") else ""
        who = "(sidecar)" if iv.get("sidecar") else (iv.get("process") or "?")
        print(
            f"{fmt_t(iv['start'])} – {fmt_t(iv['end'])}  {who:<14} {_bounds(iv.get('bounds')):<24} "
            f"\"{_short(iv.get('title'), 36)}\"{tab}  clicks={iv['clicks']} drags={iv['drags']} wheels={iv['wheels']}",
            file=out,
        )
    return 0


def list_sessions(root=None, out=None) -> int:
    out = out or sys.stdout
    root = Path(root) if root else output_dir(load_config(create=False))
    if not root.is_dir():
        print(f"no sessions directory at {root}", file=out)
        return 0
    for entry in sorted(root.iterdir()):
        manifest = read_manifest(entry / MANIFEST_FILENAME)
        if not manifest:
            continue
        dur = manifest.get("durationSeconds")
        print(
            f"{entry.name:<28} {manifest.get('status', '?'):<12} {manifest.get('startUtc', '?'):<26} "
            f"{fmt_t(dur) if dur is not None else '-':>12}  {manifest.get('eventCount', '?')} events",
            file=out,
        )
    return 0
