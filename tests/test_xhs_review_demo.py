import json
import tempfile
import unittest
from pathlib import Path

import news_demo
import news_script_demo
import xhs_review_demo
from tests.test_news_script_demo import make_script_event


class XHSReviewDemoTests(unittest.TestCase):
    def build_sample_script(self) -> dict:
        first = make_script_event(
            "xr001",
            "美国批准台湾导弹方案",
            "美国批准台湾导弹方案，相关讨论继续推进。",
            category="military",
            rank_score=95,
            heat_score=43,
            relevance_score=40,
        )
        second = make_script_event(
            "xr002",
            "以色列发动新一轮打击",
            "以色列发动新一轮打击，相关行动仍在继续。",
            category="military",
            rank_score=92,
            heat_score=42,
            relevance_score=39,
        )
        return news_script_demo.build_script([first, second], news_demo.DEFAULT_TOPICS, script_limit=2, mode="written")

    def test_load_written_draft_package_accepts_payload_handoff_and_bundle_directory(self):
        script = self.build_sample_script()
        rendered_text = news_script_demo.render_script_text(script)
        expected_package = script["downstream_handoff"]["branches"]["xiaohongshu_written_draft"]["package"]

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            payload_path = root / "payload.json"
            handoff_path = root / "downstream_handoff.json"
            payload_path.write_text(json.dumps(script, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            handoff_path.write_text(json.dumps(script["downstream_handoff"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            news_script_demo.write_script_artifacts(root / "bundle", script, rendered_text)

            package_from_payload, payload_source = xhs_review_demo.load_written_draft_package(payload_path)
            package_from_handoff, handoff_source = xhs_review_demo.load_written_draft_package(handoff_path)
            package_from_bundle, bundle_source = xhs_review_demo.load_written_draft_package(root / "bundle")

        self.assertEqual(package_from_payload, expected_package)
        self.assertEqual(package_from_handoff, expected_package)
        self.assertEqual(package_from_bundle, expected_package)
        self.assertEqual(payload_source.name, "payload.json")
        self.assertEqual(handoff_source.name, "downstream_handoff.json")
        self.assertEqual(bundle_source.name, "xiaohongshu_written_draft.json")

    def test_build_review_report_surfaces_title_and_section_notes(self):
        package = {
            "schema_version": "written-draft/v1",
            "title": "这是一个明显偏长而且需要人工复核的标题版本",
            "title_options": [
                "这是一个明显偏长而且需要人工复核的标题版本",
                "短一点的版本",
            ],
            "intro": "先放一个 review 用草稿。",
            "opening_template": "今天先看这一条。",
            "interaction_prompt": "可以先挑标题，再补正文。",
            "hashtags": ["#热点"],
            "body_sections": [
                {
                    "event_id": "xr001",
                    "downstream_key": "event-1",
                    "section_title": "1. 示例事件",
                    "hook": "一句话起笔。",
                    "angle_line": "一句话起笔。",
                    "support_line": "补两条信息。",
                    "follow_line": "继续看后续。",
                    "body": "一句话起笔。补两条信息。继续看后续。",
                    "references": [],
                }
            ],
            "closing": "收一下。",
            "source_note": "来源说明。",
            "references": [],
            "meta": {"language": "zh-CN", "topics": ["military"], "section_count": 1, "target_platforms": ["xiaohongshu"]},
        }

        review = xhs_review_demo.build_review_report(package, "/tmp/sample.json", soft_title_limit=12)

        self.assertEqual(review["review_status"], "needs_attention")
        self.assertTrue(any("标题偏长" in item["message"] for item in review["warnings"]))
        self.assertTrue(any("标题候选有重复" in item["message"] for item in review["warnings"]))
        self.assertTrue(any("行文有重复" in item["message"] for item in review["warnings"]))
        self.assertTrue(any("没有挂参考链接" in item["message"] for item in review["warnings"]))
        self.assertIn("今天先看这一条。", review["draft_blocks"]["full_draft_text"])

    def test_write_review_artifacts_outputs_html_markdown_text_and_manifest(self):
        script = self.build_sample_script()
        package = script["downstream_handoff"]["branches"]["xiaohongshu_written_draft"]["package"]
        review = xhs_review_demo.build_review_report(package, "/tmp/bundle/branches/xiaohongshu_written_draft.json")

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            manifest = xhs_review_demo.write_review_artifacts(root, review)

            review_json = json.loads((root / manifest["files"]["review_json"]).read_text(encoding="utf-8"))
            review_md = (root / manifest["files"]["review_md"]).read_text(encoding="utf-8")
            review_txt = (root / manifest["files"]["review_txt"]).read_text(encoding="utf-8")
            review_html = (root / manifest["files"]["index_html"]).read_text(encoding="utf-8")

        self.assertEqual(manifest["schema_version"], xhs_review_demo.REVIEW_SCHEMA_VERSION)
        self.assertEqual(review_json["summary"]["title"], package["title"])
        self.assertIn("# 小红书 written-draft review", review_md)
        self.assertIn("小红书 written-draft review", review_txt)
        self.assertIn("<title>XHS Written Draft Review</title>", review_html)
        self.assertIn(package["title"], review_html)


if __name__ == "__main__":
    unittest.main()
