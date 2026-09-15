"""Session directory, manifest and incremental JSON Lines event writer.

A session produces:

    <outputDir>/<YYYY-MM-DD_HHMM_SESSIONID>/
        session.json    manifest (rewritten at start and at stop)
        events.jsonl    one JSON record per line, appended incrementally

The writer flushes after every record so an unexpected termination loses at
most the record being written, and fsyncs on a short interval. A session is
usable without STOP; sessions left in "recording" state are marked
"interrupted" by `mark_interrupted_sessions()` on the next launch.
"""

import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from . import APP_NAME, APP_VERSION, MARKER_PROTOCOL, SCHEMA_VERSION
from .clock import SessionClock, utc_iso

# Unambiguous upper-case alphabet (no 0/O, 1/I) so IDs survive OCR and
# read cleanly on the visual slate.
_ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
SESSION_ID_LENGTH = 7

EVENTS_FILENAME = "events.jsonl"
MANIFEST_FILENAME = "session.json"

STATUS_RECORDING = "recording"
STATUS_COMPLETE = "complete"
STATUS_INTERRUPTED = "interrupted"


def generate_session_id(length: int = SESSION_ID_LENGTH) -> str:
    return "".join(secrets.choice(_ID_ALPHABET) for _ in range(length))


def session_dir_name(session_id: str, when: datetime | None = None) -> str:
    when = when or datetime.now()
    return f"{when.strftime('%Y-%m-%d_%H%M')}_{session_id}"


class SessionWriter:
    """Thread-safe incremental writer for one telemetry session."""

    def __init__(
        self,
        root: Path,
        session_id: str,
        clock: SessionClock,
        manifest: dict | None = None,
        fsync_interval: float = 2.0,
    ) -> None:
        self.root = Path(root)
        self.session_id = session_id
        self.clock = clock
        self.fsync_interval = fsync_interval
        self.dir = self.root / session_dir_name(session_id)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / EVENTS_FILENAME
        self.manifest_path = self.dir / MANIFEST_FILENAME
        self._lock = threading.Lock()
        self._seq = 0
        self._last_fsync = time.monotonic()
        self._closed = False

        self.manifest = {
            "schemaVersion": SCHEMA_VERSION,
            "markerProtocol": MARKER_PROTOCOL,
            "app": {"name": APP_NAME, "version": APP_VERSION},
            "sessionId": session_id,
            "status": STATUS_RECORDING,
            "startUtc": utc_iso(clock.wall0),
            "endUtc": None,
            "durationSeconds": None,
            "eventCount": 0,
            "files": {"events": EVENTS_FILENAME, "manifest": MANIFEST_FILENAME},
        }
        if manifest:
            self.manifest.update(manifest)
        self._write_manifest()
        self._fh = open(self.events_path, "a", encoding="utf-8", newline="\n")

    # ------------------------------------------------------------------ io
    def _write_manifest(self) -> None:
        tmp = self.manifest_path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.manifest, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.manifest_path)

    def emit(
        self,
        type_: str,
        data: dict | None = None,
        source: str = "windows",
        t: float | None = None,
    ) -> dict | None:
        """Append one record. Returns the record, or None if already closed."""
        if t is None:
            t = self.clock.now()
        record = {
            "v": SCHEMA_VERSION,
            "session": self.session_id,
            "seq": 0,
            "t": round(t, 6),
            "utc": self.clock.utc(t),
            "source": source,
            "type": type_,
            "data": data if data is not None else {},
        }
        with self._lock:
            if self._closed:
                return None
            self._seq += 1
            record["seq"] = self._seq
            self._fh.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False))
            self._fh.write("\n")
            self._fh.flush()
            now = time.monotonic()
            if now - self._last_fsync >= self.fsync_interval:
                try:
                    os.fsync(self._fh.fileno())
                except OSError:
                    pass
                self._last_fsync = now
        return record

    @property
    def seq(self) -> int:
        return self._seq

    def close(self, status: str = STATUS_COMPLETE, extra: dict | None = None) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._fh.flush()
                os.fsync(self._fh.fileno())
            except OSError:
                pass
            self._fh.close()
            t = self.clock.now()
            self.manifest["status"] = status
            self.manifest["endUtc"] = self.clock.utc(t)
            self.manifest["durationSeconds"] = round(t, 3)
            self.manifest["eventCount"] = self._seq
            if extra:
                self.manifest.update(extra)
            self._write_manifest()


# ---------------------------------------------------------------- recovery
def read_manifest(path: Path) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def inspect_events(path: Path) -> dict:
    """Count valid records and detect a truncated last line without repairing."""
    count = 0
    last_t = None
    last_seq = None
    truncated = False
    try:
        with open(path, "rb") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line.decode("utf-8"))
                except ValueError:
                    truncated = True
                    continue
                truncated = False
                count += 1
                last_t = rec.get("t", last_t)
                last_seq = rec.get("seq", last_seq)
    except OSError:
        pass
    return {"validRecords": count, "lastT": last_t, "lastSeq": last_seq, "truncatedTail": truncated}


def mark_interrupted_sessions(root: Path, active_dir: Path | None = None) -> list[Path]:
    """Mark sessions still in 'recording' state as interrupted. Never deletes."""
    marked: list[Path] = []
    root = Path(root)
    if not root.is_dir():
        return marked
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or (active_dir and entry.resolve() == Path(active_dir).resolve()):
            continue
        manifest_path = entry / MANIFEST_FILENAME
        manifest = read_manifest(manifest_path)
        if not manifest or manifest.get("status") != STATUS_RECORDING:
            continue
        info = inspect_events(entry / EVENTS_FILENAME)
        manifest["status"] = STATUS_INTERRUPTED
        manifest["interruptedDetectedUtc"] = utc_iso()
        manifest["eventCount"] = info["validRecords"]
        manifest["durationSeconds"] = info["lastT"]
        manifest["recovery"] = info
        try:
            tmp = manifest_path.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh, indent=2)
                fh.write("\n")
            os.replace(tmp, manifest_path)
            marked.append(entry)
        except OSError:
            pass
    return marked


def iter_records(path: Path):
    """Yield parsed records from an events.jsonl, skipping a truncated tail."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue
