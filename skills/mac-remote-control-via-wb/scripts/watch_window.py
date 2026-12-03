#!/usr/bin/env python3
"""Capture a single macOS window, or poll until its picture stabilizes.

Usage:
    python3 watch_window.py <window_id> --once [--out /path/to/capture.png] [--ocr]
    python3 watch_window.py <window_id> [--interval 5] [--stable 2] [--max 12]
                            [--threshold 2.0] [--prefix /tmp/wb_remote] [--ocr]

Prints one JSON line:
    {"status": "captured|stable|timeout|screen_locked|error", "path": "...",
     "rounds": N, "elapsed_sec": X, "last_diff": Y, "window_id": "...",
     "sampled_at": "YYYY-MM-DD HH:MM:SS", ...}

The window id is windows[].window_id from computer-use list_apps / get_app_state
(CGWindowNumber). Uses Pillow if installed and falls back to macOS Quartz for
zero-dependency grayscale diffing; optional --ocr uses Apple Vision.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import List, Optional, Tuple


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def is_screen_locked() -> bool:
    try:
        import Quartz

        sess = Quartz.CGSessionCopyCurrentDictionary() or {}
        return bool(sess.get("CGSSessionScreenIsLocked", False))
    except Exception:
        return False


def png_dimensions(path: Path) -> Optional[Tuple[int, int]]:
    """Read (width, height) from a PNG IHDR chunk without external dependencies."""
    try:
        with path.open("rb") as f:
            header = f.read(24)
        if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            return None
        w, h = struct.unpack(">II", header[16:24])
        return int(w), int(h)
    except OSError:
        return None


def capture(window_id: str, dest: Path) -> Tuple[int, int]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["screencapture", "-x", "-o", "-l", str(window_id), str(dest)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size < 1024:
        raise RuntimeError(
            "screencapture failed: rc=%s stderr=%s" % (proc.returncode, proc.stderr.strip())
        )
    dims = png_dimensions(dest)
    if dims is None or dims[0] < 50 or dims[1] < 50:
        raise RuntimeError(
            "screencapture returned invalid/tiny image: dims=%s size=%s" % (dims, dest.stat().st_size)
        )
    return dims


def _diff_pillow(a: Path, b: Path) -> float:
    from PIL import Image, ImageChops, ImageStat

    def normalized(path: Path):
        with Image.open(path) as image:
            return image.convert("L").resize((320, 200))

    delta = ImageChops.difference(normalized(a), normalized(b))
    return round(float(ImageStat.Stat(delta).mean[0]), 3)


def _gray_bytes_quartz(path: Path, width: int = 320, height: int = 200) -> bytes:
    import Quartz
    from Foundation import NSURL

    url = NSURL.fileURLWithPath_(str(path.resolve()))
    src = Quartz.CGImageSourceCreateWithURL(url, None)
    if src is None:
        raise RuntimeError(f"Quartz failed to open image: {path}")
    cg_img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    if cg_img is None:
        raise RuntimeError(f"Quartz failed to decode image: {path}")

    cs = Quartz.CGColorSpaceCreateDeviceGray()
    buf = bytearray(width * height)
    ctx = Quartz.CGBitmapContextCreate(buf, width, height, 8, width, cs, 0)
    if ctx is None:
        raise RuntimeError("Quartz failed to create grayscale bitmap context")
    Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationLow)
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, width, height), cg_img)
    return bytes(buf)


def _diff_quartz(a: Path, b: Path) -> float:
    ba = _gray_bytes_quartz(a)
    bb = _gray_bytes_quartz(b)
    if len(ba) != len(bb) or not ba:
        raise RuntimeError("Image buffer length mismatch in Quartz diff")
    total = sum(abs(x - y) for x, y in zip(ba, bb))
    return round(total / float(len(ba)), 3)


def diff_score(a: Path, b: Path) -> Tuple[float, str]:
    try:
        return _diff_pillow(a, b), "pillow"
    except ImportError:
        return _diff_quartz(a, b), "quartz"


def run_vision_ocr(image_path: Path) -> List[str]:
    import Vision
    from Foundation import NSURL

    url = NSURL.fileURLWithPath_(str(image_path.resolve()))
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLanguages_(["zh-Hans", "en-US"])
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"Vision OCR failed: {err}")

    items = []
    for obs in (req.results() or []):
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        bb = obs.boundingBox()
        # Sort top-to-bottom (higher origin.y first in Vision bottom-left coords), then left-to-right
        top_y = 1.0 - (bb.origin.y + bb.size.height / 2.0)
        items.append((round(top_y * 60), bb.origin.x, str(cand[0].string())))
    items.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in items]


def cleanup_old_captures(directory: Path, stem_prefix: str, max_age_sec: float, keep: Optional[Path] = None) -> None:
    if max_age_sec <= 0 or not directory.is_dir():
        return
    cutoff = time.time() - max_age_sec
    keep_resolved = keep.resolve() if keep else None
    try:
        for child in directory.iterdir():
            if not child.is_file() or not child.name.startswith(stem_prefix) or child.suffix != ".png":
                continue
            if keep_resolved is not None and child.resolve() == keep_resolved:
                continue
            try:
                if child.stat().st_mtime < cutoff:
                    child.unlink()
            except OSError:
                pass
    except OSError:
        pass


def emit(**fields) -> None:
    print(json.dumps(fields, ensure_ascii=False))
    sys.stdout.flush()


def main() -> int:
    tmp_dir = Path(tempfile.gettempdir())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("window_id", help="CGWindowNumber from list_apps windows[].window_id")
    parser.add_argument("--once", action="store_true", help="capture a single frame")
    parser.add_argument("--out", default=None, help="output PNG path for --once (defaults to unique temp file)")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between frames")
    parser.add_argument("--stable", type=int, default=2, help="consecutive quiet frames required")
    parser.add_argument("--max", type=int, default=12, help="maximum polling rounds")
    parser.add_argument("--threshold", type=float, default=2.0, help="mean grey diff tolerance (0-255)")
    parser.add_argument("--prefix", default=None, help="temp/final file prefix (defaults to unique temp prefix)")
    parser.add_argument("--ocr", action="store_true", help="run Apple Vision OCR on final frame and include ocr_text")
    parser.add_argument("--cleanup-age", type=float, default=3600.0, help="auto-delete old wb_remote_*.png older than N seconds (0=disable)")
    args = parser.parse_args()

    started = time.time()
    wid_safe = "".join(ch for ch in str(args.window_id) if ch.isalnum() or ch in ("-", "_")) or "win"

    try:
        if is_screen_locked():
            emit(
                status="screen_locked",
                path=None,
                rounds=0,
                elapsed_sec=round(time.time() - started, 1),
                last_diff=None,
                window_id=str(args.window_id),
                sampled_at=now_str(),
                error="macOS screen is locked; unlock the Mac before capturing or operating apps.",
            )
            return 1

        if args.once:
            out = Path(args.out) if args.out else (tmp_dir / f"wb_remote_{wid_safe}_{os.getpid()}.png")
            dims = capture(args.window_id, out)
            cleanup_old_captures(out.parent, "wb_remote_", args.cleanup_age, keep=out)
            payload = {
                "status": "captured",
                "path": str(out),
                "size_px": [dims[0], dims[1]],
                "rounds": 1,
                "elapsed_sec": round(time.time() - started, 1),
                "last_diff": None,
                "window_id": str(args.window_id),
                "sampled_at": now_str(),
            }
            if args.ocr:
                payload["ocr_text"] = "\n".join(run_vision_ocr(out))
            emit(**payload)
            return 0

        prefix_str = args.prefix or str(tmp_dir / f"wb_remote_{wid_safe}_{os.getpid()}")
        prev = Path(prefix_str + "_prev.png")
        cur = Path(prefix_str + "_cur.png")
        final = Path(prefix_str + "_final.png")

        dims = capture(args.window_id, prev)
        quiet = 0
        last_diff: Optional[float] = None
        diff_backend: Optional[str] = None
        rounds = 0
        status = "timeout"

        for round_no in range(1, max(1, args.max) + 1):
            time.sleep(max(args.interval, 0.0))
            if is_screen_locked():
                for temp in (prev, cur):
                    try:
                        temp.unlink()
                    except OSError:
                        pass
                emit(
                    status="screen_locked",
                    path=None,
                    rounds=rounds,
                    elapsed_sec=round(time.time() - started, 1),
                    last_diff=last_diff,
                    window_id=str(args.window_id),
                    sampled_at=now_str(),
                    error="macOS screen became locked during polling.",
                )
                return 1
            dims = capture(args.window_id, cur)
            rounds = round_no
            last_diff, diff_backend = diff_score(prev, cur)
            quiet = quiet + 1 if last_diff < args.threshold else 0
            shutil.copyfile(cur, prev)
            if quiet >= args.stable:
                status = "stable"
                break

        shutil.copyfile(cur if cur.exists() else prev, final)
        for temp in (prev, cur):
            try:
                temp.unlink()
            except OSError:
                pass
        cleanup_old_captures(final.parent, "wb_remote_", args.cleanup_age, keep=final)

        payload = {
            "status": status,
            "path": str(final),
            "size_px": [dims[0], dims[1]],
            "rounds": rounds,
            "elapsed_sec": round(time.time() - started, 1),
            "last_diff": last_diff,
            "diff_backend": diff_backend,
            "window_id": str(args.window_id),
            "sampled_at": now_str(),
        }
        if args.ocr:
            payload["ocr_text"] = "\n".join(run_vision_ocr(final))
        emit(**payload)
        return 0
    except Exception as exc:  # noqa: BLE001 - report any failure as JSON
        emit(
            status="error",
            path=None,
            rounds=0,
            elapsed_sec=round(time.time() - started, 1),
            last_diff=None,
            window_id=str(args.window_id),
            sampled_at=now_str(),
            error="%s: %s" % (type(exc).__name__, exc),
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
