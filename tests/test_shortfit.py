"""End-to-end tests: synthetic clips are generated with ffmpeg, then run
through the exact check/fix/frames paths a user would use."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import shortfit  # noqa: E402

HAS_FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def make_clip(path: Path, width=720, height=1280, seconds=10, audio=True):
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "lavfi", "-i",
           f"testsrc2=size={width}x{height}:rate=30:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True, capture_output=True)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required")
class ShortfitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        # The classic AI-generator export: 10s, 720x1280.
        cls.raw = cls.dir / "raw.mp4"
        make_clip(cls.raw)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_probe_reads_facts(self):
        info = shortfit.probe(self.raw)
        self.assertEqual((info.width, info.height), (720, 1280))
        self.assertAlmostEqual(info.duration, 10.0, delta=0.2)
        self.assertTrue(info.has_audio)
        self.assertEqual(info.video_codec, "h264")

    def test_check_flags_wrong_spec(self):
        spec = shortfit.Spec(width=1080, height=1920, exact_duration=8)
        report = shortfit.check_video(shortfit.probe(self.raw), spec)
        self.assertFalse(report.ok)
        failed = {c.name for c in report.checks if c.status == shortfit.FAIL}
        self.assertIn("resolution", failed)
        self.assertIn("duration", failed)

    def test_fix_lands_exactly_on_spec(self):
        out = self.dir / "fixed.mp4"
        shortfit.fix_video(self.raw, out, width=1080, height=1920, duration=8)
        info = shortfit.probe(out)
        self.assertEqual((info.width, info.height), (1080, 1920))
        self.assertAlmostEqual(info.duration, 8.0, delta=0.15)
        report = shortfit.check_video(
            info, shortfit.Spec(width=1080, height=1920, exact_duration=8))
        self.assertTrue(report.ok, report.checks)

    def test_fix_modes_pad_and_blur(self):
        landscape = self.dir / "landscape.mp4"
        make_clip(landscape, width=1280, height=720, seconds=2, audio=False)
        for mode in ("pad", "blur", "crop"):
            out = self.dir / f"fixed-{mode}.mp4"
            shortfit.fix_video(landscape, out, mode=mode)
            info = shortfit.probe(out)
            self.assertEqual((info.width, info.height), (1080, 1920), mode)

    def test_fix_strip_audio_and_no_audio_check(self):
        out = self.dir / "silent.mp4"
        shortfit.fix_video(self.raw, out, duration=8, strip_audio=True)
        info = shortfit.probe(out)
        self.assertFalse(info.has_audio)
        report = shortfit.check_video(
            info, shortfit.Spec(exact_duration=8, forbid_audio=True))
        self.assertTrue(report.ok, report.checks)

    def test_frames_extracts_cover_and_sheet(self):
        frames = shortfit.extract_frames(self.raw, self.dir / "frames", count=5)
        names = [f.name for f in frames]
        self.assertIn("frame-01.jpg", names)
        self.assertIn("contact-sheet.jpg", names)
        for frame in frames:
            self.assertGreater(frame.stat().st_size, 0)

    def test_cli_check_exit_codes_and_json(self):
        bad = subprocess.run(
            [sys.executable, "-m", "shortfit", "check", str(self.raw),
             "--exact-duration", "8", "--json"],
            capture_output=True, text=True,
            cwd=Path(__file__).resolve().parent.parent)
        self.assertEqual(bad.returncode, 1)
        self.assertFalse(json.loads(bad.stdout)["ok"])

        missing = subprocess.run(
            [sys.executable, "-m", "shortfit", "check", "nope.mp4"],
            capture_output=True, text=True,
            cwd=Path(__file__).resolve().parent.parent)
        self.assertEqual(missing.returncode, 2)


if __name__ == "__main__":
    unittest.main()
