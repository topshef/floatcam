import unittest

from floatklapper.keyboard import (
    VK_CONTROL, VK_ESCAPE, VK_F1, VK_RETURN, VK_TAB, KeyboardTracker, key_name, parse_shortcut,
)


def types(events):
    return [e[0] for e in events]


class KeyboardTests(unittest.TestCase):
    def test_activity_start_stop_without_text(self):
        k = KeyboardTracker(structural_keys=True, idle_stop_s=1.0)
        ev = k.on_key(1.0, ord("H"), True)
        self.assertEqual(types(ev), ["keyboard.activity"])
        self.assertEqual(ev[0][1]["state"], "start")
        for i, ch in enumerate("ello world"):
            ev = k.on_key(1.1 + i * 0.1, ord(ch.upper()) if ch != " " else 0x20, True)
            self.assertEqual(ev, [], f"character key {ch!r} must not be recorded")
        self.assertEqual(k.tick(2.5), [])
        ev = k.tick(3.5)
        self.assertEqual(types(ev), ["keyboard.activity"])
        self.assertEqual(ev[0][1]["state"], "stop")
        self.assertEqual(ev[0][1]["keys"], 11)
        # Key-up events are ignored entirely.
        self.assertEqual(k.on_key(4.0, ord("A"), False), [])

    def test_structural_keys(self):
        k = KeyboardTracker(structural_keys=True)
        ev = k.on_key(1.0, VK_RETURN, True)
        self.assertEqual(types(ev), ["keyboard.activity", "keyboard.key"])
        self.assertEqual(ev[1][1]["key"], "Enter")
        self.assertEqual(k.on_key(1.1, VK_ESCAPE, True)[0][1]["key"], "Escape")
        self.assertEqual(k.on_key(1.2, VK_F1 + 4, True)[0][1]["key"], "F5")
        # Ctrl+Enter is not a whitelisted chord: activity only, no key record.
        self.assertEqual(k.on_key(1.3, VK_RETURN, True, {"ctrl"}), [])

    def test_navigation_chords_only(self):
        k = KeyboardTracker(structural_keys=True)
        k.on_key(1.0, VK_CONTROL, True)
        ev = k.on_key(1.1, VK_TAB, True, {"ctrl"})
        self.assertEqual(ev[0][1]["chord"], "Ctrl+Tab")
        ev = k.on_key(1.2, ord("2"), True, {"ctrl"})
        self.assertEqual(ev[0][1]["chord"], "Ctrl+2")
        # Ctrl+C / Ctrl+V are not navigation and are never recorded.
        self.assertEqual(k.on_key(1.3, ord("C"), True, {"ctrl"}), [])
        self.assertEqual(k.on_key(1.4, ord("V"), True, {"ctrl"}), [])
        # Plain digits/letters never recorded.
        self.assertEqual(k.on_key(1.5, ord("2"), True), [])

    def test_structural_disabled(self):
        k = KeyboardTracker(structural_keys=False)
        ev = k.on_key(1.0, VK_RETURN, True)
        self.assertEqual(types(ev), ["keyboard.activity"])

    def test_flush(self):
        k = KeyboardTracker(idle_stop_s=1.5)
        k.on_key(1.0, ord("A"), True)
        ev = k.flush(1.2)
        self.assertEqual(ev[0][1]["state"], "stop")

    def test_key_name(self):
        self.assertEqual(key_name(VK_TAB), "Tab")
        self.assertEqual(key_name(ord("Q")), "Q")
        self.assertIsNone(key_name(0xBA))  # OEM_1 (;:) is never named

    def test_parse_shortcut(self):
        self.assertEqual(parse_shortcut("ctrl+alt+F9"), (frozenset({"ctrl", "alt"}), VK_F1 + 8))
        self.assertEqual(parse_shortcut("Ctrl+Shift+B"), (frozenset({"ctrl", "shift"}), ord("B")))
        self.assertEqual(parse_shortcut("win+escape"), (frozenset({"win"}), VK_ESCAPE))
        self.assertIsNone(parse_shortcut(""))
        self.assertIsNone(parse_shortcut("hyper+x"))
        self.assertIsNone(parse_shortcut("ctrl+bogus"))


if __name__ == "__main__":
    unittest.main()
