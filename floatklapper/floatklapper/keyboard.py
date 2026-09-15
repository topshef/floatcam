"""Keyboard activity logic (deliberately NOT a keylogger) and shortcut parsing.

Only these things are ever recorded:
  * keyboard.activity start / stop (bursts of typing, with key counts)
  * optionally structural / navigation keys (Enter, Escape, Tab, arrows,
    Home/End/Page keys, F-keys, Windows key) and a whitelist of navigation
    chords (Ctrl+Tab, Ctrl+W, Alt+Tab, Ctrl+1..9 ...)
Character keys, digits and punctuation are never recorded on their own.
"""

from __future__ import annotations

# Virtual-key codes (subset).
VK_BACK, VK_TAB, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU = 0x08, 0x09, 0x0D, 0x10, 0x11, 0x12
VK_ESCAPE, VK_SPACE = 0x1B, 0x20
VK_PRIOR, VK_NEXT, VK_END, VK_HOME = 0x21, 0x22, 0x23, 0x24
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN = 0x25, 0x26, 0x27, 0x28
VK_INSERT, VK_DELETE = 0x2D, 0x2E
VK_LWIN, VK_RWIN = 0x5B, 0x5C
VK_F1 = 0x70
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5

MODIFIER_VKS = {
    VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN,
    VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU,
}

STRUCTURAL_KEYS = {
    VK_RETURN: "Enter",
    VK_ESCAPE: "Escape",
    VK_TAB: "Tab",
    VK_PRIOR: "PageUp",
    VK_NEXT: "PageDown",
    VK_END: "End",
    VK_HOME: "Home",
    VK_LEFT: "Left",
    VK_UP: "Up",
    VK_RIGHT: "Right",
    VK_DOWN: "Down",
    VK_LWIN: "Win",
    VK_RWIN: "Win",
}
for _i in range(12):
    STRUCTURAL_KEYS[VK_F1 + _i] = f"F{_i + 1}"

# Navigation chords that may be recorded (modifier set, key name).
# Letters/digits appear ONLY inside these chords, never on their own.
NAV_CHORDS = {
    (frozenset({"ctrl"}), "Tab"),
    (frozenset({"ctrl", "shift"}), "Tab"),
    (frozenset({"ctrl"}), "W"),
    (frozenset({"ctrl"}), "T"),
    (frozenset({"ctrl", "shift"}), "T"),
    (frozenset({"ctrl"}), "N"),
    (frozenset({"ctrl"}), "PageUp"),
    (frozenset({"ctrl"}), "PageDown"),
    (frozenset({"alt"}), "Tab"),
    (frozenset({"alt", "shift"}), "Tab"),
    (frozenset({"alt"}), "F4"),
    (frozenset({"alt"}), "Left"),
    (frozenset({"alt"}), "Right"),
    (frozenset({"win"}), "D"),
    (frozenset({"win"}), "Tab"),
    (frozenset({"win"}), "Left"),
    (frozenset({"win"}), "Right"),
    (frozenset({"win"}), "Up"),
    (frozenset({"win"}), "Down"),
}
for _d in range(1, 10):
    NAV_CHORDS.add((frozenset({"ctrl"}), str(_d)))
    NAV_CHORDS.add((frozenset({"win"}), str(_d)))

# Chords that very likely changed the selected browser tab.
BROWSER_TAB_CHORDS = {
    "Ctrl+Tab", "Ctrl+Shift+Tab", "Ctrl+W", "Ctrl+T", "Ctrl+Shift+T", "Ctrl+N",
    "Ctrl+PageUp", "Ctrl+PageDown",
} | {f"Ctrl+{d}" for d in range(1, 10)}

MOD_ORDER = ("ctrl", "alt", "shift", "win")
MOD_LABEL = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}


