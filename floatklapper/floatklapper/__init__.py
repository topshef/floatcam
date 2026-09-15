"""FloatKlapper - Klippa Sidecar recording-context telemetry companion for Windows.

FloatKlapper is the small floating control; the files it writes are the
"Klippa Sidecar" telemetry that a later video-processing tool (Klippa) pairs
with an ordinary screen recording.

Renaming the app only requires changing APP_NAME below plus the file names
in FloatKlapper.spec / build.ps1.
"""

APP_NAME = "FloatKlapper"
APP_VERSION = "0.1.0"

# Version of the JSONL record / manifest schema ("v" field on every record).
SCHEMA_VERSION = 1

# Visual marker protocol identifier encoded in every QR marker.
MARKER_PROTOCOL = "KS1"
