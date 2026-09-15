import json
import tempfile
import unittest
from pathlib import Path

from floatklapper.clock import SessionClock
from floatklapper.session import (
    STATUS_COMPLETE, STATUS_INTERRUPTED, STATUS_RECORDING, SessionWriter, generate_session_id, inspect_events,
    iter_records, mark_interrupted_sessions, read_manifest,
)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_session_id(self):
        sid = generate_session_id()
        self.assertEqual(len(sid), 7)
        self.assertTrue(sid.isupper() or sid.isdigit())
        self.assertFalse(set("01OI") & set(sid))

    def test_writer_incremental_and_manifest(self):
        clock = SessionClock()
        w = SessionWriter(self.root, "K7F429A", clock, manifest={"custom": 1}, fsync_interval=0)
        self.assertTrue(w.dir.name.endswith("_K7F429A"))
        m = read_manifest(w.manifest_path)
        self.assertEqual(m["status"], STATUS_RECORDING)
        self.assertEqual(m["custom"], 1)
        r1 = w.emit("mouse.click", {"x": 1, "y": 2}, t=0.5)
        r2 = w.emit("sidecar.sync", {}, source="sidecar", t=1.0)
        self.assertEqual((r1["seq"], r2["seq"]), (1, 2))
        # Visible on disk before close (crash safety).
        lines = w.events_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        rec = json.loads(lines[0])
        for key in ("v", "session", "seq", "t", "utc", "source", "type", "data"):
            self.assertIn(key, rec)
        self.assertEqual(rec["v"], 1)
        self.assertEqual(rec["t"], 0.5)
        self.assertTrue(rec["utc"].endswith("Z"))
        w.close()
        m = read_manifest(w.manifest_path)
        self.assertEqual(m["status"], STATUS_COMPLETE)
        self.assertEqual(m["eventCount"], 2)
        self.assertIsNone(w.emit("after.close"))

    def test_interrupted_session_is_marked_not_deleted(self):
        clock = SessionClock()
        w = SessionWriter(self.root, "ABCDEFG", clock, fsync_interval=0)
        w.emit("mouse.click", {"x": 1, "y": 2}, t=0.25)
        w.emit("mouse.click", {"x": 3, "y": 4}, t=0.75)
        # Simulate a crash: append a half-written line and never close.
        with open(w.events_path, "a", encoding="utf-8") as fh:
            fh.write('{"v":1,"session":"ABCDEFG","seq":3,"t":0.9,"ty')
        w._fh.close()  # the crashed process is gone; release the handle for the test
        marked = mark_interrupted_sessions(self.root)
        self.assertEqual(marked, [w.dir])
        m = read_manifest(w.manifest_path)
        self.assertEqual(m["status"], STATUS_INTERRUPTED)
        self.assertEqual(m["eventCount"], 2)
        self.assertEqual(m["durationSeconds"], 0.75)
        self.assertTrue(m["recovery"]["truncatedTail"])
        self.assertTrue(w.events_path.exists())
        self.assertEqual(len(list(iter_records(w.events_path))), 2)
        # Second launch: nothing more to mark.
        self.assertEqual(mark_interrupted_sessions(self.root), [])

    def test_inspect_events_missing(self):
        info = inspect_events(self.root / "nope.jsonl")
        self.assertEqual(info["validRecords"], 0)


if __name__ == "__main__":
    unittest.main()
