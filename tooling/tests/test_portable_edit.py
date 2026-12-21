import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from portable_edit import execute, within
from portable_fx import apply_fx


CORE = Path(__file__).resolve().parents[2]


class PortableEditTest(unittest.TestCase):
    def effect_luma(self, preset, amount, expression):
        filters = [
            f"nullsrc=size=160x96:rate=30,trim=end_frame=8,"
            f"geq=lum='{expression}':cb=128:cr=128,format=yuv420p[base_v]"
        ]
        cue = {"preset": preset, "at": 4, "frames": 2, "amount": amount}
        video, _ = apply_fx(filters, [cue], 30, 160, 96)
        filters.append(f"{video}extractplanes=y")
        pixels = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", ";".join(filters),
            "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ], timeout=10)
        self.assertEqual(len(pixels), 8 * 160 * 96)
        return list(pixels[::160 * 96])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_motion_trail_weights_current_frame_and_preserves_timing(self):
        # Linear ramp in time. At full strength, the weighted mean lags by 4/7 frame.
        self.assertEqual(self.effect_luma("motion_trail", 100, "N*14"),
                         [0, 14, 28, 42, 48, 62, 84, 98])
        self.assertEqual(self.effect_luma("motion_trail", 1, "N*14"),
                         [0, 14, 28, 42, 56, 70, 84, 98])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_pixel_punch_amount_changes_centered_crop(self):
        # Horizontal ramp. The left edge reveals the crop offset directly.
        for amount, offset in ((10, 4), (100, 40)):
            self.assertEqual(self.effect_luma("pixel_punch", amount, "X"),
                             [0, 0, 0, 0, offset, offset, 0, 0])

    def test_project_root_rejects_symlink_and_parent_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "escape").symlink_to(root.parent)
            for relative in ("../outside", "escape/outside"):
                with self.assertRaises(ValueError):
                    within(root, relative, exists=False)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_neutral_edit_renders_and_exports_through_mcp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            subprocess.run(["sh", str(CORE / "examples/portable-edit/generate.sh"), str(root)],
                           check=True)
            draft = json.loads((root / "edit.json").read_text())
            requests = [
                {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                {"method": "notifications/initialized"},
                {"id": 2, "method": "tools/list"},
            ]
            for index, (name, arguments) in enumerate((
                ("save_edit", {"draft": draft, "output": "draft.json"}),
                ("inspect_edit", {"plan": "draft.json"}),
                ("render_preview", {"plan": "draft.json", "output": "preview.mp4"}),
                ("export_timeline", {"plan": "draft.json", "output": "timeline.fcpxml"}),
                ("render_preview", {"plan": "draft.json", "output": "preview.mp4"}),
            ), 3):
                requests.append({"id": index, "method": "tools/call",
                                 "params": {"name": name, "arguments": arguments}})
            result = subprocess.run(
                [sys.executable, str(CORE / "tooling/portable_edit_mcp.py"), "--root", str(root)],
                text=True, capture_output=True, check=True, timeout=40,
                input="".join(json.dumps({"jsonrpc": "2.0", **item}) + "\n" for item in requests),
            )
            responses = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([r["id"] for r in responses], list(range(1, 8)))
            self.assertEqual(len(responses[1]["result"]["tools"]), 5)
            for response in responses[2:-1]:
                record = response["result"]
                self.assertFalse(record.get("isError"), record)
                self.assertEqual(json.loads(record["content"][0]["text"])["frames"], 105)
            self.assertTrue(responses[-1]["result"]["isError"])
            timeline = ET.parse(root / "timeline.fcpxml")
            clips = timeline.findall(".//asset-clip")
            still = timeline.find(".//asset[@name='card.png']")
            self.assertEqual(still.get("duration"), "30s")
            self.assertEqual([clip.get("offset") for clip in clips], ["0s", "3/2s", "3s"])
            output = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(root / "preview.mp4"),
            ], text=True)
            video, audio = json.loads(output)["streams"]
            self.assertEqual((video["width"], video["height"], video["nb_frames"]), (540, 960, "105"))
            self.assertEqual(audio["codec_name"], "aac")

            draft["cuts"][0]["out"] = 9999
            (root / "invalid.json").write_text(json.dumps(draft))
            with self.assertRaises(ValueError):
                execute(root, "inspect", "invalid.json")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_batch_keeps_prompts_and_effects_and_validates_before_writing(self):
        from portable_edit_batch import render_batch

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            subprocess.run(["sh", str(CORE / "examples/portable-edit/generate.sh"), str(root)],
                           check=True)
            base = json.loads((root / "edit.json").read_text())
            silent = copy.deepcopy(base)
            silent["cuts"] = [{"asset": "reveal", "in": 0, "out": 30}]
            accented = copy.deepcopy(silent)
            accented["fx"] = [
                {"preset": "frame", "at": 5, "frames": 7, "amount": 100},
                {"preset": "impact", "at": 5, "frames": 7, "amount": 25},
                {"preset": "duck", "at": 4, "frames": 6, "amount": 90},
                {"preset": "pixel_punch", "at": 13, "frames": 4, "amount": 80},
                {"preset": "motion_trail", "at": 17, "frames": 3, "amount": 65},
                {"preset": "metal_tick", "at": 21, "frames": 7, "amount": 10},
            ]
            clips = [{"edit": silent}, {"prompt": "Accent the reveal", "edit": accented}]
            for count, drafts in ((1, clips), (2, [clips[0], clips[0]])):
                with self.assertRaises(ValueError):
                    render_batch(root, count, "Two views", drafts, "rejected")
                self.assertFalse((root / "rejected").exists())

            messages = [
                {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                {"method": "notifications/initialized"},
                {"id": 2, "method": "tools/list"},
                {"id": 3, "method": "tools/call", "params": {
                    "name": "render_clip_batch", "arguments": {
                        "count": 2, "brief": "Two views", "clips": clips, "output": "review"
                    }
                }},
            ]
            process = subprocess.run(
                [sys.executable, str(CORE / "tooling/portable_edit_mcp.py"), "--root", str(root)],
                text=True, capture_output=True, check=True, timeout=40,
                input="".join(json.dumps({"jsonrpc": "2.0", **message}) + "\n"
                              for message in messages),
            )
            _, discovery, batch = map(json.loads, process.stdout.splitlines())
            self.assertIn("render_clip_batch", [tool["name"] for tool in discovery["result"]["tools"]])
            receipt = json.loads(batch["result"]["content"][0]["text"])
            for entry in receipt["clips"]:
                timeline = ET.parse(root / "review" / entry["timeline"])
                self.assertEqual(timeline.find(".//asset-clip").get("offset"), "0s")
            self.assertEqual([item["prompt"] for item in receipt["clips"]],
                             ["Two views", "Accent the reveal"])
            self.assertEqual(receipt["clips"][1]["preview_fx_omitted_from_timeline"], 6)
            paths = [root / "review" / item["preview"] for item in receipt["clips"]]
            for path in paths:
                frames = subprocess.check_output([
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(path),
                ], text=True)
                self.assertEqual(int(frames), 30)
            decoded = [subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(path), "-vn", "-f", "s16le", "-",
            ]) for path in paths]
            self.assertFalse(any(decoded[0]))
            self.assertTrue(any(decoded[1]))

            def frame(path, time):
                return subprocess.check_output([
                    "ffmpeg", "-v", "error", "-ss", time, "-i", str(path),
                    "-frames:v", "1", "-vf", "crop=8:8:0:0",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ])
            active = frame(paths[1], "0.2")
            inactive = frame(paths[1], "0.7")
            self.assertGreater(sum(active) / len(active), 80)
            self.assertLess(sum(inactive) / len(inactive), 5)
