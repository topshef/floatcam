import io
import json
import tempfile
import unittest
from pathlib import Path

from floatklapper.clock import SessionClock
from floatklapper.config import DEFAULTS, load_config, output_dir
from floatklapper.session import SessionWriter, iter_records
from floatklapper.viewer import build_timeline, format_record, timeline, view


def synthetic_session(root: Path) -> SessionWriter:
    """A small but representative session exercising the schema end to end."""
    clock = SessionClock()
    w = SessionWriter(root, "K7F429A", clock, fsync_interval=0)
    e = w.emit
    chrome = {"hwnd": 11, "pid": 100, "process": "chrome.exe", "title": "KPay Swap - Google Chrome",
              "bounds": [400, 60, 1440, 900], "frame": [408, 60, 1424, 892], "state": "normal", "monitor": 0, "dpi": 96}
    e("session.start", {"sessionId": "K7F429A"}, source="sidecar", t=0.0)
    e("sidecar.start", {"trigger": "button"}, source="sidecar", t=0.001)
    e("sync.visual", {"kind": "start", "seq": 0, "payload": "KS1:S:K7F429A:1:0", "markerT": 0.001, "bounds": [500, 200, 600, 600]}, source="sidecar", t=0.034)
    e("window.foreground", chrome, t=14.208)
    e("browser.tab.selected", {"browser": "chrome", "hwnd": 11, "tabTitle": "KPay Swap", "tabIndex": 2, "tabCount": 5, "method": "uia"}, t=14.214)
    e("mouse.down", {"button": "left", "x": 1241, "y": 681, "target": {"hwnd": 11, "sidecar": False}}, t=16.800)
    e("mouse.up", {"button": "left", "x": 1241, "y": 681, "target": {"hwnd": 11, "sidecar": False}}, t=16.822)
    e("mouse.click", {"button": "left", "x": 1241, "y": 681, "durationMs": 22, "target": {"hwnd": 11, "sidecar": False}}, t=16.822)
    e("mouse.drag.start", {"button": "left", "x": 1241, "y": 681, "downT": 17.05}, t=17.108)
    e("mouse.drag.move", {"button": "left", "x": 1000, "y": 500}, t=17.4)
    e("window.moved", {**chrome, "bounds": [420, 80, 1440, 900], "frame": [420, 80, 1400, 900], "previousBounds": [400, 60, 1440, 900]}, t=17.842)
    e("mouse.drag.end", {"button": "left", "startX": 1241, "startY": 681, "endX": 852, "endY": 391, "durationMs": 851, "distance": 486.5, "moves": 12}, t=17.901)
    e("browser.tab.selected", {"browser": "chrome", "hwnd": 11, "tabTitle": "Offline Signer", "tabIndex": 3, "tabCount": 5, "method": "uia", "url": "signer.local/verify"}, t=20.5)
    e("mouse.wheel", {"x": 900, "y": 500, "axis": "vertical", "delta": -120, "ticks": -1.0, "target": {"hwnd": 11}}, t=21.0)
    e("sync.visual", {"kind": "sync", "seq": 1, "payload": "KS1:Y:K7F429A:24000:1", "markerT": 24.0, "bounds": [1740, 300, 180, 180]}, source="sidecar", t=24.0)
    e("sidecar.ui.open", {"bounds": [1730, 400, 190, 215]}, source="sidecar", t=25.0)
    e("mouse.click", {"button": "left", "x": 1800, "y": 450, "durationMs": 30, "target": {"hwnd": 99, "pid": 4242, "sidecar": True}}, t=25.5)
    e("sidecar.break", {"trigger": "button", "scene": 2}, source="sidecar", t=25.5)
    e("scene.break", {"scene": 2}, source="sidecar", t=25.5)
    e("window.foreground", {"hwnd": 22, "pid": 200, "process": "windowsterminal.exe", "title": "PowerShell", "bounds": [0, 0, 900, 700], "frame": [0, 0, 900, 700], "state": "normal", "monitor": 0}, t=30.0)
    e("keyboard.activity", {"state": "start"}, t=31.0)
    e("keyboard.key", {"key": "Enter", "modifiers": [], "chord": "Enter"}, t=33.0)
    e("keyboard.activity", {"state": "stop", "keys": 14, "durationMs": 2000}, t=34.5)
    e("mouse.doubleclick", {"button": "left", "x": 300, "y": 300, "target": {"hwnd": 22}}, t=35.0)
    e("sidecar.stop", {"trigger": "shortcut"}, source="sidecar", t=40.0)
    e("sync.visual", {"kind": "stop", "seq": 2, "payload": "KS1:E:K7F429A:40000:2", "markerT": 40.0, "bounds": [500, 200, 600, 600]}, source="sidecar", t=40.03)
    e("session.stop", {"scenes": 2, "syncMarkers": 1}, source="sidecar", t=40.9)
    w.close(extra={"scenes": 2, "syncMarkers": 1})
    return w


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.writer = synthetic_session(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_format_lines_match_spec_style(self):
        lines = [format_record(r) for r in iter_records(self.writer.events_path)]
        text = "\n".join(lines)
        self.assertIn("00:14.208  FOREGROUND    chrome.exe  \"KPay Swap - Google Chrome\"  [408,60,1424,892]", text)
        self.assertIn("00:14.214  TAB           KPay Swap  #3/5", text)
        self.assertIn("00:16.822  CLICK         1241,681", text)
        self.assertIn("00:17.108  DRAG START    1241,681  left", text)
        self.assertIn("00:17.842  WINDOW MOVE   chrome.exe → [420,80,1400,900]", text)
        self.assertIn("00:17.901  DRAG END      852,391  851ms", text)
        self.assertIn("00:24.000  SYNC          #1  sync", text)
        self.assertIn("00:25.500  CLICK         1800,450  (sidecar)", text)
        self.assertIn("00:25.500  BREAK         scene 2", text)
        self.assertIn("00:33.000  KEY           Enter", text)
        self.assertIn("00:35.000  DBLCLICK      300,300", text)

    def test_view_hides_noise_by_default(self):
        out = io.StringIO()
        self.assertEqual(view(self.writer.dir, out=out), 0)
        text = out.getvalue()
        self.assertNotIn("DRAG MOVE", text)
        self.assertIn("-- 27 records", text)
        out = io.StringIO()
        view(self.writer.dir, show_all=True, out=out)
        self.assertIn("DRAG MOVE", out.getvalue())
        out = io.StringIO()
        view(self.writer.dir, types={"browser."}, out=out)
        self.assertEqual(out.getvalue().count("TAB "), 2)

    def test_timeline_reconstruction(self):
        intervals = build_timeline(iter_records(self.writer.events_path))
        # chrome/KPay Swap -> chrome/Offline Signer -> terminal
        self.assertEqual([(i["process"], i["tab"]) for i in intervals],
                         [("chrome.exe", "KPay Swap"), ("chrome.exe", "Offline Signer"), ("windowsterminal.exe", None)])
        first, second, third = intervals
        self.assertEqual((first["start"], first["end"]), (14.208, 20.5))
        self.assertEqual(first["bounds"], [420, 80, 1400, 900])  # geometry follows the move
        self.assertEqual(first["clicks"], 1)
        self.assertEqual(first["drags"], 1)
        self.assertEqual(second["wheels"], 1)
        self.assertEqual(second["clicks"], 0)  # the sidecar click is excluded
        self.assertEqual(third["clicks"], 1)  # double click counted once as an interaction
        self.assertEqual(third["end"], 40.9)
        out = io.StringIO()
        self.assertEqual(timeline(self.writer.dir, out=out), 0)
        self.assertIn("tab: KPay Swap", out.getvalue())

    def test_records_are_valid_json_lines_with_increasing_seq(self):
        seqs = [r["seq"] for r in iter_records(self.writer.events_path)]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
        ts = [r["t"] for r in iter_records(self.writer.events_path)]
        self.assertEqual(ts, sorted(ts))


class ConfigTests(unittest.TestCase):
    def test_defaults_and_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = load_config(path)
            self.assertTrue(path.exists())
            self.assertEqual(cfg, DEFAULTS)
            path.write_text(json.dumps({"edge": "left", "browser": {"captureUrl": False}, "outputDir": "~/x"}), encoding="utf-8")
            cfg = load_config(path)
            self.assertEqual(cfg["edge"], "left")
            self.assertFalse(cfg["browser"]["captureUrl"])
            self.assertTrue(cfg["browser"]["uiaEnabled"])  # untouched sibling kept
            self.assertEqual(output_dir(cfg), Path.home() / "x")
            path.write_text("{ not json", encoding="utf-8")
            self.assertEqual(load_config(path), DEFAULTS)


if __name__ == "__main__":
    unittest.main()