def key_name(vk: int) -> str | None:
    """Name for a structural key or a letter/digit (used for chords only)."""
    if vk in STRUCTURAL_KEYS:
        return STRUCTURAL_KEYS[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    return None


def chord_label(modifiers: set[str], key: str) -> str:
    mods = [MOD_LABEL[m] for m in MOD_ORDER if m in modifiers]
    return "+".join(mods + [key])


class KeyboardTracker:
    def __init__(self, structural_keys: bool = True, idle_stop_s: float = 1.5) -> None:
        self.structural_keys = structural_keys
        self.idle_stop_s = idle_stop_s
        self._active_since: float | None = None
        self._last_key_t = 0.0
        self._count = 0

    def on_key(self, t: float, vk: int, down: bool, modifiers: set[str] | None = None) -> list[tuple[str, dict]]:
        if not down:
            return []
        modifiers = set(modifiers or ())
        events: list[tuple[str, dict]] = []
        if self._active_since is None:
            self._active_since = t
            self._count = 0
            events.append(("keyboard.activity", {"state": "start"}))
        self._last_key_t = t
        self._count += 1

        if not self.structural_keys or vk in MODIFIER_VKS and vk not in (VK_LWIN, VK_RWIN):
            return events
        name = key_name(vk)
        if name is None:
            return events
        if vk in STRUCTURAL_KEYS and not (modifiers - {"shift"}):
            events.append(("keyboard.key", {"key": name, "modifiers": sorted(modifiers), "chord": chord_label(modifiers, name)}))
            return events
        if (frozenset(modifiers), name) in NAV_CHORDS:
            events.append(("keyboard.key", {"key": name, "modifiers": sorted(modifiers), "chord": chord_label(modifiers, name)}))
        return events

    def tick(self, t: float) -> list[tuple[str, dict]]:
        if self._active_since is not None and (t - self._last_key_t) >= self.idle_stop_s:
            data = {
                "state": "stop",
                "keys": self._count,
                "durationMs": int(round((self._last_key_t - self._active_since) * 1000)),
            }
            self._active_since = None
            self._count = 0
            return [("keyboard.activity", data)]
        return []

    def flush(self, t: float) -> list[tuple[str, dict]]:
        """Close an open activity burst (used at STOP)."""
        if self._active_since is None:
            return []
        self._last_key_t = t - self.idle_stop_s
        return self.tick(t)


# ------------------------------------------------------------ shortcuts
_NAMED_VK = {
    "enter": VK_RETURN, "return": VK_RETURN, "esc": VK_ESCAPE, "escape": VK_ESCAPE,
    "tab": VK_TAB, "space": VK_SPACE, "backspace": VK_BACK, "insert": VK_INSERT,
    "delete": VK_DELETE, "home": VK_HOME, "end": VK_END, "pageup": VK_PRIOR,
    "pagedown": VK_NEXT, "left": VK_LEFT, "up": VK_UP, "right": VK_RIGHT, "down": VK_DOWN,
    "pause": 0x13, "scrolllock": 0x91, "printscreen": 0x2C, "numlock": 0x90,
}
for _i in range(24):
    _NAMED_VK[f"f{_i + 1}"] = VK_F1 + _i

_MOD_ALIASES = {
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
    "win": "win", "windows": "win", "super": "win", "meta": "win",
}


def parse_shortcut(spec: str) -> tuple[frozenset[str], int] | None:
    """'ctrl+alt+F9' -> (frozenset({'ctrl','alt'}), 0x78). None if empty/invalid."""
    if not spec or not spec.strip():
        return None
    parts = [p.strip().lower() for p in spec.replace("-", "+").split("+") if p.strip()]
    if not parts:
        return None
    key = parts[-1]
    mods: set[str] = set()
    for m in parts[:-1]:
        if m not in _MOD_ALIASES:
            return None
        mods.add(_MOD_ALIASES[m])
    if key in _NAMED_VK:
        vk = _NAMED_VK[key]
    elif len(key) == 1 and (key.isdigit() or "a" <= key <= "z"):
        vk = ord(key.upper())
    else:
        return None
    return frozenset(mods), vk
