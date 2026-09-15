import unittest

from floatklapper.mouse import MouseTracker


def types(events):
    return [e[0] for e in events]


class MouseTests(unittest.TestCase):
    def test_click_and_double_click(self):
        m = MouseTracker(double_click_s=0.5, double_click_px=4, drag_px=5)
        ev = m.on_button(1.0, "left", True, 100, 100)
        self.assertEqual(types(ev), ["mouse.down"])
        ev = m.on_button(1.1, "left", False, 101, 100)
        self.assertEqual(types(ev), ["mouse.up", "mouse.click"])
        click = ev[1][1]
        self.assertEqual((click["x"], click["y"], click["button"]), (100, 100, "left"))
        self.assertEqual(click["durationMs"], 100)
        m.on_button(1.3, "left", True, 101, 101)
        ev = m.on_button(1.35, "left", False, 101, 101)
        self.assertEqual(types(ev), ["mouse.up", "mouse.click", "mouse.doubleclick"])
        # A third click is a fresh single click, not another double.
        m.on_button(1.5, "left", True, 101, 101)
        ev = m.on_button(1.55, "left", False, 101, 101)
        self.assertEqual(types(ev), ["mouse.up", "mouse.click"])

    def test_right_click_no_double_across_buttons(self):
        m = MouseTracker()
        m.on_button(1.0, "left", True, 10, 10)
        m.on_button(1.05, "left", False, 10, 10)
        m.on_button(1.1, "right", True, 10, 10)
        ev = m.on_button(1.15, "right", False, 10, 10)
        self.assertEqual(types(ev), ["mouse.up", "mouse.click"])
        self.assertEqual(ev[1][1]["button"], "right")

    def test_drag(self):
        m = MouseTracker(sampling="high", drag_px=5)
        m.on_button(1.0, "left", True, 100, 100)
        self.assertEqual(types(m.on_move(1.01, 102, 100)), ["mouse.move"])  # under threshold: plain move
        ev = m.on_move(1.02, 110, 100)
        self.assertEqual(types(ev), ["mouse.drag.start", "mouse.drag.move"])
        self.assertEqual((ev[0][1]["x"], ev[0][1]["y"]), (100, 100))
        self.assertEqual(ev[0][1]["downT"], 1.0)
        for i in range(1, 20):
            m.on_move(1.02 + i * 0.05, 110 + i * 10, 100 + i * 5)
        ev = m.on_button(2.5, "left", False, 300, 195)
        self.assertEqual(types(ev), ["mouse.up", "mouse.drag.end"])
        end = ev[1][1]
        self.assertEqual((end["startX"], end["startY"], end["endX"], end["endY"]), (100, 100, 300, 195))
        self.assertEqual(end["durationMs"], 1500)
        self.assertGreater(end["moves"], 5)
        self.assertFalse(m.dragging)
        # No click is synthesised for a drag.
        self.assertNotIn("mouse.click", types(ev))

    def test_move_sampling_and_idle_flush(self):
        m = MouseTracker(sampling="medium")  # 50 ms, 4 px
        self.assertEqual(types(m.on_move(0.000, 0, 0)), ["mouse.move"])
        self.assertEqual(m.on_move(0.010, 1, 0), [])
        self.assertEqual(m.on_move(0.020, 2, 0), [])
        self.assertEqual(types(m.on_move(0.060, 10, 0)), ["mouse.move"])
        self.assertEqual(m.on_move(0.070, 12, 0), [])
        self.assertEqual(m.tick(0.100), [])
        ev = m.tick(0.200)
        self.assertEqual(types(ev), ["mouse.move"])
        self.assertEqual((ev[0][1]["x"], ev[0][1]["y"]), (12, 0))
        self.assertEqual(m.tick(0.300), [])

    def test_high_frequency_moves_are_bounded(self):
        m = MouseTracker(sampling="medium")
        emitted = 0
        for i in range(1000):  # 1 kHz for one second, moving 2 px per step
            emitted += len(m.on_move(i / 1000.0, i * 2, 0))
        self.assertLessEqual(emitted, 25)
        self.assertGreaterEqual(emitted, 15)

    def test_wheel(self):
        m = MouseTracker()
        ev = m.on_wheel(1.0, 5, 6, -240, False)
        self.assertEqual(types(ev), ["mouse.wheel"])
        self.assertEqual(ev[0][1]["ticks"], -2.0)
        ev = m.on_wheel(1.1, 5, 6, 120, True)
        self.assertEqual(ev[0][1]["axis"], "horizontal")

    def test_up_without_down_is_only_up(self):
        m = MouseTracker()
        ev = m.on_button(1.0, "left", False, 0, 0)
        self.assertEqual(types(ev), ["mouse.up"])


if __name__ == "__main__":
    unittest.main()
