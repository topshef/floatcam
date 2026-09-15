# Klippa Sidecar telemetry schema (v1)

Produced by FloatKlapper. All files are UTF-8.

## session.json (manifest)

Written when START is pressed (status `recording`) and rewritten at STOP
(`complete`). A later launch rewrites an unfinished one as `interrupted`.

| Field | Meaning |
|---|---|
| `schemaVersion` | `1` |
| `markerProtocol` | `KS1` |
| `app` | `{name, version}` |
| `sessionId` | 7 chars from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` |
| `status` | `recording`, `complete` or `interrupted` |
| `startUtc`, `endUtc` | ISO-8601 UTC |
| `durationSeconds`, `eventCount` | filled at STOP or by recovery |
| `windows` | `{platform, release, version, major, minor, build}` |
| `deviceId` | 12 hex chars, hash of hostname+user (`hostname` only if configured) |
| `monitors` | list of `{index, device, bounds, workArea, primary, dpi, scale}` |
| `virtualScreen` | `[x, y, w, h]` of the whole virtual desktop |
| `coordinateSystem` | text description (virtual-screen physical pixels) |
| `dpiAwareness` | `perMonitorV2`, `perMonitor`, `system` or `unaware` |
| `syncIntervalSeconds` | beacon interval in effect |
| `sources` | sources present: `["windows", "sidecar"]` |
| `telemetry` | which collectors were enabled (`keyboardText` is always `false`) |
| `files` | `{events: "events.jsonl", manifest: "session.json"}` |
| `scenes`, `syncMarkers` | totals at STOP |
| `recovery` | only for interrupted sessions: `{validRecords, lastT, lastSeq, truncatedTail}` |

## events.jsonl envelope

```json
{"v":1,"session":"K7F429A","seq":1842,"t":42.518274,"utc":"2026-09-15T14:42:18.123Z","source":"windows","type":"mouse.click","data":{}}
```

| Field | Meaning |
|---|---|
| `v` | schema version, `1` |
| `session` | session ID |
| `seq` | 1-based, strictly increasing per session |
| `t` | elapsed session seconds on the monotonic clock (6 decimals) |
| `utc` | wall-clock estimate for humans; do not use for sync |
| `source` | `windows` or `sidecar` in V1 (future: `browser`, `webapp`, `android`, `voice`, `visual`) |
| `type` | dotted event type |
| `data` | type-specific object |

All rectangles are `[x, y, width, height]` in virtual-screen physical pixels.
`hwnd` values are integers. `process` is the lower-case executable name.

### Window description (`winfo`)

Used whole in `window.foreground`, `window.shown` and `window.snapshot`, and
partially (`hwnd, title, process, bounds, frame, client, state, monitor, dpi`)
in geometry records.

| Field | Meaning |
|---|---|
| `hwnd`, `pid`, `process`, `path`, `className`, `title` | identity |
| `bounds` | `GetWindowRect` (includes invisible resize borders on Win10/11) |
| `frame` | DWM extended frame bounds: the rectangle actually visible on screen. Prefer this. |
| `client` | client area in screen coordinates |
| `state` | `normal`, `minimized`, `maximized` |
| `monitor` | index into the manifest's `monitors`, or null |
| `dpi` | window DPI (96 = 100 %) |
| `visible`, `cloaked` | `cloaked` windows are invisible UWP/virtual-desktop ghosts |
| `sidecar` | `true` when the window belongs to FloatKlapper itself |

### Mouse target

Button, wheel and drag records carry `target`: `{hwnd, pid, process, title, sidecar}`
for the top-level window under the pointer. `mouse.move` / `mouse.drag.move`
carry only `sidecar: true` when over FloatKlapper (omitted otherwise).

## Event types

### Session and sidecar (`source: sidecar`)

| Type | Data |
|---|---|
| `session.start` | `sessionId, app, schemaVersion, markerProtocol, monitors, virtualScreen, sessionDir` (always the first record) |
| `session.stop` | `scenes, syncMarkers, markers` (last record of a complete session) |
| `sidecar.start` | `trigger` (`button`/`shortcut`), `controlBounds` |
| `sidecar.stop` | `trigger` |
| `sidecar.break` | `trigger, scene` |
| `scene.break` | `scene` (new scene number, first scene is 1) |
| `sidecar.sync` | `seq, count` (emitted with each periodic beacon) |
| `sidecar.shortcut` | `action` |
| `sidecar.ui.open` / `sidecar.ui.close` | `bounds` of the expanded/collapsed control |
| `sidecar.marker.failed` | `kind, seq, error` (marker window could not be shown) |
| `sync.visual` | `kind` (`start`/`sync`/`break`/`stop`), `seq`, `payload` (QR text), `markerT` (time in the QR), `bounds`, `monitor`, `durationMs`, `scene`. Record `t` = time the marker became visible. |
| `sync.visual.end` | `kind, seq` when the marker was hidden |

### Mouse (`source: windows`)

| Type | Data |
|---|---|
| `mouse.move` | `x, y[, sidecar]` (coalesced) |
| `mouse.down` / `mouse.up` | `button, x, y, target` (`up` adds `heldMs`) |
| `mouse.click` | `button, x, y` (press position), `durationMs, target` |
| `mouse.doubleclick` | `button, x, y, target` (follows the second `mouse.click`) |
| `mouse.wheel` | `x, y, axis` (`vertical`/`horizontal`), `delta` (±120 per notch), `ticks, target` |
| `mouse.drag.start` | `button, x, y` (press position), `downT` (press time), `target`. Emitted once the pointer moved past the system drag threshold. |
| `mouse.drag.move` | `button, x, y` (denser sampling than `mouse.move`) |
| `mouse.drag.end` | `button, startX, startY, endX, endY, durationMs` (from press), `distance, moves, target`. No `mouse.click` is emitted for a drag. |

`button` is `left`, `right`, `middle`, `x1` or `x2`.

### Keyboard

| Type | Data |
|---|---|
| `keyboard.activity` | `state: "start"` or `state: "stop", keys, durationMs` |
| `keyboard.key` | `key, modifiers, chord` (structural keys and whitelisted navigation chords only) |

### Windows

| Type | Data |
|---|---|
| `window.snapshot` | `count, windows: [winfo...]` visible titled top-level windows at START |
| `window.foreground` | winfo + `previousHwnd` |
| `window.moved` | geometry + `previousBounds` (`firstSeen: true` if the window was not in the snapshot) |
| `window.resized` | geometry + `previousBounds, moved` |
| `window.state` | geometry + `previousState` |
| `window.movesize` | geometry + `phase` (`start`/`end`): the user is dragging/resizing with the mouse or keyboard |
| `window.shown` | winfo + `firstSeen` |
| `window.hidden` | `hwnd, title, process, pid` |
| `window.closed` | `hwnd, title, process, pid` |
| `window.title` | `hwnd, title, previousTitle, process, pid, foreground` |

Geometry records are coalesced to at most one per `windows.locationIntervalMs`
per window; the final position after a drag is always emitted (`movesize end`).
Untitled top-level windows (tooltips, menus, popups) are ignored.

### Browser

| Type | Data |
|---|---|
| `browser.tab.selected` | `browser, hwnd, pid, windowTitle, tabTitle, tabIndex` (0-based), `tabCount, tabAutomationId, url?, method: "uia", reason` (`foreground`/`title`/`keyboard`/`click`/`periodic`) |
| `browser.uia.status` | `status` (`unavailable`/`failed`/`noTabStrip`), `browser?, hwnd?, reason` |

A `browser.tab.selected` record is written whenever the detected selection
(title, index, URL) changes, and additionally each time a browser window
becomes foreground.

## Reconstruction hints

- Active window at time T: last `window.foreground` with `t <= T`.
- Its rectangle at T: `frame` of the last of `window.foreground`,
  `window.moved`, `window.resized`, `window.state` for that `hwnd` with `t <= T`.
- Selected tab at T: last `browser.tab.selected` for that `hwnd` with `t <= T`.
- Ignore any interaction whose `target.sidecar` or `sidecar` is true.
- Clock mapping video ↔ sidecar: detect QR markers in the video, match
  `payload` to `sync.visual.payload`, use that record's `t` and the video
  frame time; fit offset (and drift) across all markers.

`py -m floatklapper timeline <session>` implements the first four rules.

## Extensibility

New sources add records with a different `source` value and their own types;
existing `windows`/`sidecar` records never change meaning. Unknown types and
extra `data` fields must be ignored by consumers.
