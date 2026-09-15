"""Small JSON configuration with sensible defaults.

The config lives in %APPDATA%\\FloatKlapper\\config.json on Windows
(~/.config/FloatKlapper/config.json elsewhere). It is created with defaults on
first run so no configuration is required before use.
"""

import copy
import json
import os
import sys
from pathlib import Path

from . import APP_NAME

DEFAULTS: dict = {
    # Sidecar control placement: "left", "right" or "bottom".
    "edge": "right",
    # Monitor to dock the control on: "primary" or a 0-based monitor index.
    "monitor": "primary",
    # Milliseconds after the pointer leaves / after a click before collapsing.
    "autoCollapseDelayMs": 1500,
    # Periodic visual sync beacon interval in seconds.
    "syncIntervalSeconds": 60,
    # How long the large START/STOP/BREAK slate stays visible.
    "slateDurationMs": 800,
    # How long the small periodic beacon stays visible.
    "beaconDurationMs": 300,
    # Where the slate is shown: "cursor" (monitor under the pointer),
    # "primary" or a 0-based monitor index.
    "slateMonitor": "cursor",
    # Session output directory. ~ and environment variables are expanded.
    "outputDir": "~/Documents/FloatKlapper/sessions",
    # Global shortcuts (RegisterHotKey). Empty string disables a shortcut.
    "shortcuts": {
        "start": "ctrl+alt+F9",
        "stop": "ctrl+alt+F10",
        "break": "ctrl+alt+F11",
    },
    "browser": {
        # Selected-tab detection through UI Automation.
        "uiaEnabled": True,
        # Also read the address bar value (URL) when a tab is detected.
        "captureUrl": True,
        # Periodic sanity check while a browser is foreground (seconds).
        "checkIntervalSeconds": 5,
    },
    "mouse": {
        # Trajectory sampling density: "low", "medium" or "high".
        "sampling": "medium",
    },
    "keyboard": {
        # Record structural/navigation keys (Enter, Esc, Tab, arrows, F-keys,
        # Ctrl+Tab...). Never records character keys.
        "structuralKeys": True,
        # Keyboard activity is considered stopped after this idle period.
        "idleStopMs": 1500,
    },
    "windows": {
        # Minimum interval between window.moved/resized records per window.
        "locationIntervalMs": 50,
    },
    "session": {
        # Include the machine's hostname in session.json.
        "includeHostname": False,
        # Force data to disk at least this often (seconds).
        "fsyncIntervalSeconds": 2.0,
    },
}


def config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    return Path.home() / ".config" / APP_NAME


def config_path() -> Path:
    return config_dir() / "config.json"


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path | None = None, create: bool = True) -> dict:
    """Load config merged over DEFAULTS. Writes the defaults file if missing."""
    path = path or config_path()
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                user = json.load(fh)
            if not isinstance(user, dict):
                user = {}
        except (OSError, ValueError):
            user = {}
        return _merge(DEFAULTS, user)
    if create:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(DEFAULTS, fh, indent=2)
                fh.write("\n")
        except OSError:
            pass
    return copy.deepcopy(DEFAULTS)


def output_dir(cfg: dict) -> Path:
    raw = cfg.get("outputDir") or DEFAULTS["outputDir"]
    return Path(os.path.expandvars(os.path.expanduser(raw)))
