"""Visual synchronisation markers (slate / beacon payloads and QR images).

Payload format (QR alphanumeric-safe, colon separated):

    KS1:<kind>:<sessionId>:<tMillis>:<seq>

    kind   S = session start, Y = periodic sync, B = scene break, E = session end
    tMillis  Sidecar monotonic session time in whole milliseconds at which
             the marker was requested
    seq    marker sequence number (0 = start slate, then incrementing)

The authoritative display time is the matching `sync.visual` record in
events.jsonl (same `seq`), whose `t` is measured after the marker window was
actually mapped. The time inside the QR is the requested time and may lag the
displayed time by a few milliseconds; it makes the marker self-describing when
the events file is not at hand.
"""

from __future__ import annotations

from . import MARKER_PROTOCOL

KIND_START = "S"
KIND_SYNC = "Y"
KIND_BREAK = "B"
KIND_END = "E"

KIND_NAMES = {
    KIND_START: "start",
    KIND_SYNC: "sync",
    KIND_BREAK: "break",
    KIND_END: "stop",
}

# Characters permitted by QR alphanumeric mode; everything we emit stays
# inside this set so the smallest, most robust encoding is used.
QR_ALNUM = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:")


def encode_marker(kind: str, session_id: str, t: float, seq: int) -> str:
    if kind not in KIND_NAMES:
        raise ValueError(f"unknown marker kind {kind!r}")
    millis = max(0, int(round(t * 1000)))
    payload = f"{MARKER_PROTOCOL}:{kind}:{session_id.upper()}:{millis}:{int(seq)}"
    bad = set(payload) - QR_ALNUM
    if bad:
        raise ValueError(f"payload contains non-alphanumeric characters: {bad}")
    return payload


def decode_marker(payload: str) -> dict:
    parts = payload.strip().split(":")
    if len(parts) != 5 or parts[0] != MARKER_PROTOCOL:
        raise ValueError(f"not a {MARKER_PROTOCOL} marker: {payload!r}")
    _, kind, session_id, millis, seq = parts
    if kind not in KIND_NAMES:
        raise ValueError(f"unknown marker kind {kind!r}")
    return {
        "protocol": MARKER_PROTOCOL,
        "kind": kind,
        "kindName": KIND_NAMES[kind],
        "session": session_id,
        "t": int(millis) / 1000.0,
        "seq": int(seq),
    }


def format_session_time(t: float) -> str:
    """00:00:00.000 style, used on the human-readable slate."""
    if t < 0:
        t = 0.0
    total_ms = int(round(t * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"


def make_qr_image(payload: str, module_px: int = 10, border_modules: int = 2):
    """Render the payload as a high-error-correction QR (PIL image, mode '1')."""
    import qrcode
    from qrcode.constants import ERROR_CORRECT_H

    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_H,
        box_size=module_px,
        border=border_modules,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    return img.get_image() if hasattr(img, "get_image") else img
