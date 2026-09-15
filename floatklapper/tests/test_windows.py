import unittest

from floatklapper.windows import (
    EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE, EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_SHOW,
    EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_MOVESIZEEND, EVENT_SYSTEM_MOVESIZESTART, OBJID_WINDOW, WindowTracker,
)

OWN_PID = 4242


class FakeQuery:
    def __init__(self):
        self.windows = {}
        self.fg = 0

    def add(self, hwnd, title="", process="chrome.exe", pid=100, bounds=(0, 0, 800, 600), state="normal", visible=True, cloaked=False, top_level=True):
        self.windows[hwnd] = {
            "hwnd": hwnd, "title": title, "className": "X", "pid": pid, "process": process, "path": None,
            "bounds": list(bounds), "frame": list(bounds), "client": list(bounds), "state": state, "monitor": 0,
            "dpi": 96, "visible": visible, "cloaked": cloaked, "_top": top_level,
        }

    def is_top_level(self, hwnd):
        return hwnd in self.windows and self.windows[hwnd]["_top"]

    def window_info(self, hwnd):
        w = self.windows.get(hwnd)
        if w is None:
            return None
        return {k: v for k, v in w.items() if not k.startswith("_")}

    def enum_top_level(self):
        return [h for h, w in self.windows.items() if w["_top"] and w["visible"]]

    def foreground(self):
        return self.fg


def types(events):
    return [e[0] for e in events]


class WindowTrackerTests(unittest.TestCase):
    def setUp(self):
        self.q = FakeQuery()
        self.q.add(1, "KPay Swap - Google Chrome", bounds=(100, 100, 1200, 800))
        self.q.add(2, "Terminal", process="windowsterminal.exe", pid=200, bounds=(0, 0, 900, 700))
        self.q.add(3, "", process="chrome.exe")  # untitled popup
        self.q.add(9, "FloatKlapper", process="python.exe", pid=OWN_PID, bounds=(1900, 400, 10, 180))
        self.q.fg = 1
        self.t = WindowTracker(self.q, OWN_PID, location_interval_s=0.05)

    def test_snapshot(self):
        ev = self.t.snapshot(0.0)
        self.assertEqual(types(ev), ["window.snapshot", "window.foreground"])
        titles = [w["title"] for w in ev[0][1]["windows"]]
        self.assertIn("KPay Swap - Google Chrome", titles)
        self.assertNotIn("", titles)
        own = [w for w in ev[0][1]["windows"] if w["pid"] == OWN_PID]
        self.assertTrue(own and own[0]["sidecar"])
        self.assertEqual(ev[1][1]["hwnd"], 1)
        self.assertIsNone(ev[1][1]["previousHwnd"])

    def test_foreground_switch(self):
        self.t.snapshot(0.0)
        ev = self.t.on_winevent(1.0, EVENT_SYSTEM_FOREGROUND, 2, OBJID_WINDOW, 0)
        self.assertEqual(types(ev), ["window.foreground"])
        self.assertEqual(ev[0][1]["process"], "windowsterminal.exe")
        self.assertEqual(ev[0][1]["previousHwnd"], 1)
        self.assertEqual(self.t.foreground_info["hwnd"], 2)
        # child objects are ignored
        self.assertEqual(self.t.on_winevent(1.1, EVENT_SYSTEM_FOREGROUND, 2, OBJID_WINDOW, 5), [])
        self.assertEqual(self.t.on_winevent(1.1, EVENT_SYSTEM_FOREGROUND, 2, -4, 0), [])

    def test_move_and_resize_coalesced(self):
        self.t.snapshot(0.0)
        self.assertEqual(self.t.on_winevent(1.0, EVENT_SYSTEM_MOVESIZESTART, 1)[0][0], "window.movesize")
        # 20 location changes within 20ms -> at most one immediate record
        emitted = []
        for i in range(1, 21):
            self.q.windows[1]["bounds"] = [100 + i * 5, 100, 1200, 800]
            self.q.windows[1]["frame"] = list(self.q.windows[1]["bounds"])
            emitted += self.t.on_winevent(1.0 + i * 0.001, EVENT_OBJECT_LOCATIONCHANGE, 1)
        self.assertEqual(types(emitted), ["window.moved"])  # first change goes out immediately
        self.assertEqual(emitted[0][1]["previousBounds"], [100, 100, 1200, 800])
        self.assertEqual(self.t.tick(1.03), [])  # interval not elapsed: still coalescing
        ev = self.t.tick(1.1)
        self.assertEqual(types(ev), ["window.moved"])
        self.assertEqual(ev[0][1]["bounds"], [200, 100, 1200, 800])
        self.assertEqual(ev[0][1]["previousBounds"], [105, 100, 1200, 800])
        # Resize
        self.q.windows[1]["bounds"] = [200, 100, 1400, 900]
        self.q.windows[1]["frame"] = [200, 100, 1400, 900]
        ev = self.t.on_winevent(2.0, EVENT_SYSTEM_MOVESIZEEND, 1)
        self.assertEqual(types(ev), ["window.resized", "window.movesize"])
        self.assertFalse(ev[0][1]["moved"])
        self.assertEqual(ev[1][1]["phase"], "end")
        # Unchanged geometry emits nothing
        self.assertEqual(self.t.on_winevent(3.0, EVENT_OBJECT_LOCATIONCHANGE, 1), [])

    def test_state_change(self):
        self.t.snapshot(0.0)
        self.q.windows[1]["state"] = "maximized"
        self.q.windows[1]["bounds"] = [0, 0, 1920, 1040]
        ev = self.t.on_winevent(1.0, EVENT_OBJECT_LOCATIONCHANGE, 1)
        self.assertEqual(types(ev), ["window.resized", "window.state"])
        self.assertEqual(ev[1][1]["previousState"], "normal")
        self.assertEqual(ev[1][1]["state"], "maximized")

    def test_title_change(self):
        self.t.snapshot(0.0)
        self.q.windows[1]["title"] = "Settings - Google Chrome"
        ev = self.t.on_winevent(1.0, EVENT_OBJECT_NAMECHANGE, 1)
        self.assertEqual(types(ev), ["window.title"])
        self.assertEqual(ev[0][1]["previousTitle"], "KPay Swap - Google Chrome")
        self.assertTrue(ev[0][1]["foreground"])
        self.assertEqual(self.t.on_winevent(1.1, EVENT_OBJECT_NAMECHANGE, 1), [])  # unchanged

    def test_show_hide_close(self):
        self.t.snapshot(0.0)
        self.q.add(5, "scrcpy", process="scrcpy.exe", pid=300)
        ev = self.t.on_winevent(1.0, EVENT_OBJECT_SHOW, 5)
        self.assertEqual(types(ev), ["window.shown"])
        self.assertTrue(ev[0][1]["firstSeen"])
        self.assertEqual(self.t.on_winevent(1.1, EVENT_OBJECT_SHOW, 3), [])  # untitled popup ignored
        self.assertEqual(self.t.on_winevent(1.2, EVENT_OBJECT_SHOW, 9), [])  # own window ignored
        ev = self.t.on_winevent(2.0, EVENT_OBJECT_HIDE, 5)
        self.assertEqual(types(ev), ["window.hidden"])
        ev = self.t.on_winevent(3.0, EVENT_OBJECT_DESTROY, 5)
        self.assertEqual(types(ev), ["window.closed"])
        self.assertEqual(self.t.on_winevent(3.1, EVENT_OBJECT_DESTROY, 5), [])
        self.assertEqual(self.t.on_winevent(3.2, EVENT_OBJECT_DESTROY, 777), [])

    def test_own_window_geometry_is_not_logged_but_foreground_is_tagged(self):
        self.t.snapshot(0.0)
        self.q.windows[9]["bounds"] = [1700, 400, 190, 215]
        self.assertEqual(self.t.on_winevent(1.0, EVENT_OBJECT_LOCATIONCHANGE, 9), [])
        ev = self.t.on_winevent(1.1, EVENT_SYSTEM_FOREGROUND, 9)
        self.assertTrue(ev[0][1]["sidecar"])


if __name__ == "__main__":
    unittest.main()
