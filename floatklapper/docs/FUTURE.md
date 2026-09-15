# Beyond V1: accessibility recommendations and future telemetry sources

V1 observes Windows from the outside only. Nothing in this document is
implemented; it records the intended direction so the V1 schema stays
compatible with it.

## Accessibility checklist for demonstrated applications

FloatKlapper benefits automatically when applications expose good
accessibility metadata, because that is what Windows UI Automation shows it.
No sidecar-specific code is needed.

Web applications:
- Use semantic HTML controls (`<button>`, `<input>`, `<select>`, `<dialog>`,
  `<nav>`, headings) instead of clickable `<div>`s.
- Give every page a meaningful `<title>`; it becomes the browser tab name and
  window title, which is the primary tab-detection signal.
- Add ARIA labels only where native semantics are missing; keep accessible
  names stable across releases.
- Use appropriate roles and expose selection/expanded/checked state.
- Manage focus deliberately (dialogs, route changes).
- Avoid replacing ordinary controls with canvas/custom widgets without an
  accessibility tree.

Windows applications:
- Expose control names, roles and selection/focus state through UI Automation
  (WinUI/WPF/WinForms do so by default for standard controls).
- Use meaningful, specific window titles that change with the current
  document/view.
- Keep windows as real top-level windows with titles when they represent
  distinct places the user works in.

## Possible future sources

The record envelope already has `source`; new sources add their own types and
never change the meaning of `windows`/`sidecar` records.

| source | Idea |
|---|---|
| `webapp` | A lightweight browser-side script (`telemetry.js`) that applications may load optionally to report exact DOM element interactions, element bounds, navigation, semantic app events, explicit app/page/tab instance identifiers. Conventions could include `data-klippa`, `data-klippa-ignore`, `data-klippa-sensitive`, `Klippa.emit(...)` and an optional `klippa.json`. It would talk to the sidecar locally (e.g. a localhost endpoint that the sidecar opens only while recording). |
| `browser` | A browser extension providing tab/URL/navigation data where UIA is insufficient. |
| `android` | Device-side telemetry (touch, foreground activity) when an Android screen is mirrored; V1 just records the mirroring window. |
| `voice` | Spoken cues ("Klippa mark", "Klippa retake") detected in post-processing and merged onto the timeline. |
| `visual` | Physical cards / shapes / QR markers shown to the camera meaning MARK, RETAKE, BREAK, KEEP, detected in post-processing. |

Suggested type names for merged editorial cues: `cue.mark`, `cue.retake`,
`cue.break`, `cue.keep`, each with `source` indicating how it was detected
and `confidence` where applicable. They can share the `t` timeline once the
video ↔ sidecar clock mapping is known.

## Sidecar-side improvements worth considering

- Subscribe to native UIA `SelectionItem.ElementSelected` events on the tab
  strip instead of trigger-driven checks.
- Optional window thumbnails or hashes at foreground changes for visual
  matching (opt-in; V1 deliberately captures no pixels).
- Configurable per-app ignore list (e.g. never describe windows of a
  particular process).
