#!/usr/bin/env python3
"""shortfit — check and fix short-form vertical videos before you post them.

AI video generators and editors happily export 10-second 720x1280 clips when
you asked for 8-second 1080x1920. shortfit catches that before upload:

    shortfit check clip.mp4 --width 1080 --height 1920 --max-duration 8
    shortfit fix   clip.mp4 -o clip_fixed.mp4 --duration 8
    shortfit frames clip_fixed.mp4 --out frames/ --count 5
    shortfit info  clip.mp4

No third-party Python dependencies. Requires ffmpeg and ffprobe on PATH.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path

__version__ = "0.1.0"

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


# --------------------------------------------------------------------------
# Probing
# --------------------------------------------------------------------------

@dataclass
class VideoInfo:
    path: str
    duration: float | None
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    pix_fmt: str | None
    audio_codec: str | None
    has_audio: bool
    bitrate_kbps: float | None
    size_mb: float

    @property
    def aspect(self) -> float | None:
        if self.width and self.height:
            return self.width / self.height
        return None


def _require(tool: str) -> str:
    found = shutil.which(tool)
    if not found:
        raise RuntimeError(
            f"{tool} not found on PATH. Install ffmpeg first "
            "(https://ffmpeg.org/download.html)."
        )
    return found


def probe(path: str | Path) -> VideoInfo:
    """Return stream/format facts about a media file via ffprobe."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"no such file: {p}")
    ffprobe = _require("ffprobe")
    cmd = [
        ffprobe, "-v", "error",
        "-show_entries",
        "stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt",
        "-show_entries", "format=duration,bit_rate,size",
        "-of", "json", str(p),
    ]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {p}: {out.stderr.strip()}")
    data = json.loads(out.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = None
    rate = video.get("r_frame_rate")
    if rate:
        try:
            fps = float(Fraction(rate))
        except (ValueError, ZeroDivisionError):
            fps = None
    if fps == 0:
        fps = None

    duration = float(fmt["duration"]) if fmt.get("duration") else None
    bitrate = float(fmt["bit_rate"]) / 1000 if fmt.get("bit_rate") else None
    size = int(fmt["size"]) if fmt.get("size") else p.stat().st_size

    return VideoInfo(
        path=str(p),
        duration=duration,
        width=video.get("width"),
        height=video.get("height"),
        fps=fps,
        video_codec=video.get("codec_name"),
        pix_fmt=video.get("pix_fmt"),
        audio_codec=audio.get("codec_name") if audio else None,
        has_audio=audio is not None,
        bitrate_kbps=bitrate,
        size_mb=size / (1024 * 1024),
    )


# --------------------------------------------------------------------------
# Checking
# --------------------------------------------------------------------------

@dataclass
class Check:
    name: str
    status: str
    actual: str
    expected: str


@dataclass
class Report:
    file: str
    ok: bool
    checks: list[Check] = field(default_factory=list)
    info: dict = field(default_factory=dict)


@dataclass
class Spec:
    width: int = 1080
    height: int = 1920
    max_duration: float | None = None
    min_duration: float | None = None
    exact_duration: float | None = None
    duration_tolerance: float = 0.15
    min_fps: float = 24.0
    max_fps: float = 60.0
    require_audio: bool = False
    forbid_audio: bool = False
    max_size_mb: float | None = None


def check_video(info: VideoInfo, spec: Spec) -> Report:
    checks: list[Check] = []

    def add(name, status, actual, expected):
        checks.append(Check(name, status, str(actual), str(expected)))

    # Resolution — exact match is what platforms reward; smaller means the
    # platform upscales a soft image, larger just wastes upload time.
    if info.width and info.height:
        if (info.width, info.height) == (spec.width, spec.height):
            add("resolution", PASS, f"{info.width}x{info.height}",
                f"{spec.width}x{spec.height}")
        elif info.width >= spec.width and info.height >= spec.height:
            add("resolution", WARN, f"{info.width}x{info.height}",
                f"{spec.width}x{spec.height} (larger is OK, just heavier)")
        else:
            add("resolution", FAIL, f"{info.width}x{info.height}",
                f"{spec.width}x{spec.height}")
    else:
        add("resolution", FAIL, "no video stream", f"{spec.width}x{spec.height}")

    # Aspect ratio
    target_aspect = spec.width / spec.height
    if info.aspect:
        if math.isclose(info.aspect, target_aspect, rel_tol=0.01):
            add("aspect", PASS, f"{info.aspect:.4f}", f"{target_aspect:.4f} (9:16)")
        else:
            add("aspect", FAIL, f"{info.aspect:.4f}", f"{target_aspect:.4f} (9:16)")

    # Duration
    if info.duration is not None:
        d = info.duration
        if spec.exact_duration is not None:
            ok = abs(d - spec.exact_duration) <= spec.duration_tolerance
            add("duration", PASS if ok else FAIL, f"{d:.3f}s",
                f"{spec.exact_duration}s ±{spec.duration_tolerance}s")
        elif spec.max_duration is not None or spec.min_duration is not None:
            ok = True
            if spec.max_duration is not None and d > spec.max_duration + spec.duration_tolerance:
                ok = False
            if spec.min_duration is not None and d < spec.min_duration - spec.duration_tolerance:
                ok = False
            lo = spec.min_duration if spec.min_duration is not None else 0
            hi = spec.max_duration if spec.max_duration is not None else "∞"
            add("duration", PASS if ok else FAIL, f"{d:.3f}s", f"{lo}s – {hi}s")
        else:
            add("duration", PASS, f"{d:.3f}s", "any (set --max-duration to enforce)")

    # Frame rate
    if info.fps:
        ok = spec.min_fps <= info.fps <= spec.max_fps
        add("fps", PASS if ok else WARN, f"{info.fps:.2f}",
            f"{spec.min_fps:g}–{spec.max_fps:g}")

    # Codecs / pixel format
    if info.video_codec:
        ok = info.video_codec in ("h264", "hevc")
        add("video codec", PASS if ok else WARN, info.video_codec, "h264 or hevc")
    if info.pix_fmt:
        ok = info.pix_fmt in ("yuv420p", "yuvj420p")
        add("pixel format", PASS if ok else WARN, info.pix_fmt, "yuv420p")

    # Audio
    if spec.forbid_audio:
        add("audio", FAIL if info.has_audio else PASS,
            info.audio_codec or "none", "no audio track")
    elif spec.require_audio:
        add("audio", PASS if info.has_audio else FAIL,
            info.audio_codec or "none", "audio track required")
    else:
        add("audio", PASS, info.audio_codec or "none", "optional")

    # File size
    if spec.max_size_mb is not None:
        ok = info.size_mb <= spec.max_size_mb
        add("file size", PASS if ok else FAIL, f"{info.size_mb:.2f} MB",
            f"≤ {spec.max_size_mb:g} MB")
    else:
        add("file size", PASS, f"{info.size_mb:.2f} MB", "any")

    ok = all(c.status != FAIL for c in checks)
    return Report(file=info.path, ok=ok, checks=checks, info=asdict(info))


def print_report(report: Report) -> None:
    print(f"{report.file}: {'OK' if report.ok else 'NEEDS FIX'}")
    width = max(len(c.name) for c in report.checks)
    for c in report.checks:
        print(f"  [{c.status}] {c.name:<{width}}  {c.actual}  (expected {c.expected})")


# --------------------------------------------------------------------------
# Fixing
# --------------------------------------------------------------------------

def build_fix_filter(width: int, height: int, mode: str) -> str:
    """ffmpeg -vf / -filter_complex graph that lands exactly on width x height."""
    if mode == "crop":
        # Scale to cover, centre-crop the overflow. No bars, some picture lost.
        return (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1")
    if mode == "pad":
        # Scale to fit, pad with black bars. Nothing lost, bars visible.
        return (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1")
    if mode == "blur":
        # Blurred-background fill, the look platforms themselves use.
        return (
            f"[0:v]split[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=20:10[bgb];"
            f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
    raise ValueError(f"unknown mode: {mode}")


def fix_video(src: str | Path, dst: str | Path, *, width: int = 1080,
              height: int = 1920, duration: float | None = None,
              start: float = 0.0, mode: str = "crop", fps: float | None = None,
              crf: int = 18, preset: str = "medium",
              strip_audio: bool = False) -> Path:
    """Re-encode src to exactly width x height (and duration, if given)."""
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        raise FileNotFoundError(f"no such file: {src}")
    if src.resolve() == dst.resolve():
        raise ValueError("output must differ from input")
    ffmpeg = _require("ffmpeg")
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg, "-y", "-v", "error"]
    if start:
        cmd += ["-ss", str(start)]
    cmd += ["-i", str(src)]
    if duration is not None:
        cmd += ["-t", str(duration)]

    graph = build_fix_filter(width, height, mode)
    if mode == "blur":
        cmd += ["-filter_complex", graph, "-map", "[v]"]
        if not strip_audio:
            cmd += ["-map", "0:a?"]
    else:
        cmd += ["-vf", graph]

    cmd += ["-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-crf", str(crf), "-preset", preset]
    if fps:
        cmd += ["-r", str(fps)]
    if strip_audio:
        cmd += ["-an"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-shortest"]
    cmd += ["-movflags", "+faststart", str(dst)]

    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {out.stderr.strip()}")
    return dst


# --------------------------------------------------------------------------
# Frame extraction (visual self-check)
# --------------------------------------------------------------------------

def extract_frames(src: str | Path, out_dir: str | Path, count: int = 5) -> list[Path]:
    """Extract `count` evenly spaced frames plus a contact sheet.

    The first frame is taken at t=0 on purpose: on a vertical feed the first
    frame is the cover, so it is the one frame you must eyeball.
    """
    src, out_dir = Path(src), Path(out_dir)
    info = probe(src)
    if not info.duration:
        raise RuntimeError(f"cannot determine duration of {src}")
    ffmpeg = _require("ffmpeg")
    out_dir.mkdir(parents=True, exist_ok=True)

    times = [0.0] if count == 1 else [
        info.duration * i / count for i in range(count)
    ]
    frames: list[Path] = []
    for i, t in enumerate(times, 1):
        frame = out_dir / f"frame-{i:02d}.jpg"
        cmd = [ffmpeg, "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src),
               "-frames:v", "1", "-q:v", "2", str(frame)]
        out = subprocess.run(cmd, capture_output=True, text=True)
        if out.returncode != 0:
            raise RuntimeError(f"ffmpeg failed extracting frame {i}: {out.stderr.strip()}")
        frames.append(frame)

    if len(frames) > 1:
        sheet = out_dir / "contact-sheet.jpg"
        cols = min(len(frames), 5)
        rows = math.ceil(len(frames) / cols)
        cmd = [ffmpeg, "-y", "-v", "error", "-i", str(out_dir / "frame-%02d.jpg"),
               "-filter_complex",
               f"scale=270:-1,tile={cols}x{rows}:margin=4:padding=4",
               "-frames:v", "1", "-q:v", "2", str(sheet)]
        out = subprocess.run(cmd, capture_output=True, text=True)
        if out.returncode == 0 and sheet.is_file():
            frames.append(sheet)
    return frames


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _spec_from_args(args) -> Spec:
    return Spec(
        width=args.width, height=args.height,
        max_duration=args.max_duration, min_duration=args.min_duration,
        exact_duration=args.exact_duration,
        require_audio=args.require_audio, forbid_audio=args.no_audio,
        max_size_mb=args.max_size_mb,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="shortfit",
        description="Check and fix short-form vertical videos before posting.")
    parser.add_argument("--version", action="version",
                        version=f"shortfit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="verify a clip against a spec")
    p_check.add_argument("file")
    p_check.add_argument("--width", type=int, default=1080)
    p_check.add_argument("--height", type=int, default=1920)
    p_check.add_argument("--max-duration", type=float)
    p_check.add_argument("--min-duration", type=float)
    p_check.add_argument("--exact-duration", type=float,
                         help="require this duration (±0.15s), e.g. 8")
    p_check.add_argument("--require-audio", action="store_true")
    p_check.add_argument("--no-audio", action="store_true",
                         help="fail if an audio track is present")
    p_check.add_argument("--max-size-mb", type=float)
    p_check.add_argument("--json", action="store_true")

    p_fix = sub.add_parser("fix", help="re-encode a clip to spec")
    p_fix.add_argument("file")
    p_fix.add_argument("-o", "--output", required=True)
    p_fix.add_argument("--width", type=int, default=1080)
    p_fix.add_argument("--height", type=int, default=1920)
    p_fix.add_argument("--duration", type=float,
                       help="trim to this many seconds, e.g. 8")
    p_fix.add_argument("--start", type=float, default=0.0,
                       help="start offset in seconds")
    p_fix.add_argument("--mode", choices=["crop", "pad", "blur"], default="crop",
                       help="how to reach 9:16 from another shape (default crop)")
    p_fix.add_argument("--fps", type=float)
    p_fix.add_argument("--crf", type=int, default=18,
                       help="x264 quality, lower is better (default 18)")
    p_fix.add_argument("--strip-audio", action="store_true")

    p_frames = sub.add_parser("frames", help="extract frames for a visual check")
    p_frames.add_argument("file")
    p_frames.add_argument("--out", default="frames")
    p_frames.add_argument("--count", type=int, default=5)

    p_info = sub.add_parser("info", help="print probe facts as JSON")
    p_info.add_argument("file")

    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            report = check_video(probe(args.file), _spec_from_args(args))
            if args.json:
                print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
            else:
                print_report(report)
            return 0 if report.ok else 1

        if args.command == "fix":
            dst = fix_video(args.file, args.output, width=args.width,
                            height=args.height, duration=args.duration,
                            start=args.start, mode=args.mode, fps=args.fps,
                            crf=args.crf, strip_audio=args.strip_audio)
            print(f"wrote {dst}")
            spec = Spec(width=args.width, height=args.height,
                        exact_duration=args.duration)
            report = check_video(probe(dst), spec)
            print_report(report)
            return 0 if report.ok else 1

        if args.command == "frames":
            for frame in extract_frames(args.file, args.out, args.count):
                print(frame)
            return 0

        if args.command == "info":
            print(json.dumps(asdict(probe(args.file)), indent=2, ensure_ascii=False))
            return 0
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
