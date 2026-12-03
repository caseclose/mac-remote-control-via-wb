#!/usr/bin/env python3
"""Capture a single macOS window, or poll until its picture stabilizes.

Usage:
    python3 watch_window.py <window_id> --once [--out /tmp/capture.png]
    python3 watch_window.py <window_id> [--interval 5] [--stable 2] [--max 12]
                            [--threshold 2.0] [--prefix /tmp/wb_remote]

Prints one JSON line:
    {"status": "captured|stable|timeout|error", "path": "...",
     "rounds": N, "elapsed_sec": X, "last_diff": Y, "window_id": "..."}

The window id is windows[].window_id from computer-use list_apps / get_app_state
(CGWindowNumber). Requires macOS screencapture and Pillow for diff mode.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path


def capture(window_id: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["screencapture", "-x", "-l", str(window_id), str(dest)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size < 10240:
        raise RuntimeError(
            "screencapture failed: rc=%s stderr=%s" % (proc.returncode, proc.stderr.strip())
        )


def diff_score(a: Path, b: Path) -> float:
    from PIL import Image, ImageChops, ImageStat

    def normalized(path: Path):
        with Image.open(path) as image:
            return image.convert("L").resize((320, 200))

    delta = ImageChops.difference(normalized(a), normalized(b))
    return round(ImageStat.Stat(delta).mean[0], 3)


def emit(**fields) -> None:
    print(json.dumps(fields, ensure_ascii=False))
    sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("window_id", help="CGWindowNumber from list_apps windows[].window_id")
    parser.add_argument("--once", action="store_true", help="capture a single frame")
    parser.add_argument("--out", default="/tmp/wb_remote_capture.png", help="path used by --once")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between frames")
    parser.add_argument("--stable", type=int, default=2, help="consecutive quiet frames required")
    parser.add_argument("--max", type=int, default=12, help="maximum polling rounds")
    parser.add_argument("--threshold", type=float, default=2.0, help="mean grey diff tolerance (0-255)")
    parser.add_argument("--prefix", default="/tmp/wb_remote", help="temp/final file prefix")
    args = parser.parse_args()

    started = time.time()
    try:
        if args.once:
            out = Path(args.out)
            capture(args.window_id, out)
            emit(status="captured", path=str(out), rounds=1,
                 elapsed_sec=round(time.time() - started, 1),
                 last_diff=None, window_id=args.window_id)
            return 0

        prefix = Path(args.prefix)
        prev = Path(str(prefix) + "_prev.png")
        cur = Path(str(prefix) + "_cur.png")
        final = Path(str(prefix) + "_final.png")
        capture(args.window_id, prev)

        quiet = 0
        last_diff = None
        rounds = 0
        status = "timeout"
        for round_no in range(1, args.max + 1):
            time.sleep(max(args.interval, 0))
            capture(args.window_id, cur)
            rounds = round_no
            last_diff = diff_score(prev, cur)
            quiet = quiet + 1 if last_diff < args.threshold else 0
            shutil.copyfile(cur, prev)
            if quiet >= args.stable:
                status = "stable"
                break

        shutil.copyfile(cur, final)
        for temp in (prev, cur):
            try:
                temp.unlink()
            except OSError:
                pass
        emit(status=status, path=str(final), rounds=rounds,
             elapsed_sec=round(time.time() - started, 1),
             last_diff=last_diff, window_id=args.window_id)
        return 0
    except Exception as exc:  # noqa: BLE001 - report any failure as JSON
        emit(status="error", path=None, rounds=0,
             elapsed_sec=round(time.time() - started, 1),
             last_diff=None, window_id=args.window_id,
             error="%s: %s" % (type(exc).__name__, exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
