# shortfit

Check and fix short-form vertical videos **before** you post them.

AI video generators and editors love exporting the wrong thing: you asked for
an 8-second 1080×1920 clip and got 10 seconds at 720×1280. Upload that and
the platform upscales a soft image, your cover frame is whatever it grabs,
and you only find out after posting. `shortfit` catches it in one command,
fixes it in another, and pulls frames so you can eyeball the cover.

No third-party Python dependencies — just Python 3.10+ and
[ffmpeg](https://ffmpeg.org/download.html) (`ffmpeg` + `ffprobe` on PATH).

## Install

```bash
git clone https://github.com/along9614/shortfit.git
cd shortfit
pip install .        # gives you the `shortfit` command
# or run it in place:
python3 shortfit.py --help
```

## Usage

### Check a clip against your spec

```bash
shortfit check clip.mp4 --width 1080 --height 1920 --exact-duration 8
```

```
clip.mp4: NEEDS FIX
  [FAIL] resolution   720x1280  (expected 1080x1920)
  [PASS] aspect       0.5625    (expected 0.5625 (9:16))
  [FAIL] duration     10.000s   (expected 8s ±0.15s)
  [PASS] fps          30.00     (expected 24–60)
  [PASS] video codec  h264      (expected h264 or hevc)
  [PASS] pixel format yuv420p   (expected yuv420p)
  [PASS] audio        aac       (expected optional)
  [PASS] file size    1.24 MB   (expected any)
```

Exit code is `0` when the clip passes, `1` when it needs a fix, `2` on
error — so it drops straight into a publish script or CI. Add `--json` for
machine-readable output. Other checks: `--max-duration`, `--min-duration`,
`--require-audio`, `--no-audio`, `--max-size-mb`.

### Fix it

```bash
shortfit fix clip.mp4 -o clip_fixed.mp4 --duration 8
```

Re-encodes to exactly 1080×1920 (configurable), trims to the duration you
ask for, encodes H.264 High / yuv420p / AAC with faststart, then re-checks
the output and prints the report so you can see it pass.

Coming from a different shape? `--mode` controls how 9:16 is reached:

| mode   | what happens                                             |
|--------|----------------------------------------------------------|
| `crop` | scale to cover, centre-crop (default, no bars)           |
| `pad`  | scale to fit, black bars                                 |
| `blur` | blurred-background fill, like the platforms do           |

More options: `--start` (trim offset), `--fps`, `--crf` (quality, default
18), `--strip-audio`.

### Eyeball the frames

```bash
shortfit frames clip_fixed.mp4 --out frames/ --count 5
```

Extracts evenly spaced frames plus a contact sheet. Frame 1 is taken at
`t=0` on purpose — on a vertical feed the first frame is your cover, so it
is the one frame you must look at before posting.

### Probe facts

```bash
shortfit info clip.mp4   # JSON: duration, resolution, fps, codecs, size…
```

## Why not just use ffmpeg directly?

You can — `shortfit` is a thin, opinionated layer over it. What it adds is
the *checklist*: exact resolution, aspect, duration tolerance, fps range,
codec/pixel-format sanity, audio presence, file size, with pass/fail exit
codes, and a fix command that verifies its own output instead of trusting
that the encode did what you meant.

## Development

```bash
python3 -m unittest discover -s tests -v
```

Tests generate synthetic clips with ffmpeg and run the real
check → fix → frames path end to end.

## 中文说明

`shortfit` 是给竖屏短视频创作者的发布前检查工具。AI 生成工具经常导出
错误规格（比如要 8 秒 1080×1920，给的是 10 秒 720×1280），发出去才发现
画面糊、时长不对。

- `shortfit check 视频.mp4 --exact-duration 8` — 按规格逐项检查
  （分辨率、画幅、时长、帧率、编码、音轨、文件大小），不合格直接报 FAIL
- `shortfit fix 视频.mp4 -o 成品.mp4 --duration 8` — 一键裁到 8 秒、
  放大到 1080×1920、高码率重编码，修完自动复查一遍
- `shortfit frames 成品.mp4` — 抽帧拼成联系表，发布前先看第一帧
  （封面）和整体画面

只需 Python 3.10+ 和 ffmpeg，无第三方依赖。

## License

MIT
