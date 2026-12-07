#!/usr/bin/env python3
"""Active window detector for Linux X11 (using xprop).

Monitors the currently focused window title and flags distracting sites
(YouTube, Instagram, TikTok). Can be run standalone as a test script or
imported by the Pomodoro Study Buddy app.
"""

import argparse
import re
import subprocess
import sys
import time
from datetime import datetime
from typing import Optional, Tuple

DISTRACTION_KEYWORDS = ("youtube", "instagram", "tiktok", "facebook", "chess.com")

_WIN_ID_RE = re.compile(r"0x[0-9a-fA-F]+")
_PROP_VALUE_RE = re.compile(r'=\s*"(.*)"\s*$')


def _run_cmd(cmd: list[str], timeout: float = 1.5) -> str:
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return ""


def _unescape_xprop_string(raw: str) -> str:
    """Decode xprop's C-escaped quoted string cleanly."""
    # xprop escapes quotes and backslashes like \" and \\
    return raw.replace('\\"', '"').replace("\\\\", "\\")


def get_active_window_id() -> Optional[str]:
    """Return the X11 window ID (hex string) of the currently focused window."""
    out = _run_cmd(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
    if not out:
        return None
    matches = _WIN_ID_RE.findall(out)
    if not matches:
        return None
    wid = matches[-1]
    if int(wid, 16) == 0:
        return None
    return wid


def get_active_window_title() -> str:
    """Return the title of the currently focused X11 window, or '' if unavailable."""
    wid = get_active_window_id()
    if not wid:
        return ""

    out = _run_cmd(["xprop", "-id", wid, "_NET_WM_NAME", "WM_NAME"])
    if not out:
        return ""

    # Prefer _NET_WM_NAME (UTF-8), fall back to WM_NAME
    fallback_title = ""
    for line in out.splitlines():
        m = _PROP_VALUE_RE.search(line)
        if not m:
            continue
        title = _unescape_xprop_string(m.group(1))
        if line.startswith("_NET_WM_NAME"):
            return title
        if line.startswith("WM_NAME") and not fallback_title:
            fallback_title = title
    return fallback_title


def detect_distraction(
    title: str, keywords: Tuple[str, ...] = DISTRACTION_KEYWORDS
) -> Optional[str]:
    """Return the matched distraction keyword (lowercase) or None."""
    if not title:
        return None
    lowered = title.lower()
    for kw in keywords:
        if kw in lowered:
            return kw
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Test active window title detection for YouTube, Instagram, and TikTok."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Read the active window title once and exit.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Polling interval in seconds (default: 1.0).",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Stop automatically after N seconds (0 = run until Ctrl+C).",
    )
    args = parser.parse_args()

    if args.once:
        wid = get_active_window_id()
        title = get_active_window_title()
        match = detect_distraction(title)
        print(f"Window ID : {wid or 'None'}")
        print(f"Title     : {title or '(empty)'}")
        if match:
            print(f"Status    : [DISTRACTION DETECTED: {match.upper()}]")
        else:
            print("Status    : OK (Focused)")
        return 0

    print("Watching active window title via xprop (X11)...")
    print(f"Distraction keywords: {', '.join(DISTRACTION_KEYWORDS)}")
    print("Switch to a YouTube, TikTok, or Instagram tab to test. Press Ctrl+C to stop.\n")

    start_ts = time.monotonic()
    last_title: Optional[str] = None
    try:
        while True:
            title = get_active_window_title()
            match = detect_distraction(title)
            now = datetime.now().strftime("%H:%M:%S")
            if title != last_title:
                tag = f"  <-- [DISTRACTION: {match.upper()}!]" if match else "  [OK]"
                print(f"[{now}] {title or '(no active window)'}{tag}", flush=True)
                last_title = title
            if args.duration > 0 and (time.monotonic() - start_ts) >= args.duration:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
