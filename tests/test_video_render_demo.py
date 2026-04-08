import json
import tempfile
import unittest
from pathlib import Path

import news_demo
import news_script_demo
import video_render_demo
from tests.test_news_script_demo import make_script_event


class VideoRenderDemoTests(unittest.TestCase):
    def build_sample_script(self) -> dict:
        event = make_script_event(
            "vr001",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎会谈开启后，峰会准备继续推进。",
            category="geopolitics",
            rank_score=94,
            heat_score=44,
            relevance_score=41,
        )
        return news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")

    def test_load_video_script_package_accepts_payload_handoff_and_bundle_directory(self):
        script = self.build_sample_script()
        rendered_text = news_script_demo.render_script_text(script)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            payload_path = root / "payload.json"
            handoff_path = root / "downstream_handoff.json"
            payload_path.write_text(json.dumps(script, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            handoff_path.write_text(json.dumps(script["downstream_handoff"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            news_script_demo.write_script_artifacts(root / "bundle", script, rendered_text)

            package_from_payload, payload_source = video_render_demo.load_video_script_package(payload_path)
            package_from_handoff, handoff_source = video_render_demo.load_video_script_package(handoff_path)
            package_from_bundle, bundle_source = video_render_demo.load_video_script_package(root / "bundle")

        self.assertEqual(package_from_payload, script["video_script"])
        self.assertEqual(package_from_handoff, script["video_script"])
        self.assertEqual(package_from_bundle, script["video_script"])
        self.assertEqual(payload_source.name, "payload.json")
        self.assertEqual(handoff_source.name, "downstream_handoff.json")
        self.assertEqual(bundle_source.name, "video_script.json")

    def test_build_render_plan_flattens_beats_and_uses_platform_timing_overrides(self):
        script = self.build_sample_script()
        video_script = script["video_script"]

        base_plan = video_render_demo.build_render_plan(video_script, platform="base")
        bilibili_plan = video_render_demo.build_render_plan(video_script, platform="bilibili")

        self.assertEqual(base_plan["clip_count"], 7)
        self.assertEqual(base_plan["expected_duration_sec"], video_script["timing"]["estimated_duration_sec"])
        self.assertEqual(base_plan["clips"][0]["beat_id"], "opening-hook")
        self.assertEqual(base_plan["clips"][-1]["beat_id"], "closing-sources")
        self.assertEqual(base_plan["clips"][2]["segment_id"], "event-1")
        self.assertIn("巴黎美中贸易谈判为峰会铺路", base_plan["clips"][2]["title_text"])
        self.assertIn("片段 1/7", base_plan["clips"][0]["header_text"])
        self.assertLess(
            bilibili_plan["clips"][0]["duration_sec"],
            base_plan["clips"][0]["duration_sec"],
        )
        self.assertLess(
            bilibili_plan["expected_duration_sec"],
            base_plan["expected_duration_sec"],
        )

    def test_wrap_display_text_clips_extra_lines_cleanly(self):
        wrapped = video_render_demo.wrap_display_text(
            "第一行很长需要换行，第二行也很长需要换行，第三行还会继续，第四行应该被裁掉。",
            8,
            max_lines=3,
        )

        self.assertEqual(len(wrapped.splitlines()), 3)
        self.assertTrue(wrapped.endswith("…"))


if __name__ == "__main__":
    unittest.main()
