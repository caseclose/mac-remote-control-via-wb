#!/usr/bin/env python3
"""Capture a macOS window, or poll until its picture stabilizes.

Three ways to name the target:
    watch_window.py --list                      # JSON list of windows (local, ~0.2s)
    watch_window.py --app "Grok Build"          # resolve app name / bundle id locally
    watch_window.py <window_id>                 # CGWindowNumber from list_apps

Modes:
    --once            single frame
    (default)         poll until stable

Presets (one flag sets interval / stable / max / threshold / budget):
    --preset fast     send-confirm and quick status
    --preset normal   waiting for a reply to settle (default)
    --preset long     builds, test runs, long jobs
    --preset monitor  one long observation within --budget

Output: one JSON line with status captured|stable|timeout|screen_locked|error,
path, rounds, elapsed_sec, sampled_at, timings_ms and (optional) ocr_text.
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

PRESETS = {
    # interval, stable, max, threshold, backoff, budget_sec
    "fast": (2.0, 1, 4, 2.0, 1.0, 20.0),
    "normal": (3.0, 2, 14, 2.0, 1.45, 75.0),
    "long": (8.0, 3, 18, 2.5, 1.2, 420.0),
    "monitor": (20.0, 3, 6, 2.5, 1.0, 180.0),
}

_ARGV: List[str] = []


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def is_screen_locked() -> bool:
    try:
        import Quartz

        sess = Quartz.CGSessionCopyCurrentDictionary() or {}
        return bool(sess.get("CGSSessionScreenIsLocked", False))
    except Exception:
        return False


def _needs_quartz(argv: List[str]) -> bool:
    return any(a in ("--list", "--app") for a in argv)


def _reexec_with(candidate: str, probe: str) -> bool:
    """Replace the process with a PyObjC-capable interpreter; False when impossible."""
    if os.environ.get("WB_WATCH_REEXEC") == "1":
        return False
    if not os.path.exists(candidate):
        return False
    if os.path.realpath(candidate) == os.path.realpath(sys.executable):
        return False
    if subprocess.run([candidate, "-c", "import %s" % probe], capture_output=True).returncode != 0:
        return False
    env = dict(os.environ, WB_WATCH_REEXEC="1")
    os.execve(candidate, [candidate, os.path.abspath(__file__), *_ARGV], env)
    return True


def ensure_quartz() -> None:
    try:
        import Quartz  # noqa: F401
        return
    except ImportError:
        pass
    _reexec_with("/usr/bin/python3", "Quartz")


def ensure_vision() -> None:
    try:
        import Vision  # noqa: F401
        return
    except ImportError:
        pass
    _reexec_with("/usr/bin/python3", "Vision")


def list_windows() -> List[dict]:
    """Enumerate on-screen, layer-0 windows front-to-back via Quartz."""
    import Quartz

    info = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID,
    )
    rows = []
    for item in info or []:
        if int(item.get(Quartz.kCGWindowLayer, 1)) != 0:
            continue
        bounds = item.get(Quartz.kCGWindowBounds) or {}
        width = int(bounds.get("Width", 0))
        height = int(bounds.get("Height", 0))
        if width < 120 or height < 80:
            continue
        rows.append(
            {
                "window_id": int(item.get(Quartz.kCGWindowNumber, 0)),
                "app_name": str(item.get(Quartz.kCGWindowOwnerName, "") or ""),
                "pid": int(item.get(Quartz.kCGWindowOwnerPID, 0)),
                "title": str(item.get(Quartz.kCGWindowName, "") or ""),
                "size_px": [width, height],
            }
        )
    return rows


CACHE_PATH = Path(tempfile.gettempdir()) / "wb_remote_windows.json"


def load_cache() -> List[dict]:
    try:
        rows = json.loads(CACHE_PATH.read_text())
        return [r for r in rows if isinstance(r, dict) and r.get("window_id")]
    except Exception:  # noqa: BLE001 - a stale or corrupt cache is simply ignored
        return []


def save_cache(rows: List[dict]) -> None:
    try:
        CACHE_PATH.write_text(json.dumps(rows, ensure_ascii=False))
    except OSError:
        pass


def _match(rows: List[dict], query: str) -> Optional[dict]:
    q = query.strip().lower()
    for bucket in (
        [r for r in rows if str(r.get("app_name", "")).lower() == q],
        [r for r in rows if q in str(r.get("app_name", "")).lower()],
        [r for r in rows if q in str(r.get("title", "")).lower()],
    ):
        if bucket:
            return bucket[0]
    return None


def _cache_still_valid(rows: List[dict]) -> bool:
    """Cheap liveness check: the process is alive and the window still captures."""
    import signal

    for row in rows:
        pid = int(row.get("pid") or 0)
        try:
            os.kill(pid, 0)
        except OSError:
            return False
    return True


def resolve_window(query: str, probe_capture: bool = True) -> Optional[dict]:
    """Resolve an app name to a window id, preferring a cached mapping.

    Quartz enumeration needs PyObjC, which forces a re-exec on many interpreters
    (~0.6 s). Reusing a cached row keeps the common repeat-read path fast; the
    cache is validated by a cheap screencapture probe and rebuilt on failure.
    """
    cached = load_cache()
    hit = _match(cached, query)
    if hit and _cache_still_valid([hit]) and probe_capture:
        probe = Path(tempfile.gettempdir()) / ("wb_remote_probe_%d.png" % os.getpid())
        try:
            capture(str(hit["window_id"]), probe)
            hit["cache"] = "hit"
            return hit
        except Exception:  # noqa: BLE001 - fall through to a full rebuild
            pass
        finally:
            try:
                probe.unlink()
            except OSError:
                pass
    ensure_quartz()
    rows = list_windows()
    save_cache(rows)
    found = _match(rows, query)
    if found:
        found["cache"] = "rebuilt"
    return found


def png_dimensions(path: Path) -> Optional[Tuple[int, int]]:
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


def optimize_image(path: Path, crop: str, max_width: int) -> dict:
    """Crop a vertical band and/or downscale to cut transcription cost."""
    meta = {"applied": False, "crop": crop, "max_width": max_width}
    if crop == "full" and (max_width <= 0 or max_width >= 3000):
        return meta
    try:
        from PIL import Image
    except ImportError:
        meta["note"] = "Pillow unavailable; image left uncropped"
        return meta
    with Image.open(path) as im:
        width, height = im.size
        box = (0, 0, width, height)
        if crop == "bottom":
            box = (0, int(height * 0.40), width, height)
        elif crop == "top":
            box = (0, 0, width, int(height * 0.60))
        elif crop == "middle":
            box = (0, int(height * 0.25), width, int(height * 0.85))
        out = im.crop(box)
        if max_width > 0 and out.size[0] > max_width:
            out.thumbnail((max_width, max_width * 4))
        out.save(path, optimize=True)
        meta.update(applied=True, size_px=list(out.size), bytes=path.stat().st_size)
    return meta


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
        raise RuntimeError("Quartz failed to open image: %s" % path)
    cg_img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    if cg_img is None:
        raise RuntimeError("Quartz failed to decode image: %s" % path)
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


OCR_CUSTOM_WORDS = [
    "Claude", "Claude Code", "Anthropic", "ChatGPT", "Codex", "OpenAI", "Cursor",
    "Grok", "Grok Build", "OpenCode", "DeepSeek", "Gemini", "WorkBuddy", "GitHub",
    "worktree", "sandbox", "gitignore", "README", "SKILL.md", "Python", "Terminal",
]


def ocr_source(path: Path, crop: str) -> Path:
    """Full-resolution crop for OCR.

    Downscaling before OCR blurs small CJK glyphs and Latin names (measured:
    1400px input misread several words that the native Retina crop read
    correctly, and native resolution was also faster). OCR therefore always
    runs on an un-downscaled crop; --max-width only affects the image handed
    to visual transcription.
    """
    if crop == "full":
        return path
    try:
        from PIL import Image
    except ImportError:
        return path
    dest = path.with_name(path.stem + "_ocr.png")
    with Image.open(path) as im:
        width, height = im.size
        box = {
            "bottom": (0, int(height * 0.40), width, height),
            "top": (0, 0, width, int(height * 0.60)),
            "middle": (0, int(height * 0.25), width, int(height * 0.85)),
        }.get(crop, (0, 0, width, height))
        im.crop(box).save(dest)
    return dest


def run_vision_ocr(image_path: Path) -> List[str]:
    import Vision
    from Foundation import NSURL

    url = NSURL.fileURLWithPath_(str(image_path.resolve()))
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLanguages_(["zh-Hans", "en-US"])
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(True)
    req.setCustomWords_(OCR_CUSTOM_WORDS)
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError("Vision OCR failed: %s" % (err,))
    items = []
    for obs in (req.results() or []):
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        bb = obs.boundingBox()
        top_y = 1.0 - (bb.origin.y + bb.size.height / 2.0)
        items.append((round(top_y * 60), bb.origin.x, str(cand[0].string())))
    items.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in items]


def attach_ocr(payload: dict, image_path: Path, crop: str = "full") -> float:
    """Run OCR on a full-resolution crop; must be called before downscaling."""
    started = time.time()
    src = image_path
    try:
        src = ocr_source(image_path, crop)
        payload["ocr_text"] = "\n".join(run_vision_ocr(src))
        payload["ocr_source_px"] = list(png_dimensions(src) or [])
        payload["ocr_status"] = "ok"
        payload["ocr_engine"] = "apple-vision"
    except Exception as exc:  # noqa: BLE001 - OCR is an optional enhancement
        payload["ocr_text"] = None
        payload["ocr_status"] = "ocr_unavailable"
        payload["ocr_error"] = "%s: %s" % (type(exc).__name__, exc)
    finally:
        if src != image_path:
            try:
                src.unlink()
            except OSError:
                pass
    return round((time.time() - started) * 1000)


def cleanup_old_captures(
    directory: Path, stem_prefix: str, max_age_sec: float, keep: Optional[Path] = None
) -> None:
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
    global _ARGV
    _ARGV = list(sys.argv[1:])

    tmp_dir = Path(tempfile.gettempdir())
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("window_id", nargs="?", help="CGWindowNumber; omit with --list or --app")
    parser.add_argument("--list", action="store_true", help="list on-screen windows as JSON")
    parser.add_argument("--app", default=None, help="resolve a window by app name / bundle id")
    parser.add_argument("--once", action="store_true", help="capture a single frame")
    parser.add_argument("--out", default=None, help="output PNG path for --once")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="normal")
    parser.add_argument("--interval", type=float, default=None, help="seconds between frames")
    parser.add_argument("--stable", type=int, default=None, help="consecutive quiet frames")
    parser.add_argument("--max", type=int, default=None, help="maximum polling rounds")
    parser.add_argument("--threshold", type=float, default=None, help="mean grey diff tolerance")
    parser.add_argument("--backoff", type=float, default=None, help="interval growth factor")
    parser.add_argument("--budget", type=float, default=None, help="overall polling budget (s)")
    parser.add_argument(
        "--crop",
        choices=["full", "bottom", "top", "middle"],
        default="full",
        help="keep only part of the window (bottom = newest chat/log region)",
    )
    parser.add_argument("--max-width", type=int, default=0, help="downscale to this pixel width")
    parser.add_argument("--prefix", default=None, help="temp/final file prefix")
    parser.add_argument("--ocr", action="store_true", help="run Apple Vision OCR on final frame")
    parser.add_argument(
        "--cleanup-age", type=float, default=3600.0, help="delete old wb_remote_*.png after N seconds"
    )
    args = parser.parse_args()

    started = time.time()

    if args.list:
        ensure_quartz()
        try:
            rows = list_windows()
        except Exception as exc:  # noqa: BLE001
            emit(status="error", error="%s: %s" % (type(exc).__name__, exc), windows=[])
            return 1
        emit(
            status="ok",
            count=len(rows),
            windows=rows,
            elapsed_sec=round(time.time() - started, 2),
            sampled_at=now_str(),
        )
        return 0

    target = args.window_id
    resolved = None
    if args.app:
        ensure_quartz()
        resolved = resolve_window(args.app)
        if not resolved:
            emit(
                status="error",
                error="no on-screen window matches %r" % args.app,
                hint="run with --list to see candidates",
                window_id=None,
                sampled_at=now_str(),
            )
            return 1
        target = str(resolved["window_id"])

    if not target:
        emit(status="error", error="provide a window_id, --app, or --list", sampled_at=now_str())
        return 1

    if args.ocr:
        ensure_vision()

    interval, stable, rounds_max, threshold, backoff, budget = PRESETS[args.preset]
    if args.interval is not None:
        interval = args.interval
    if args.stable is not None:
        stable = args.stable
    if args.max is not None:
        rounds_max = args.max
    if args.threshold is not None:
        threshold = args.threshold
    if args.backoff is not None:
        backoff = args.backoff
    if args.budget is not None:
        budget = args.budget

    wid_safe = "".join(ch for ch in str(target) if ch.isalnum() or ch in ("-", "_")) or "win"
    timings = {}

    try:
        if is_screen_locked():
            emit(
                status="screen_locked",
                path=None,
                rounds=0,
                elapsed_sec=round(time.time() - started, 2),
                last_diff=None,
                window_id=str(target),
                sampled_at=now_str(),
                error="macOS screen is locked; unlock the Mac before capturing or operating apps.",
            )
            return 1

        if args.once:
            out = Path(args.out) if args.out else (tmp_dir / ("wb_remote_%s_%d.png" % (wid_safe, os.getpid())))
            t_cap = time.time()
            dims = capture(target, out)
            timings["capture_ms"] = round((time.time() - t_cap) * 1000)
            ocr_payload: dict = {}
            if args.ocr:
                timings["ocr_ms"] = attach_ocr(ocr_payload, out, args.crop)
            t_opt = time.time()
            image_meta = optimize_image(out, args.crop, args.max_width)
            timings["optimize_ms"] = round((time.time() - t_opt) * 1000)
            cleanup_old_captures(out.parent, "wb_remote_", args.cleanup_age, keep=out)
            payload = {
                "status": "captured",
                "path": str(out),
                "size_px": dims,
                "image": image_meta,
                "rounds": 1,
                "elapsed_sec": round(time.time() - started, 2),
                "last_diff": None,
                "window_id": str(target),
                "sampled_at": now_str(),
            }
            if resolved:
                payload["resolved"] = resolved
            payload.update(ocr_payload)
            payload["timings_ms"] = timings
            emit(**payload)
            return 0

        prefix_str = args.prefix or str(tmp_dir / ("wb_remote_%s_%d" % (wid_safe, os.getpid())))
        prev = Path(prefix_str + "_prev.png")
        cur = Path(prefix_str + "_cur.png")
        final = Path(prefix_str + "_final.png")

        t_first = time.time()
        dims = capture(target, prev)
        timings["first_capture_ms"] = round((time.time() - t_first) * 1000)

        quiet = 0
        last_diff: Optional[float] = None
        diff_backend: Optional[str] = None
        rounds = 0
        status = "timeout"
        sleep_s = interval
        diffs: List[float] = []

        while rounds < max(1, rounds_max) and (time.time() - started) < budget:
            time.sleep(max(0.2, sleep_s))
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
                    elapsed_sec=round(time.time() - started, 2),
                    last_diff=last_diff,
                    window_id=str(target),
                    sampled_at=now_str(),
                    error="macOS screen became locked during polling.",
                )
                return 1
            capture(target, cur)
            rounds += 1
            last_diff, diff_backend = diff_score(prev, cur)
            diffs.append(last_diff)
            quiet = quiet + 1 if last_diff < threshold else 0
            shutil.copyfile(cur, prev)
            if quiet >= stable:
                status = "stable"
                break
            sleep_s = min(sleep_s * backoff, 15.0)

        shutil.copyfile(cur if cur.exists() else prev, final)
        for temp in (prev, cur):
            try:
                temp.unlink()
            except OSError:
                pass
        ocr_payload: dict = {}
        if args.ocr:
            timings["ocr_ms"] = attach_ocr(ocr_payload, final, args.crop)
        t_opt = time.time()
        image_meta = optimize_image(final, args.crop, args.max_width)
        timings["optimize_ms"] = round((time.time() - t_opt) * 1000)
        cleanup_old_captures(final.parent, "wb_remote_", args.cleanup_age, keep=final)

        payload = {
            "status": status,
            "path": str(final),
            "size_px": dims,
            "image": image_meta,
            "rounds": rounds,
            "elapsed_sec": round(time.time() - started, 2),
            "last_diff": last_diff,
            "diff_backend": diff_backend,
            "diff_history": diffs[-6:],
            "window_id": str(target),
            "sampled_at": now_str(),
            "preset": args.preset,
        }
        if resolved:
            payload["resolved"] = resolved
        payload.update(ocr_payload)
        payload["timings_ms"] = timings
        emit(**payload)
        return 0
    except Exception as exc:  # noqa: BLE001 - report any failure as JSON
        emit(
            status="error",
            path=None,
            rounds=0,
            elapsed_sec=round(time.time() - started, 2),
            last_diff=None,
            window_id=str(target),
            sampled_at=now_str(),
            error="%s: %s" % (type(exc).__name__, exc),
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())