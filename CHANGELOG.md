# Changelog

## 0.1.0 — 2026-12-14

- `check`: verify resolution, aspect ratio, duration (exact/min/max with
  tolerance), fps, video codec, pixel format, audio presence and file size,
  with pass/fail exit codes and `--json` output.
- `fix`: re-encode to an exact vertical spec (default 1080×1920), trim to a
  target duration, crop/pad/blur modes, H.264 High + AAC + faststart, then
  re-check the output automatically.
- `frames`: extract evenly spaced frames (first frame at t=0, the cover)
  plus a contact sheet for visual self-checks.
- `info`: probe facts as JSON.
- Zero third-party Python dependencies; requires ffmpeg/ffprobe.
