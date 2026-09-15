# Manual test plan (Windows)

Run from source with the live log so each step can be verified as it happens:

    py -m floatklapper --debug

Or in a second terminal after START:

    py -m floatklapper view "<sessions>\<latest>" --follow

Afterwards check `py -m floatklapper timeline <session>` reproduces the story:
which app/window was active, where it was, which tab was selected, and
where/when interactions happened.

| # | Step | Expect in the log / files |
|---|---|---|
| 1 | Launch | Grey tab on the right edge; `app.ready` printed with monitors and registered shortcuts. `config.json` created under `%APPDATA%\FloatKlapper`. |
| 2 | Hover the tab | Panel expands with START enabled, STOP/BREAK disabled; collapses ~1.5 s after leaving. |
| 3 | START | Session directory appears immediately with `session.json` (status `recording`) and `events.jsonl` containing `session.start`, `sidecar.start`, `window.snapshot`, `window.foreground`. Large slate ~0.8 s with text + QR; `sync.visual` kind `start` seq 0 then `sync.visual.end`. |
| 4 | Start slate detectable | Record the screen with your usual recorder; scan a frame of the slate with a phone QR reader: payload `KS1:S:<session>:<ms>:0` matches `sync.visual.payload`. |
| 5 | Chrome to foreground | `window.foreground` with `process: chrome.exe`, frame bounds, monitor, dpi; shortly after `browser.tab.selected` (`reason: foreground`). |
| 6 | Switch between two Chrome tabs (click and Ctrl+Tab) | `window.title`, then `browser.tab.selected` with the new `tabTitle`/`tabIndex` (`reason: title`/`keyboard`/`click`). No record while the tab does not change (periodic checks are silent). |
| 7 | Edge tab switching | As 6 with `browser: edge`. |
| 8 | Firefox tab switching | As 6 with `browser: firefox`; `tabIndex`/`tabCount` populated. If not, a single `browser.uia.status` explains why and window telemetry continues. |
| 9 | Move the Chrome window by its title bar | `mouse.down`, `mouse.drag.start`, `window.movesize start`, coalesced `window.moved` (≤20/s), `window.moved` + `window.movesize end`, `mouse.drag.end`, `mouse.up`. Final `frame` equals the on-screen rectangle. |
| 10 | Resize by an edge | `window.resized` records with `moved` flag; `previousBounds` chain is continuous. |
| 11 | Maximize / restore (double-click title bar, Win+Up) | `window.resized` + `window.state` (`normal` → `maximized` → `normal`); `keyboard.key` `Win+Up`. |
| 12 | Click, double click, right click | `mouse.click` (press position, `durationMs`, `target.process`), `mouse.doubleclick` after the second click, `button: right`. |
| 13 | Drag inside an app (select text) | drag start/move/end with `distance` and `moves`; no `mouse.click`. |
| 14 | Scroll wheel, horizontal scroll (Shift+wheel or touchpad) | `mouse.wheel` with `ticks` sign and `axis`. |
| 15 | Alt+Tab to a terminal and back | `keyboard.key` `Alt+Tab`, `window.foreground` pairs with `previousHwnd`; typing in the terminal yields only `keyboard.activity` start/stop and `Enter`, never characters. Check the file for any typed text: there must be none. |
| 16 | Hover the sidecar, click BREAK | `sidecar.ui.open` with bounds, `mouse.click` with `target.sidecar: true`, `sidecar.break`, `scene.break` scene 2, BREAK slate `sync.visual`, `sidecar.ui.close`. |
| 17 | Wait > 60 s | Small QR beacon at the edge ~0.3 s; `sync.visual` kind `sync` seq n and `sidecar.sync`; the `timeline` command is unaffected. |
| 18 | Shortcuts | `Ctrl+Alt+F11` records `sidecar.shortcut` + break; `Ctrl+Alt+F10` stops. If a shortcut was already taken by another app, `shortcut.failed` is printed at launch. |
| 19 | STOP | END slate; `sidecar.stop`, `sync.visual` kind `stop`, `session.stop` is the last line; `session.json` status `complete` with `eventCount`, `durationSeconds`. |
| 20 | Kill test | START, interact for a while, end the process from Task Manager. `events.jsonl` is intact up to the last flush. Relaunch: `session.interrupted` printed, manifest status `interrupted` with `recovery.validRecords`; `view`/`timeline` work on it. |
| 21 | scrcpy / other apps | An Android mirror (scrcpy) is just another window: foreground, frame, clicks with `target.process: scrcpy.exe`. |
| 22 | Multi-monitor | Windows on a secondary monitor show `monitor: 1` and coordinates outside the primary bounds (negative if left/above). Slate appears on the monitor under the cursor; beacon on the sidecar's monitor. Manifest `monitors` lists all with DPI. |
| 23 | DPI scaling ≠ 100 % | Click coordinates match physical pixels in the recording (compare a click at a known UI element with the video frame). |
| 24 | Performance | Task Manager: CPU stays low while moving the mouse continuously; `events.jsonl` growth during idle is near zero (only sync beacons). |

Automated tests (any platform): `py -m unittest discover -s tests -v`.
They cover the writer/manifest/recovery, marker encoding, mouse click/double
click/drag/sampling, keyboard whitelist, window tracker coalescing, config
merge, viewer formatting and timeline reconstruction on a synthetic session
(also stored as `examples/session-example`).
