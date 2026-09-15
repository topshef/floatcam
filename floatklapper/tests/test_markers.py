import unittest

from floatklapper import MARKER_PROTOCOL
from floatklapper.markers import (
    KIND_BREAK, KIND_END, KIND_START, KIND_SYNC, QR_ALNUM, decode_marker, encode_marker, format_session_time, make_qr_image,
)


class MarkerTests(unittest.TestCase):
    def test_roundtrip(self):
        for kind in (KIND_START, KIND_SYNC, KIND_BREAK, KIND_END):
            payload = encode_marker(kind, "K7F429A", 42.5182749, 17)
            self.assertTrue(payload.startswith(MARKER_PROTOCOL + ":"))
            decoded = decode_marker(payload)
            self.assertEqual(decoded["kind"], kind)
            self.assertEqual(decoded["session"], "K7F429A")
            self.assertAlmostEqual(decoded["t"], 42.518, places=3)
            self.assertEqual(decoded["seq"], 17)

    def test_payload_is_qr_alphanumeric(self):
        payload = encode_marker(KIND_SYNC, "abc2345", 3600.0, 60)
        self.assertTrue(set(payload) <= QR_ALNUM)
        self.assertEqual(payload, "KS1:Y:ABC2345:3600000:60")

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            encode_marker("X", "K7F429A", 0, 0)
        with self.assertRaises(ValueError):
            decode_marker("KS9:S:K7F429A:0:0")
        with self.assertRaises(ValueError):
            encode_marker(KIND_START, "bad_id", 0, 0)

    def test_format_session_time(self):
        self.assertEqual(format_session_time(0), "00:00:00.000")
        self.assertEqual(format_session_time(3661.2345), "01:01:01.234")

    def test_qr_image(self):
        img = make_qr_image(encode_marker(KIND_START, "K7F429A", 0.0, 0), module_px=4, border_modules=2)
        w, h = img.size
        self.assertEqual(w, h)
        self.assertGreater(w, 100)


if __name__ == "__main__":
    unittest.main()
