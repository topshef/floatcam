"""Application entry point: wires config, hooks, recorder and UI together."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import APP_NAME, APP_VERSION, win32
from .config import config_path, load_config, output_dir
from .session import mark_interrupted_sessions
from .viewer import format_record


def _make_logger(debug: bool):
    if not debug:
        return lambda *a: None

    def log(rec):
        try:
            if isinstance(rec, dict) and "type" in rec and "t" in rec:
                print(format_record(rec), flush=True)
            else:
                print(json.dumps(rec, default=str), flush=True)
        except (OSError, ValueError):
            pass

    return log


def run_app(args: argparse.Namespace) -> int:
    if not win32.IS_WINDOWS:
        print(f"{APP_NAME} records Windows telemetry and only runs on Windows. "
              "The viewer commands work anywhere: py -m floatklapper view <session>", file=sys.stderr)
        return 2

    # Must happen before any window (tkinter) is created.
    dpi_awareness = win32.set_dpi_awareness()

    cfg = load_config(Path(args.config) if args.config else None)
    log = _make_logger(args.debug)
    sessions = output_dir(cfg)
    sessions.mkdir(parents=True, exist_ok=True)
    for entry in mark_interrupted_sessions(sessions):
        log({"type": "session.interrupted", "dir": str(entry)})

    from .hooks import HookThread
    from .recorder import Recorder
    from .ui import SidecarUI

    hooks = HookThread(shortcuts=cfg.get("shortcuts") or {})
    hooks.start()
    for name, reason in hooks.failed_shortcuts.items():
        log({"type": "shortcut.failed", "shortcut": name, "reason": reason})

    recorder = Recorder(cfg, hooks, ui_request=lambda fn: None, dpi_awareness=dpi_awareness, log=log)
    ui = SidecarUI(cfg, recorder, hooks, recorder.query.monitors, log=log)
    recorder.ui_request = ui.request
    recorder._ui_show_marker = ui.show_marker
    log({"type": "app.ready", "app": APP_NAME, "version": APP_VERSION, "config": str(config_path()),
         "sessions": str(sessions), "dpiAwareness": dpi_awareness, "monitors": recorder.query.monitors,
         "shortcuts": hooks.registered_shortcuts})
    try:
        ui.run()
    finally:
        recorder.shutdown()
        hooks.stop()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="floatklapper", description=f"{APP_NAME} - Klippa Sidecar telemetry companion")
    parser.add_argument("--debug", action="store_true", help="print every record to the console while recording")
    parser.add_argument("--config", help="alternative config.json path")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    sub = parser.add_subparsers(dest="command")

    p_view = sub.add_parser("view", help="print a session's events in a readable form")
    p_view.add_argument("target", help="session directory or events.jsonl")
    p_view.add_argument("--all", action="store_true", help="include mouse.move / drag.move / down / up records")
    p_view.add_argument("--follow", "-f", action="store_true", help="keep printing as records are appended")
    p_view.add_argument("--type", action="append", help="only show records whose type starts with this (repeatable)")

    p_tl = sub.add_parser("timeline", help="reconstruct foreground app/window/tab intervals from a session")
    p_tl.add_argument("target", help="session directory or events.jsonl")

    p_list = sub.add_parser("list", help="list recorded sessions")
    p_list.add_argument("root", nargs="?", help="sessions directory (default: configured outputDir)")

    sub.add_parser("config", help="print the config file path and effective settings")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "view":
        from .viewer import view

        return view(args.target, show_all=args.all, follow=args.follow, types=set(args.type or []))
    if args.command == "timeline":
        from .viewer import timeline

        return timeline(args.target)
    if args.command == "list":
        from .viewer import list_sessions

        return list_sessions(args.root)
    if args.command == "config":
        cfg = load_config(Path(args.config) if args.config else None, create=False)
        print(f"config file: {args.config or config_path()}")
        print(f"sessions:    {output_dir(cfg)}")
        print(json.dumps(cfg, indent=2))
        return 0
    return run_app(args)
