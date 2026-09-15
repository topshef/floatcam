# FloatKlapper

FloatKlapper is a small Windows 11 companion that records **synchronised
contextual telemetry** ("Klippa Sidecar" data) alongside whatever screen or
video recorder you already use. It is not a screen recorder. It writes a
timestamped metadata stream describing what was happening on Windows, mouse
interaction, foreground windows and geometry, and the selected browser tab,
so that a later video processor (Klippa) can make better automatic editing
decisions.

It sits beside [FloatCam](../README.md) in this repository and follows the same
approach: a Python/tkinter utility packaged with PyInstaller into a one-file
Windows executable.

Everything is local: no network, no cloud, no browser extension, no
application instrumentation. See [Security and privacy](#security-and-privacy).

## Running from source

Requirements: Windows 11, Python 3.11+ (with tkinter, included in the
python.org installer).

    cd floatklapper
    py -m pip install -r requirements.txt
    py -m floatklapper

Useful variants:

    py -m floatklapper --debug          # print every record to the console while recording
    py -m floatklapper config           # show config path and effective settings
    py -m floatklapper list             # list recorded sessions
    py -m floatklapper view <session>   # readable event log (dir or events.jsonl)
    py -m floatklapper view <session> --follow --all
    py -m floatklapper timeline <session>   # reconstructed foreground/tab intervals

`view`, `timeline` and `list` work on any platform; recording is Windows only.

## Using it

A thin coloured tab docks to the right edge of the primary monitor (grey =
idle, pulsing red = recording). Hover to expand it:

- **START** creates a session directory, shows the START slate and begins
  writing telemetry.
- **BREAK** records a `scene.break` (incrementing scene number) and shows a
  brief BREAK slate.
- **STOP** shows the END slate, flushes and closes the session.
- **⋯** opens the sessions folder or the config file, or quits.

The panel collapses again after the pointer leaves (or a button is used).
Default global shortcuts: `Ctrl+Alt+F9` start, `Ctrl+Alt+F10` stop,
`Ctrl+Alt+F11` break. They are optional and configurable.

Intended workflow: start your screen recorder, press START, demonstrate
things, optionally press BREAK between scenes, press STOP. Starting the
sidecar after the recorder, or stopping either one first, is fine. Klippa
pairs the video with the session using the visual markers, so the video file
never needs to be known while recording.

## Output

Default location: `%USERPROFILE%\Documents\FloatKlapper\sessions\`

    2026-09-15_1432_K7F429A/
        session.json     manifest: schema version, session ID, Windows version,
                         monitors/DPI, enabled telemetry, status, counts
        events.jsonl     one JSON record per line, appended incrementally

Every record has the same envelope:

    {"v":1,"session":"K7F429A","seq":1842,"t":42.518274,
     "utc":"2026-09-15T14:42:18.123Z","source":"windows",
     "type":"mouse.click","data":{...}}

`t` is monotonic elapsed session seconds (QueryPerformanceCounter based) and
is the timeline to use; `utc` is for humans. `seq` increases by one per
record. The complete event catalogue is in [docs/SCHEMA.md](docs/SCHEMA.md);
[examples/session-example](examples/session-example) is a small synthetic
session illustrating it.

Records are flushed after every write and fsynced every two seconds, so
killing the process loses at most the record in flight. On the next launch
any session still marked `recording` is set to `interrupted` (never deleted),
with a recovery note counting the valid records and whether the last line is
truncated. STOP is therefore not required for a session to be usable.

## Synchronisation

FloatKlapper never touches the video. Instead it shows visual markers the
video captures:

| Marker | When | Size / duration |
|---|---|---|
| START slate | START pressed | large, centred on the monitor under the cursor, ~0.8 s |
| sync beacon | every 60 s (configurable) | small QR at the sidecar edge, ~0.3 s |
| BREAK slate | BREAK pressed | large, ~0.8 s |
| END slate | STOP pressed | large, ~0.8 s |

Slates show human-readable text (KLIPPA SIDECAR, event, session ID, sidecar
time) and a high-error-correction QR code. Every QR encodes
`KS1:<kind>:<sessionId>:<tMillis>:<seq>` (kind S/Y/B/E = start/sync/break/end).
Each marker is also written as a `sync.visual` record whose `t` is measured
right after the marker window was mapped, with `bounds` and `monitor` so the
processor knows where to look. The `seq` in the QR matches the record; the
record's `t` is authoritative (the QR carries the requested time, typically a
few milliseconds earlier). Display latency is within about one compositor
frame. With several markers Klippa can solve both clock offset and drift.

## Telemetry collected

- **Mouse**: coalesced `mouse.move` samples (default ≤20 Hz and ≥4 px),
  down/up per button, `mouse.click`, `mouse.doubleclick`, wheel (vertical and
  horizontal), and drags (`drag.start`, denser `drag.move`, `drag.end` with
  start/end/duration/distance). Button and wheel events carry the top-level
  window under the pointer and a `sidecar` flag.
- **Keyboard**: `keyboard.activity` start/stop bursts with key counts. With
  `structuralKeys` enabled: Enter, Escape, Tab, arrows, Home/End/Page keys,
  F-keys, Win, and a whitelist of navigation chords (Ctrl+Tab, Ctrl+W, Ctrl+1..9,
  Alt+Tab, ...). Character keys are never recorded.
- **Windows**: a `window.snapshot` of visible top-level windows at START, then
  `window.foreground`, `window.moved`, `window.resized`, `window.state`
  (normal/minimized/maximized), `window.movesize` start/end, `window.shown`,
  `window.hidden`, `window.closed`, `window.title`. Each carries process
  name/path, PID, HWND, class, window bounds, DWM frame bounds (the visible
  rectangle), client bounds, monitor index and DPI. Everything comes from
  WinEvent hooks (no polling); geometry changes are coalesced per window.
- **Browser tab**: `browser.tab.selected` with browser, tab title, 0-based
  index, tab count and (optionally) the address bar URL. See below.
- **Sidecar**: `session.start/stop`, `sidecar.start/stop/break/sync/shortcut`,
  `sidecar.ui.open/close` (with the control's bounds), `scene.break`,
  `sync.visual`, `sync.visual.end`. Mouse events over the control carry
  `sidecar: true` so Klippa can ignore that attention.

Coordinates are Windows virtual-screen **physical pixels**, origin at the
primary monitor's top-left; monitors left of or above it have negative
coordinates. The process is per-monitor-v2 DPI aware so all values are
physical, and the manifest lists every monitor's bounds, work area and DPI.

## Browser tab detection and its limits

Chrome, Edge, Firefox (plus Brave, Vivaldi, Chromium and Opera by process
name) are inspected through **Windows UI Automation** via `comtypes`. When a
browser window becomes foreground, its title changes, a tab chord is pressed,
the tab bar is clicked, or the periodic check (5 s) is due, the detector finds
the tab strip with a depth-limited walk that skips the web document, reads the
selected `TabItem` and, if enabled, the address bar's Value pattern. Elements
are cached per window; requests are coalesced and rate limited.

Limits:
- Chrome/Edge only expose the browser UI to UIA once a client asks; the first
  query after a browser starts can take a moment and tab names come from the
  page titles.
- Firefox exposes tabs through its own UIA/IA2 bridge; index/count are
  reliable, automation IDs are not.
- Native UIA selection events are not subscribed in V1; detection is
  trigger driven, so a tab switch is normally noticed via the title change
  within tens of milliseconds and always within the periodic check.
- URL capture reads the omnibox value only when it looks like a URL. Disable
  with `browser.captureUrl: false` if URLs may contain secrets.
- If the tab strip cannot be found (unusual layout, kiosk mode, browser
  update) a single `browser.uia.status` record says so and normal window
  telemetry continues.
- If `comtypes` is missing, tab detection is disabled with a status record.

## Configuration

`%APPDATA%\FloatKlapper\config.json` is created with defaults on first run.

| Key | Default | Meaning |
|---|---|---|
| `edge` | `right` | `left`, `right` or `bottom` |
| `monitor` | `primary` | monitor index for the control |
| `autoCollapseDelayMs` | `1500` | collapse delay after leave/click |
| `syncIntervalSeconds` | `60` | periodic beacon interval (0 disables) |
| `slateDurationMs` / `beaconDurationMs` | `800` / `300` | marker durations |
| `slateMonitor` | `cursor` | `cursor`, `primary` or index |
| `outputDir` | `~/Documents/FloatKlapper/sessions` | sessions root |
| `shortcuts.start/stop/break` | `ctrl+alt+F9/F10/F11` | empty string disables |
| `browser.uiaEnabled` / `captureUrl` / `checkIntervalSeconds` | `true` / `true` / `5` | tab detection |
| `mouse.sampling` | `medium` | `low` (10 Hz, 8 px), `medium` (20 Hz, 4 px), `high` (60 Hz, 1 px) |
| `keyboard.structuralKeys` / `idleStopMs` | `true` / `1500` | see Telemetry |
| `windows.locationIntervalMs` | `50` | per-window move/resize coalescing |
| `session.includeHostname` | `false` | adds hostname to session.json |

## Building an executable

Same workflow as FloatCam (PyInstaller, one-file, windowed):

    cd floatklapper
    py -m pip install -r requirements.txt -r requirements-dev.txt
    .\build.ps1

Produces `dist\FloatKlapper.exe` and prints its SHA-256. The spec
pre-generates the comtypes UI Automation wrapper so no code generation
happens at runtime. The executable has no console; use `py -m floatklapper
--debug` from source when you want the live event log, or run
`py -m floatklapper view <session> --follow` in a second terminal.

## Security and privacy

- Local only. No network access of any kind.
- No keylogging: character keys and text are never written. Only activity
  bursts, a fixed set of navigation keys/chords and the configured shortcuts.
- No screenshots, no video, no clipboard, no window contents, no application
  memory. Windows are described by title, process, geometry and state only.
- Browser inspection reads the tab strip and (optionally) the address bar via
  the public accessibility API; nothing inside pages, forms or passwords.
- Global low-level mouse/keyboard hooks exist only while a session is
  recording. While idle only `RegisterHotKey` shortcuts are registered.
- Session files contain window titles and (optionally) URLs; treat them like
  the recording itself. A `deviceId` (hash of hostname+user) is included;
  the hostname itself only if `session.includeHostname` is set.

## Testing

Automated (any platform, no Windows APIs involved):

    py -m unittest discover -s tests -v      # or .\run_tests.ps1

Manual Windows checklist and what to verify in the output: [docs/TESTING.md](docs/TESTING.md).

## More documentation

- [docs/SCHEMA.md](docs/SCHEMA.md): every record type and its fields.
- [docs/TESTING.md](docs/TESTING.md): manual test plan.
- [docs/FUTURE.md](docs/FUTURE.md): accessibility recommendations for
  demonstrated apps and the (unimplemented) richer-telemetry architecture.
