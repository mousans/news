import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import news_script_demo

from tests.test_news_demo import FEED_XML
import news_demo



def make_script_event(
    event_id: str,
    title: str,
    summary: str,
    *,
    category: str = "military",
    rank_score: int = 80,
    heat_score: int = 40,
    relevance_score: int = 38,
) -> dict:
    return {
        "event_id": event_id,
        "event_title": title,
        "event_title_zh": title,
        "representative_title": title,
        "representative_title_zh": title,
        "summary_material": summary,
        "summary_material_zh": summary,
        "category": category,
        "heat_score": heat_score,
        "relevance_score": relevance_score,
        "rank_score": rank_score,
        "member_count": 2,
        "source_count": 2,
        "sources": ["路透社", "美联社"],
        "members": [
            {"title": title, "summary": summary, "source": "路透社", "url": f"https://example.com/{event_id}/a"},
            {"title": title, "summary": summary, "source": "美联社", "url": f"https://example.com/{event_id}/b"},
        ],
        "event_card": {
            "what_happened": summary,
            "what_happened_zh": summary,
            "summary": summary,
            "summary_zh": summary,
            "primary_sources": [
                {"source": "路透社", "title": title, "url": f"https://example.com/{event_id}/a"},
                {"source": "美联社", "title": title, "url": f"https://example.com/{event_id}/b"},
            ],
            "raw_members": [
                {"source": "路透社", "title": title, "url": f"https://example.com/{event_id}/a"},
                {"source": "美联社", "title": title, "url": f"https://example.com/{event_id}/b"},
            ],
        },
    }


class NewsScriptDemoTests(unittest.TestCase):
    def fake_fetch(self, url: str) -> str:
        if url in {feed for urls in news_demo.FEEDS.values() for feed in urls}:
            return FEED_XML
        raise AssertionError(f"unexpected url: {url}")

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_build_spoken_script_from_current_events(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        events = news_demo.collect()
        script = news_script_demo.build_script(events, news_demo.DEFAULT_TOPICS, script_limit=3, mode="spoken")

        self.assertEqual(script["mode"], "spoken")
        self.assertIn("script_title", script)
        self.assertIn("hook", script)
        self.assertIn("opening", script)
        self.assertIn("main_sections", script)
        self.assertIn("closing", script)
        self.assertIn("source_note", script)
        self.assertIn("references", script)
        self.assertEqual(len(script["main_sections"]), 2)
        self.assertTrue(all("narration" in section for section in script["main_sections"]))
        self.assertTrue(all(section["section_title"].startswith("第") for section in script["main_sections"]))
        self.assertTrue(script["script_title"].startswith("口播热点速览"))
        self.assertIn("台湾导弹方案", script["script_title"])
        self.assertNotIn("在……", script["script_title"])
        self.assertIn("口播来源说明：", script["source_note"])
        self.assertIn("另一条", script["hook"])
        self.assertNotIn("另外还有", script["hook"])
        self.assertTrue(script["main_sections"][0]["narration"].startswith("第一条先看"))
        self.assertTrue(script["main_sections"][1]["narration"].startswith("另一条再看"))
        self.assertIn("这轮先讲到这里", script["closing"])
        self.assertEqual(script["meta"]["language"], "zh-CN")
        self.assertEqual(script["meta"]["mode"], "spoken")
        self.assertEqual(script["meta"]["target_platforms"], ["bilibili", "youtube"])
        for key in ("script_title", "hook", "opening", "closing", "source_note"):
            self.assertNotRegex(script[key], r"[A-Za-z]")
        for section in script["main_sections"]:
            self.assertNotRegex(section["section_title"], r"[A-Za-z]")
            self.assertNotRegex(section["angle"], r"[A-Za-z]")
            self.assertNotRegex(section["narration"], r"[A-Za-z]")
            self.assertNotIn("在……", section["section_title"])
            self.assertNotIn("在……", section["angle"])

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_build_written_script_from_current_events(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        events = news_demo.collect()
        script = news_script_demo.build_script(events, news_demo.DEFAULT_TOPICS, script_limit=2, mode="written")

        self.assertEqual(script["mode"], "written")
        self.assertIn("title", script)
        self.assertIn("title_options", script)
        self.assertIn("intro", script)
        self.assertIn("opening_template", script)
        self.assertIn("interaction_prompt", script)
        self.assertIn("hashtags", script)
        self.assertIn("body_sections", script)
        self.assertIn("closing", script)
        self.assertIn("source_note", script)
        self.assertIn("references", script)
        self.assertEqual(len(script["body_sections"]), 2)
        self.assertEqual(len(script["title_options"]), 3)
        self.assertTrue(all(option for option in script["title_options"]))
        self.assertTrue(all(tag.startswith("#") for tag in script["hashtags"]))
        self.assertTrue(all("hook" in section and "body" in section and "support_line" in section for section in script["body_sections"]))
        self.assertTrue(all(re.match(r"\d+\. ", section["section_title"]) for section in script["body_sections"]))
        self.assertIn("热点", script["title"])
        self.assertIn("台湾导弹方案", script["title"])
        self.assertNotIn("在……", script["title"])
        self.assertIn("来源说明：", script["source_note"])
        self.assertTrue(script["intro"].startswith("先放一版可直接改成小红书正文的热点草稿："))
        self.assertIn("先抛结论", script["intro"])
        self.assertIn("今天先看", script["opening_template"])
        self.assertIn("继续扩写", script["interaction_prompt"])
        self.assertEqual(script["meta"]["language"], "zh-CN")
        self.assertEqual(script["meta"]["mode"], "written")
        self.assertEqual(script["meta"]["target_platforms"], ["xiaohongshu"])
        for key in ("title", "intro", "opening_template", "interaction_prompt", "closing", "source_note"):
            self.assertNotRegex(script[key], r"[A-Za-z]")
        for section in script["body_sections"]:
            self.assertNotRegex(section["section_title"], r"[A-Za-z]")
            self.assertNotRegex(section["intro"], r"[A-Za-z]")
            self.assertNotRegex(section["hook"], r"[A-Za-z]")
            self.assertNotRegex(section["body"], r"[A-Za-z]")
            self.assertNotIn("在……", section["section_title"])
            self.assertNotIn("在……", section["hook"])

    def test_spoken_script_uses_more_narrative_hook_and_transition_rhythm(self):
        first = make_script_event(
            "s001",
            "美国批准台湾导弹方案",
            "美国批准台湾导弹方案，相关讨论继续推进。",
            rank_score=95,
            heat_score=43,
            relevance_score=40,
        )
        second = make_script_event(
            "s002",
            "以色列发动新一轮打击",
            "以色列发动新一轮打击，相关行动仍在继续。",
            rank_score=92,
            heat_score=42,
            relevance_score=39,
        )

        script = news_script_demo.build_script([first, second], news_demo.DEFAULT_TOPICS, script_limit=2, mode="spoken")

        self.assertEqual(script["hook"], "今天先看美国批准台湾导弹方案，另一条也得盯住：以色列发动新一轮打击。")
        self.assertEqual(script["main_sections"][0]["narration"], "第一条先看美国批准台湾导弹方案。这条目前聚合2条相近报道，路透社、美联社都在跟，热度43，相关性40。")
        self.assertEqual(script["main_sections"][1]["narration"], "另一条再看以色列发动新一轮打击。这条目前聚合2条相近报道，路透社、美联社都在跟，热度42，相关性39。")
        self.assertEqual(script["closing"], "这轮先讲到这里，共梳理了2条重点事件。后面如果还有明显新进展，就直接接着补下一版。")

    def test_spoken_script_exposes_video_script_intermediate_structure(self):
        event = make_script_event(
            "v001",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎会谈开启后，峰会准备继续推进。",
            category="geopolitics",
            rank_score=94,
            heat_score=44,
            relevance_score=41,
        )

        script = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        video_script = script["video_script"]
        opening_segment = video_script["opening_segment"]
        story_segment = video_script["story_segments"][0]
        closing_segment = video_script["closing_segment"]

        self.assertEqual(video_script["schema_version"], news_script_demo.VIDEO_SCRIPT_SCHEMA_VERSION)
        self.assertEqual(video_script["assembly_order"], ["opening", "event-1", "closing"])
        self.assertEqual(video_script["target_platforms"], ["bilibili", "youtube"])
        self.assertEqual(video_script["timing"], {"estimated_duration_sec": 60.5, "story_count": 1, "subtitle_group_count": 19})
        self.assertEqual(opening_segment["beats"][0]["voiceover"], script["hook"])
        self.assertEqual(opening_segment["beats"][1]["voiceover"], script["opening"])
        self.assertEqual(opening_segment["timing"], {"estimated_duration_sec": 22.0, "subtitle_group_count": 8, "pace_hint": "extended"})
        self.assertEqual(story_segment["segment_id"], "event-1")
        self.assertEqual(story_segment["event_id"], "v001")
        self.assertEqual(story_segment["segment_type"], "story")
        self.assertEqual(story_segment["headline"], "巴黎美中贸易谈判为峰会铺路")
        self.assertEqual(story_segment["category"], "geopolitics")
        self.assertIn("峰会准备继续推进", story_segment["editorial_focus"])
        self.assertEqual([beat["role"] for beat in story_segment["beats"]], ["headline", "detail", "proof"])
        self.assertEqual(story_segment["timing"], {"estimated_duration_sec": 19.1, "subtitle_group_count": 5, "pace_hint": "extended"})
        self.assertEqual(story_segment["beats"][0]["voiceover"], "这一条先看巴黎美中贸易谈判为峰会铺路。")
        self.assertEqual(story_segment["beats"][0]["timing"], {"estimated_duration_sec": 6.5, "pace_hint": "extended", "max_subtitle_chars_per_group": 14})
        self.assertEqual(story_segment["beats"][0]["subtitle_groups"], [
            {"group_id": "headline-sub-1", "text": "这一条先看巴黎美中贸易谈判为", "char_count": 14, "estimated_duration_sec": 4.4},
            {"group_id": "headline-sub-2", "text": "峰会铺路", "char_count": 4, "estimated_duration_sec": 1.3},
        ])
        self.assertEqual(story_segment["beats"][1]["voiceover"], "")
        self.assertEqual(story_segment["beats"][1]["timing"], {"estimated_duration_sec": 2.1, "pace_hint": "fast", "max_subtitle_chars_per_group": 16})
        self.assertEqual(story_segment["beats"][1]["subtitle_groups"], [])
        self.assertIn("巴黎会谈开启后，峰会准备继续推进", story_segment["beats"][1]["on_screen_text"])
        self.assertIn("来源：路透社、美联社", story_segment["beats"][2]["on_screen_text"])
        self.assertTrue(story_segment["beats"][2]["shot_hint"])
        self.assertEqual(story_segment["beats"][2]["timing"], {"estimated_duration_sec": 10.5, "pace_hint": "extended", "max_subtitle_chars_per_group": 16})
        self.assertEqual(story_segment["subtitle_pacing"], [
            {
                "beat_id": "event-1-headline",
                "role": "headline",
                "groups": [
                    {"group_id": "headline-sub-1", "text": "这一条先看巴黎美中贸易谈判为", "char_count": 14, "estimated_duration_sec": 4.4},
                    {"group_id": "headline-sub-2", "text": "峰会铺路", "char_count": 4, "estimated_duration_sec": 1.3},
                ],
            },
            {
                "beat_id": "event-1-proof",
                "role": "proof",
                "groups": [
                    {"group_id": "proof-sub-1", "text": "这条目前聚合2条相近报道", "char_count": 12, "estimated_duration_sec": 3.6},
                    {"group_id": "proof-sub-2", "text": "路透社、美联社都在跟，热度44", "char_count": 15, "estimated_duration_sec": 4.5},
                    {"group_id": "proof-sub-3", "text": "相关性41", "char_count": 5, "estimated_duration_sec": 1.6},
                ],
            },
        ])
        self.assertEqual(script["main_sections"][0]["video_segment"], story_segment)
        self.assertEqual(script["main_sections"][0]["narration"], "".join(beat["voiceover"] for beat in story_segment["beats"]))
        self.assertEqual(closing_segment["beats"][0]["voiceover"], script["closing"])
        self.assertEqual(closing_segment["beats"][1]["voiceover"], script["source_note"])
        self.assertEqual(closing_segment["timing"], {"estimated_duration_sec": 19.4, "subtitle_group_count": 6, "pace_hint": "extended"})

    def test_video_script_platform_pacing_profiles_stay_stable_for_bilibili_and_youtube(self):
        event = make_script_event(
            "vp001",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎会谈开启后，峰会准备继续推进。",
            category="geopolitics",
            rank_score=94,
            heat_score=44,
            relevance_score=41,
        )

        script = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        video_script = script["video_script"]
        handoff_video_script = script["downstream_handoff"]["branches"]["video_script"]["package"]
        bilibili_outline = video_script["platform_pacing"]["bilibili"]
        youtube_outline = video_script["platform_pacing"]["youtube"]
        bilibili_story = video_script["story_segments"][0]["platform_pacing"]["bilibili"]
        youtube_story = video_script["story_segments"][0]["platform_pacing"]["youtube"]

        self.assertEqual(set(video_script["platform_pacing"].keys()), {"bilibili", "youtube"})
        self.assertEqual(video_script["platform_pacing"], handoff_video_script["platform_pacing"])
        self.assertEqual(bilibili_outline["display_name"], "B站")
        self.assertEqual(youtube_outline["display_name"], "YouTube")
        self.assertEqual(bilibili_outline["segment_order"], ["opening", "event-1", "closing"])
        self.assertEqual(youtube_outline["segment_order"], ["opening", "event-1", "closing"])
        self.assertEqual(bilibili_outline["target_timing"], {"estimated_duration_sec": 55.4, "story_count": 1, "subtitle_group_count": 20})
        self.assertEqual(youtube_outline["target_timing"], {"estimated_duration_sec": 64.6, "story_count": 1, "subtitle_group_count": 17})
        self.assertEqual(bilibili_outline["segment_refs"][1], {
            "segment_id": "event-1",
            "segment_type": "story",
            "pace_bias": "punchy",
            "target_timing": {"estimated_duration_sec": 18.0, "subtitle_group_count": 5, "pace_hint": "extended"},
        })
        self.assertEqual(youtube_outline["segment_refs"][1], {
            "segment_id": "event-1",
            "segment_type": "story",
            "pace_bias": "explanatory",
            "target_timing": {"estimated_duration_sec": 20.5, "subtitle_group_count": 5, "pace_hint": "extended"},
        })
        self.assertEqual(bilibili_story["segment_strategy"], "事件段信息点前置，证据位短停留。")
        self.assertEqual(youtube_story["segment_strategy"], "信息点保持清楚，细节和证据位可多停一拍。")
        self.assertEqual(bilibili_story["target_timing"], {"estimated_duration_sec": 18.0, "subtitle_group_count": 5, "pace_hint": "extended"})
        self.assertEqual(youtube_story["target_timing"], {"estimated_duration_sec": 20.5, "subtitle_group_count": 5, "pace_hint": "extended"})
        self.assertEqual(bilibili_story["beat_overrides"][0]["target_timing"], {"estimated_duration_sec": 6.1, "pace_hint": "extended"})
        self.assertEqual(youtube_story["beat_overrides"][0]["target_timing"], {"estimated_duration_sec": 6.6, "pace_hint": "extended"})
        self.assertEqual(bilibili_story["beat_overrides"][0]["subtitle_strategy"], {"max_chars_per_group": 12, "group_count": 2})
        self.assertEqual(youtube_story["beat_overrides"][0]["subtitle_strategy"], {"max_chars_per_group": 16, "group_count": 2})
        self.assertEqual(bilibili_story["beat_overrides"][2]["subtitle_strategy"], {"max_chars_per_group": 14, "group_count": 3})
        self.assertEqual(youtube_story["beat_overrides"][2]["subtitle_strategy"], {"max_chars_per_group": 18, "group_count": 3})
        self.assertLess(
            bilibili_story["beat_overrides"][0]["target_timing"]["estimated_duration_sec"],
            youtube_story["beat_overrides"][0]["target_timing"]["estimated_duration_sec"],
        )
        self.assertLess(
            bilibili_outline["target_timing"]["estimated_duration_sec"],
            youtube_outline["target_timing"]["estimated_duration_sec"],
        )

    def test_written_script_is_more_xiaohongshu_draft_template_like(self):
        first = make_script_event(
            "w001",
            "美国批准台湾导弹方案",
            "美国批准台湾导弹方案，相关讨论继续推进。",
            rank_score=95,
            heat_score=43,
            relevance_score=40,
        )
        second = make_script_event(
            "w002",
            "以色列发动新一轮打击",
            "以色列发动新一轮打击，相关行动仍在继续。",
            rank_score=92,
            heat_score=42,
            relevance_score=39,
        )

        script = news_script_demo.build_script([first, second], news_demo.DEFAULT_TOPICS, script_limit=2, mode="written")

        self.assertEqual(script["title"], "今晚热点先看美国批准台湾导弹方案等2条")
        self.assertEqual(script["title_options"], [
            "美国批准台湾导弹方案等2条，今晚先看",
            "美国批准台湾导弹方案等2条，先看重点",
            "美国批准台湾导弹方案等2条，先看主线",
        ])
        self.assertEqual(script["intro"], "先放一版可直接改成小红书正文的热点草稿：这一轮挑出2条，主线是美国批准台湾导弹方案、以色列发动新一轮打击。每条都按“先抛结论—再补细节—最后留关注点”的顺序排。")
        self.assertEqual(script["opening_template"], "今天先看美国批准台湾导弹方案、以色列发动新一轮打击，这几条里最值得先写的是前排那条。")
        self.assertEqual(script["interaction_prompt"], "如果继续扩写，可以先挑其中一条写成完整正文，再把其余几条压成列表收束。")
        self.assertEqual(script["hashtags"], ["#军事热点", "#国际局势", "#美国批准台湾导弹方案", "#今日热点", "#信息整理"])
        self.assertEqual(script["body_sections"][0]["intro"], "美国批准台湾导弹方案。")
        self.assertEqual(script["body_sections"][0]["hook"], "美国批准台湾导弹方案。")
        self.assertEqual(script["body_sections"][0]["angle_line"], "相关讨论继续推进。")
        self.assertEqual(script["body_sections"][0]["support_line"], "路透社、美联社均有跟进；热度43，相关性40。")
        self.assertEqual(script["body_sections"][0]["follow_line"], "后续可以继续盯新增动作、目标变化和回应表态。")
        self.assertEqual(script["body_sections"][0]["body"], "先抛一句：美国批准台湾导弹方案。再补一句：相关讨论继续推进。然后带信息：路透社、美联社均有跟进；热度43，相关性40。最后留个关注点：后续可以继续盯新增动作、目标变化和回应表态。")
        self.assertNotIn("当前事件聚合了", script["body_sections"][0]["body"])
        self.assertNotIn("代表性标题：", script["body_sections"][0]["body"])
        self.assertEqual(script["closing"], "这版先压到2条。发小红书时可以继续顺着“标题—一句话结论—补细节—留关注点”的节奏扩写；后续若有明显新进展，再直接续到这版里。")

    def test_written_title_options_stay_distinct_and_compact_when_lead_title_is_long(self):
        first = make_script_event(
            "wl001",
            "特朗普北约峰会聚焦美中议题与霍尔木兹海峡风险",
            "特朗普北约峰会聚焦美中议题，霍尔木兹海峡风险也被带进这轮讨论。",
            category="geopolitics",
            rank_score=95,
            heat_score=43,
            relevance_score=40,
        )
        second = make_script_event(
            "wl002",
            "以色列发动新一轮打击",
            "以色列发动新一轮打击，相关行动仍在继续。",
            rank_score=92,
            heat_score=42,
            relevance_score=39,
        )

        script = news_script_demo.build_script([first, second], news_demo.DEFAULT_TOPICS, script_limit=2, mode="written")
        combined_titles = [script["title"], *script["title_options"]]

        self.assertEqual(len(script["title_options"]), 3)
        self.assertEqual(len({news_script_demo.normalize_compare(text) for text in combined_titles}), len(combined_titles))
        self.assertTrue(all(len(text) <= 20 for text in combined_titles))

    def test_downstream_handoff_exposes_stable_written_and_video_packages_from_same_selection(self):
        first = make_script_event(
            "w001",
            "美国批准台湾导弹方案",
            "美国批准台湾导弹方案，相关讨论继续推进。",
            rank_score=95,
            heat_score=43,
            relevance_score=40,
        )
        second = make_script_event(
            "w002",
            "以色列发动新一轮打击",
            "以色列发动新一轮打击，相关行动仍在继续。",
            rank_score=92,
            heat_score=42,
            relevance_score=39,
        )

        spoken = news_script_demo.build_script([first, second], news_demo.DEFAULT_TOPICS, script_limit=2, mode="spoken")
        written = news_script_demo.build_script([first, second], news_demo.DEFAULT_TOPICS, script_limit=2, mode="written")
        spoken_handoff = spoken["downstream_handoff"]
        written_handoff = written["downstream_handoff"]

        self.assertEqual(spoken_handoff["schema_version"], news_script_demo.DOWNSTREAM_HANDOFF_SCHEMA_VERSION)
        self.assertEqual(written_handoff["schema_version"], news_script_demo.DOWNSTREAM_HANDOFF_SCHEMA_VERSION)
        self.assertEqual(spoken_handoff["primary_mode"], "spoken")
        self.assertEqual(written_handoff["primary_mode"], "written")
        self.assertEqual(spoken_handoff["branch_order"], ["xiaohongshu_written_draft", "video_script"])
        self.assertEqual(spoken_handoff["shared_context"], written_handoff["shared_context"])
        self.assertEqual(spoken_handoff["shared_context"]["event_ids"], ["w001", "w002"])
        self.assertEqual(spoken_handoff["shared_context"]["topics"], list(news_demo.DEFAULT_TOPICS))
        self.assertEqual(spoken_handoff["branches"]["video_script"]["package_schema_version"], news_script_demo.VIDEO_SCRIPT_SCHEMA_VERSION)
        self.assertEqual(spoken_handoff["branches"]["xiaohongshu_written_draft"]["package_schema_version"], news_script_demo.WRITTEN_DRAFT_SCHEMA_VERSION)
        self.assertEqual(spoken_handoff["branches"]["video_script"]["package"], spoken["video_script"])
        self.assertEqual(written_handoff["branches"]["video_script"]["package"], spoken["video_script"])
        self.assertEqual(spoken_handoff["branches"]["xiaohongshu_written_draft"]["package"]["title"], written["title"])
        self.assertEqual(spoken_handoff["branches"]["xiaohongshu_written_draft"]["package"]["body_sections"], written["body_sections"])
        self.assertEqual(spoken_handoff["branches"]["xiaohongshu_written_draft"]["package"], written_handoff["branches"]["xiaohongshu_written_draft"]["package"])
        self.assertEqual(spoken_handoff["event_bridge"], written_handoff["event_bridge"])
        self.assertEqual(spoken_handoff["event_bridge"][0], {
            "event_id": "w001",
            "event_key": "w001",
            "spoken_section": {
                "index": 0,
                "event_id": "w001",
                "downstream_key": "event-1",
                "section_title": "第1条｜美国批准台湾导弹方案",
            },
            "written_section": {
                "index": 0,
                "event_id": "w001",
                "downstream_key": "event-1",
                "section_title": "1. 美国批准台湾导弹方案",
            },
            "video_segment": {
                "index": 0,
                "event_id": "w001",
                "segment_id": "event-1",
                "headline": "美国批准台湾导弹方案",
            },
        })

    def test_polish_title_text_trims_context_clause_and_repairs_stitched_surface(self):
        self.assertEqual(
            news_script_demo.polish_title_text("美国批准新一轮导弹方案台湾在……背景下中国压力"),
            "美国批准台湾导弹方案",
        )
        self.assertEqual(
            news_script_demo.polish_title_text("议会选举投票内阁分裂"),
            "议会选举投票引发内阁分裂",
        )

    def test_pick_top_events_stops_padding_with_thin_low_rank_tail_event(self):
        strong_one = make_script_event(
            "c090",
            "美国批准台湾导弹方案",
            "美国批准台湾导弹方案，相关讨论继续推进。",
            rank_score=95,
            heat_score=43,
            relevance_score=40,
        )
        strong_two = make_script_event(
            "c091",
            "以色列发动新一轮打击",
            "以色列发动新一轮打击，相关行动仍在继续。",
            rank_score=92,
            heat_score=42,
            relevance_score=39,
        )
        weak_tail = make_script_event(
            "c092",
            "政府选举分歧扩大在……之后内阁分裂议会投票",
            "政府选举分歧扩大在……之后内阁分裂议会投票",
            rank_score=-1,
            heat_score=30,
            relevance_score=9,
        )
        weak_tail["member_count"] = 1
        weak_tail["source_count"] = 1
        weak_tail["members"] = [
            {"title": "议会选举投票内阁分裂", "summary": "政府选举分歧扩大在……之后内阁分裂议会投票", "source": "路透社", "url": "https://example.com/c092/a"},
        ]
        weak_tail["event_card"]["primary_sources"] = [
            {"source": "路透社", "title": "议会选举投票内阁分裂", "url": "https://example.com/c092/a"},
        ]
        weak_tail["event_card"]["raw_members"] = [
            {"source": "路透社", "title": "议会选举投票内阁分裂", "url": "https://example.com/c092/a"},
        ]

        selected = news_script_demo.pick_top_events([strong_one, strong_two, weak_tail], 3)

        self.assertEqual([event["event_id"] for event in selected], ["c090", "c091"])

    def test_pick_top_events_skips_near_duplicate_iran_strike_axis_when_diverse_option_exists(self):
        events = [
            make_script_event(
                "c001",
                "以色列对伊朗发动新一轮打击",
                "以色列对伊朗发动新一轮打击，相关行动仍在继续。",
                rank_score=96,
                heat_score=46,
                relevance_score=42,
            ),
            make_script_event(
                "c002",
                "以色列对伊朗持续打击",
                "以色列对伊朗持续打击，第三天仍有新进展。",
                rank_score=93,
                heat_score=45,
                relevance_score=41,
            ),
            make_script_event(
                "c003",
                "欧盟制裁方案在峰会上遇阻",
                "欧盟制裁方案在峰会上遇阻，成员国仍在协调。",
                category="geopolitics",
                rank_score=88,
                heat_score=40,
                relevance_score=38,
            ),
        ]

        selected = news_script_demo.pick_top_events(events, 2)

        self.assertEqual(sum("以色列对伊朗" in event["event_title"] for event in events[:2]), 2)
        self.assertEqual(sum("以色列对伊朗" in event["event_title"] for event in selected), 1)
        self.assertIn("欧盟", selected[1]["event_title"])

    def test_pick_top_events_keeps_distinct_same_axis_updates_when_details_meaningfully_differ(self):
        events = [
            make_script_event(
                "c101",
                "以色列打击伊朗核设施",
                "以色列打击伊朗核设施，相关迹象持续发酵。",
                rank_score=96,
                heat_score=46,
                relevance_score=42,
            ),
            make_script_event(
                "c102",
                "以色列打击伊朗指挥中心",
                "以色列打击伊朗指挥中心，军方继续评估影响。",
                rank_score=94,
                heat_score=45,
                relevance_score=41,
            ),
            make_script_event(
                "c103",
                "欧盟制裁方案在峰会上遇阻",
                "欧盟制裁方案在峰会上遇阻，成员国仍在协调。",
                category="geopolitics",
                rank_score=88,
                heat_score=40,
                relevance_score=38,
            ),
        ]

        selected = news_script_demo.pick_top_events(events, 2)

        self.assertEqual(sum("以色列" in event["event_title"] for event in selected), 2)
        self.assertTrue(any("核设施" in event["event_title"] for event in selected))
        self.assertTrue(any("指挥中心" in event["event_title"] for event in selected))

    def test_pick_top_events_demotes_numeric_fragmentary_live_feed_military_titles(self):
        dirty_live = make_script_event(
            "c150",
            "31打击。以色列",
            "乌克兰打击",
            rank_score=126,
            heat_score=52,
            relevance_score=49,
        )
        dirty_live["representative_title"] = "17美国以色列打击"
        dirty_live["representative_title_zh"] = "17美国以色列打击"
        dirty_live["had_numeric_fragmentary_military_surface"] = True
        dirty_live["members"] = [
            {"title": "31打击。以色列", "summary": "乌克兰打击", "source": "半岛电视台", "url": "https://example.com/c150/a"},
            {"title": "17美国以色列打击", "summary": "17美国-以色列打击", "source": "路透社", "url": "https://example.com/c150/b"},
            {"title": "打击", "summary": "打击", "source": "英国广播公司", "url": "https://example.com/c150/c"},
        ]
        dirty_live["event_card"]["what_happened"] = "乌克兰打击"
        dirty_live["event_card"]["what_happened_zh"] = "乌克兰打击"
        dirty_live["event_card"]["summary"] = "乌克兰打击"
        dirty_live["event_card"]["summary_zh"] = "乌克兰打击"
        dirty_live["event_card"]["primary_sources"] = [
            {"source": "半岛电视台", "title": "31打击。以色列", "url": "https://example.com/c150/a"},
            {"source": "路透社", "title": "17美国以色列打击", "url": "https://example.com/c150/b"},
        ]
        dirty_live["event_card"]["raw_members"] = [
            {"source": "半岛电视台", "title": "31打击。以色列", "url": "https://example.com/c150/a"},
            {"source": "路透社", "title": "17美国以色列打击", "url": "https://example.com/c150/b"},
        ]

        clean_strike = make_script_event(
            "c151",
            "以色列对伊朗发动新一轮打击",
            "以色列对伊朗发动新一轮打击，相关行动仍在继续。",
            rank_score=96,
            heat_score=46,
            relevance_score=42,
        )
        clean_geo = make_script_event(
            "c152",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎美中贸易谈判为峰会铺路，峰会准备继续推进。",
            category="geopolitics",
            rank_score=90,
            heat_score=43,
            relevance_score=39,
        )

        selected = news_script_demo.pick_top_events([dirty_live, clean_strike, clean_geo], 2)
        selected_ids = [event["event_id"] for event in selected]
        dirty_surface = news_script_demo.selection_surface_title(dirty_live)

        self.assertEqual(set(selected_ids), {"c151", "c152"})
        self.assertNotIn(dirty_surface, {"31打击。以色列", "17美国以色列打击"})
        self.assertFalse(news_demo._is_numeric_fragmentary_military_surface(dirty_surface))

    def test_pick_top_events_demotes_dirty_repeated_surface_titles_when_cleaner_options_exist(self):
        dirty = make_script_event(
            "c191",
            "美国1新一轮新一轮",
            "相关事件出现新进展",
            rank_score=118,
            heat_score=41,
            relevance_score=86,
        )
        dirty["member_count"] = 60
        dirty["source_count"] = 48
        dirty["sources"] = ["英国广播公司", "美国有线电视新闻网"]
        dirty["members"] = [
            {"title": "美国1新一轮新一轮", "summary": "相关事件出现新进展", "source": "英国广播公司", "url": "https://example.com/c191/a"},
            {"title": "美国1新一轮新一轮", "summary": "相关事件出现新进展", "source": "美国有线电视新闻网", "url": "https://example.com/c191/b"},
        ]
        dirty["event_card"]["what_happened"] = "相关事件出现新进展"
        dirty["event_card"]["what_happened_zh"] = "相关事件出现新进展"
        dirty["event_card"]["summary"] = "相关事件出现新进展"
        dirty["event_card"]["summary_zh"] = "相关事件出现新进展"
        dirty["event_card"]["primary_sources"] = [
            {"source": "英国广播公司", "title": "美国1新一轮新一轮", "url": "https://example.com/c191/a"},
            {"source": "美国有线电视新闻网", "title": "美国1新一轮新一轮", "url": "https://example.com/c191/b"},
        ]
        dirty["event_card"]["raw_members"] = [
            {"source": "英国广播公司", "title": "美国1新一轮新一轮", "url": "https://example.com/c191/a"},
            {"source": "美国有线电视新闻网", "title": "美国1新一轮新一轮", "url": "https://example.com/c191/b"},
        ]

        clean_strike = make_script_event(
            "c192",
            "美国发动新一轮打击",
            "美国发动新一轮打击，相关行动仍在继续。",
            rank_score=96,
            heat_score=41,
            relevance_score=80,
        )
        clean_strike["member_count"] = 15
        clean_strike["source_count"] = 7
        clean_strike["sources"] = ["英国广播公司"]
        clean_strike["members"] = [
            {"title": "美国发动新一轮打击", "summary": "美国发动新一轮打击，相关行动仍在继续。", "source": "英国广播公司", "url": "https://example.com/c192/a"},
        ]
        clean_strike["event_card"]["primary_sources"] = [
            {"source": "英国广播公司", "title": "美国发动新一轮打击", "url": "https://example.com/c192/a"},
        ]
        clean_strike["event_card"]["raw_members"] = [
            {"source": "英国广播公司", "title": "美国发动新一轮打击", "url": "https://example.com/c192/a"},
        ]

        clean_geo = make_script_event(
            "c193",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎美中贸易谈判为峰会铺路，峰会准备继续推进。",
            category="geopolitics",
            rank_score=90,
            heat_score=43,
            relevance_score=39,
        )

        dirty_surface = news_script_demo.selection_surface_title(dirty)
        selected = news_script_demo.pick_top_events([dirty, clean_strike, clean_geo], 2)
        selected_ids = [event["event_id"] for event in selected]

        self.assertTrue(news_script_demo.looks_like_dirty_repeated_surface("美国1新一轮新一轮"))
        self.assertTrue(news_script_demo.is_low_signal_title(dirty_surface))
        self.assertNotEqual(dirty_surface, "美国1新一轮新一轮")
        self.assertEqual(set(selected_ids), {"c192", "c193"})

    def test_fragmentary_event_surface_detection_marks_incomplete_approval_phrase(self):
        self.assertTrue(news_script_demo.looks_like_fragmentary_event_surface("已批准新一轮"))
        self.assertTrue(news_script_demo.is_fragmentary_line("已批准新一轮"))
        self.assertTrue(news_script_demo.is_low_signal_title("已批准新一轮"))
        self.assertLess(news_script_demo.title_quality_score("已批准新一轮"), 0)
        self.assertFalse(news_script_demo.looks_like_fragmentary_event_surface("美国批准对台新一轮导弹方案"))

    def test_selection_surface_title_prefers_complete_approval_title_over_fragmentary_surface(self):
        event = make_script_event(
            "c194a",
            "军事事件跟进",
            "相关事件出现新进展",
            rank_score=112,
            heat_score=45,
            relevance_score=84,
        )
        event["members"] = [
            {"title": "已批准新一轮", "summary": "已批准新一轮", "source": "美国消费者新闻与商业频道", "url": "https://example.com/c194a/a"},
            {"title": "美国批准对台新一轮导弹方案", "summary": "美国批准对台新一轮导弹方案，相关争议继续发酵。", "source": "路透社", "url": "https://example.com/c194a/b"},
        ]
        event["event_card"]["what_happened"] = "已批准新一轮"
        event["event_card"]["what_happened_zh"] = "已批准新一轮"
        event["event_card"]["summary"] = "美国批准对台新一轮导弹方案，相关争议继续发酵。"
        event["event_card"]["summary_zh"] = "美国批准对台新一轮导弹方案，相关争议继续发酵。"
        event["event_card"]["primary_sources"] = [
            {"source": "美国消费者新闻与商业频道", "title": "已批准新一轮", "url": "https://example.com/c194a/a"},
            {"source": "路透社", "title": "美国批准对台新一轮导弹方案", "url": "https://example.com/c194a/b"},
        ]
        event["event_card"]["raw_members"] = [
            {"source": "美国消费者新闻与商业频道", "title": "已批准新一轮", "url": "https://example.com/c194a/a"},
            {"source": "路透社", "title": "美国批准对台新一轮导弹方案", "url": "https://example.com/c194a/b"},
        ]

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertEqual(surface_title, "美国批准对台新一轮导弹方案")
        self.assertEqual(title, "美国批准对台新一轮导弹方案")
        self.assertEqual(representative_title, "美国批准对台新一轮导弹方案")
        self.assertIn("美国批准对台新一轮导弹方案", angle)
        self.assertNotIn("已批准新一轮", surface_title)
        self.assertNotIn("已批准新一轮", angle)

    def test_pick_top_events_demotes_fragmentary_approval_surface_cluster(self):
        fragmentary = make_script_event(
            "c194b",
            "军事事件跟进",
            "打击，200",
            rank_score=126,
            heat_score=40,
            relevance_score=86,
        )
        fragmentary["member_count"] = 71
        fragmentary["source_count"] = 52
        fragmentary["sources"] = ["美国消费者新闻与商业频道", "美联社"]
        fragmentary["members"] = [
            {"title": "已批准新一轮", "summary": "已批准新一轮", "source": "美国消费者新闻与商业频道", "url": "https://example.com/c194b/a"},
            {"title": "美国", "summary": "美国", "source": "美联社", "url": "https://example.com/c194b/b"},
            {"title": "打击200", "summary": "打击，200", "source": "耶路撒冷邮报", "url": "https://example.com/c194b/c"},
        ]
        fragmentary["event_card"]["what_happened"] = "打击，200"
        fragmentary["event_card"]["what_happened_zh"] = "打击，200"
        fragmentary["event_card"]["summary"] = "打击，200"
        fragmentary["event_card"]["summary_zh"] = "打击，200"
        fragmentary["event_card"]["primary_sources"] = [
            {"source": "美国消费者新闻与商业频道", "title": "已批准新一轮", "url": "https://example.com/c194b/a"},
            {"source": "美联社", "title": "美国", "url": "https://example.com/c194b/b"},
        ]
        fragmentary["event_card"]["raw_members"] = [
            {"source": "美国消费者新闻与商业频道", "title": "已批准新一轮", "url": "https://example.com/c194b/a"},
            {"source": "美联社", "title": "美国", "url": "https://example.com/c194b/b"},
            {"source": "耶路撒冷邮报", "title": "打击200", "url": "https://example.com/c194b/c"},
        ]

        clean_strike = make_script_event(
            "c194c",
            "以色列对伊朗发动新一轮打击",
            "以色列对伊朗发动新一轮打击，相关行动仍在继续。",
            rank_score=96,
            heat_score=46,
            relevance_score=42,
        )
        clean_geo = make_script_event(
            "c194d",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎美中贸易谈判为峰会铺路，峰会准备继续推进。",
            category="geopolitics",
            rank_score=90,
            heat_score=43,
            relevance_score=39,
        )

        selected = news_script_demo.pick_top_events([fragmentary, clean_strike, clean_geo], 2)
        selected_ids = [event["event_id"] for event in selected]
        fragmentary_surface = news_script_demo.selection_surface_title(fragmentary)

        self.assertEqual(fragmentary_surface, "军事事件跟进")
        self.assertEqual(set(selected_ids), {"c194c", "c194d"})
        self.assertNotIn("c194b", selected_ids)

    def test_selection_surface_title_and_event_angle_drop_numeric_qualifier_attack_fragment(self):
        event = make_script_event(
            "c194",
            "4新一轮。升级打击",
            "4新一轮。升级打击",
            rank_score=112,
            heat_score=45,
            relevance_score=84,
        )
        event["members"] = [
            {"title": "4新一轮。升级打击", "summary": "4新一轮。升级打击", "source": "Facebook", "url": "https://example.com/c194/a"},
            {"title": "以色列对伊朗发动新一轮打击", "summary": "以色列对伊朗发动新一轮打击，相关行动仍在继续。", "source": "路透社", "url": "https://example.com/c194/b"},
        ]
        event["event_card"]["what_happened"] = "4新一轮。升级打击"
        event["event_card"]["what_happened_zh"] = "4新一轮。升级打击"
        event["event_card"]["summary"] = "4新一轮。升级打击"
        event["event_card"]["summary_zh"] = "4新一轮。升级打击"
        event["event_card"]["primary_sources"] = [
            {"source": "Facebook", "title": "4新一轮。升级打击", "url": "https://example.com/c194/a"},
            {"source": "路透社", "title": "以色列对伊朗发动新一轮打击", "url": "https://example.com/c194/b"},
        ]
        event["event_card"]["raw_members"] = [
            {"source": "Facebook", "title": "4新一轮。升级打击", "url": "https://example.com/c194/a"},
            {"source": "路透社", "title": "以色列对伊朗发动新一轮打击", "url": "https://example.com/c194/b"},
        ]

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertTrue(news_script_demo.is_low_signal_title("4新一轮。升级打击"))
        self.assertEqual(surface_title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "以色列对伊朗发动新一轮打击")
        self.assertIn("以色列对伊朗发动新一轮打击", angle)
        self.assertNotIn("4新一轮。升级打击", surface_title)
        self.assertNotIn("4新一轮。升级打击", angle)

    def test_pick_top_events_demotes_generic_and_role_mixed_titles_when_cleaner_options_exist(self):
        generic = make_script_event(
            "c201",
            "军事事件跟进",
            "相关事件出现新进展",
            rank_score=120,
            heat_score=50,
            relevance_score=48,
        )
        generic["members"] = [{"title": "更多", "summary": "相关事件出现新进展", "source": "路透社", "url": "https://example.com/c201/a"}]
        generic["event_card"]["what_happened"] = "相关事件出现新进展"
        generic["event_card"]["what_happened_zh"] = "相关事件出现新进展"
        generic["event_card"]["summary"] = "相关事件出现新进展"
        generic["event_card"]["summary_zh"] = "相关事件出现新进展"
        generic["event_card"]["primary_sources"] = [{"source": "路透社", "title": "更多", "url": "https://example.com/c201/a"}]
        generic["event_card"]["raw_members"] = [{"source": "路透社", "title": "更多", "url": "https://example.com/c201/a"}]

        role_mixed = make_script_event(
            "c202",
            "发动打击以色列",
            "发动打击以色列",
            rank_score=118,
            heat_score=49,
            relevance_score=47,
        )
        role_mixed["members"] = [{"title": "发动打击以色列", "summary": "发动打击以色列", "source": "路透社", "url": "https://example.com/c202/a"}]
        role_mixed["event_card"]["what_happened"] = "发动打击以色列"
        role_mixed["event_card"]["what_happened_zh"] = "发动打击以色列"
        role_mixed["event_card"]["summary"] = "发动打击以色列"
        role_mixed["event_card"]["summary_zh"] = "发动打击以色列"
        role_mixed["event_card"]["primary_sources"] = [{"source": "路透社", "title": "发动打击以色列", "url": "https://example.com/c202/a"}]
        role_mixed["event_card"]["raw_members"] = [{"source": "路透社", "title": "发动打击以色列", "url": "https://example.com/c202/a"}]

        clean_strike = make_script_event(
            "c203",
            "以色列对伊朗发动新一轮打击",
            "以色列对伊朗发动新一轮打击，相关行动仍在继续。",
            rank_score=96,
            heat_score=46,
            relevance_score=42,
        )
        clean_flights = make_script_event(
            "c204",
            "中国恢复对台军事飞行",
            "中国恢复对台军事飞行，台海周边活动仍在持续。",
            rank_score=92,
            heat_score=44,
            relevance_score=40,
        )
        clean_geo = make_script_event(
            "c205",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎美中贸易谈判为峰会铺路，峰会准备继续推进。",
            category="geopolitics",
            rank_score=90,
            heat_score=43,
            relevance_score=39,
        )

        selected = news_script_demo.pick_top_events([generic, role_mixed, clean_strike, clean_flights, clean_geo], 3)
        selected_ids = [event["event_id"] for event in selected]
        selected_titles = [news_script_demo.selection_surface_title(event) for event in selected]

        self.assertEqual(set(selected_ids), {"c203", "c204", "c205"})
        self.assertEqual(set(selected_titles), {"以色列对伊朗发动新一轮打击", "中国恢复对台军事飞行", "巴黎美中贸易谈判为峰会铺路"})
        self.assertNotIn("军事事件跟进", selected_titles)
        self.assertNotIn("发动打击以色列", selected_titles)

    def test_build_section_avoids_title_source_smell_and_dup(self):
        event = {
            "event_title": "美国批准台湾导弹方案",
            "event_title_zh": "美国批准台湾导弹方案",
            "representative_title": "美国批准台湾导弹方案",
            "representative_title_zh": "美国批准台湾导弹方案",
            "summary_material": "美国在中国施压背景下批准面向台湾的导弹方案",
            "summary_material_zh": "美国在中国施压背景下批准面向台湾的导弹方案",
            "category": "military",
            "heat_score": 29,
            "relevance_score": 38,
            "member_count": 2,
            "source_count": 2,
            "sources": ["Yahoo News", "Reuters"],
            "event_card": {
                "what_happened": "美国在中国施压背景下批准面向台湾的导弹方案",
                "what_happened_zh": "美国在中国施压背景下批准面向台湾的导弹方案",
                "summary_zh": "美国在中国施压背景下批准面向台湾的导弹方案",
                "primary_sources": [{"source": "路透社", "url": "https://example.com/a"}],
            },
        }

        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertTrue(spoken["section_title"].startswith("第1条｜"))
        self.assertTrue(written["section_title"].startswith("1. "))
        self.assertNotRegex(spoken["section_title"], r"[A-Za-z]")
        self.assertNotRegex(spoken["angle"], r"[A-Za-z]")
        self.assertNotRegex(spoken["narration"], r"[A-Za-z]")
        self.assertIn("分类：军事", spoken["key_points"][1])
        self.assertIn("核心来源包括路透社", spoken["key_points"][2])
        self.assertEqual(written["intro"], "美国批准台湾导弹方案。")
        self.assertEqual(written["hook"], "美国批准台湾导弹方案。")
        self.assertEqual(written["angle_line"], "美国在中国施压背景下批准面向台湾的导弹方案。")
        self.assertIn("先抛一句：美国批准台湾导弹方案。", written["body"])
        self.assertIn("再补一句：美国在中国施压背景下批准面向台湾的导弹方案。", written["body"])
        self.assertIn("路透社", written["support_line"])
        self.assertIn("热度29，相关性38。", written["support_line"])
        self.assertIn("后续可以继续盯新增动作、目标变化和回应表态。", written["follow_line"])

    def test_title_fallback_rejects_symbol_fragment_and_numeric_garbage(self):
        event = {
            "event_title": "美国102.3",
            "event_title_zh": "美国102。3",
            "representative_title": "地缘政治事件跟进",
            "representative_title_zh": "地缘政治事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "geopolitics",
            "heat_score": 41,
            "relevance_score": 39,
            "member_count": 4,
            "source_count": 2,
            "sources": ["媒体来源", "Reuters"],
            "members": [
                {"title": "美中贸易谈判为峰会铺路", "summary": "特朗普称若霍尔木兹海峡问题无解，峰会可能推迟"},
                {"title": "特朗普称习特会或推迟", "summary": "巴黎谈判开启后，峰会前景再次成为焦点"},
            ],
            "event_card": {
                "what_happened": "***",
                "what_happened_zh": "***",
                "primary_sources": [{"source": "路透社", "title": "美中贸易谈判为峰会铺路", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "美中贸易谈判为峰会铺路", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "特朗普称习特会或推迟", "url": "https://example.com/b"},
                ],
            },
        }

        section = news_script_demo.build_section(event, 1, mode="spoken")
        script = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        written = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="written")

        self.assertIn("美中贸易谈判", section["section_title"])
        self.assertNotIn("事件跟进", section["section_title"])
        self.assertNotIn("102", section["section_title"])
        self.assertNotEqual(section["angle"], "***。")
        self.assertNotIn("102", section["angle"])
        self.assertIn("峰会", script["hook"])
        self.assertIn("美中贸易谈判", script["script_title"])
        self.assertNotIn("102", script["script_title"])
        self.assertIn("美中贸易谈判", written["title"])

    def test_build_event_angle_recovers_member_summary_when_titles_stay_generic(self):
        event = {
            "event_title": "军事事件跟进",
            "event_title_zh": "军事事件跟进",
            "representative_title": "军事事件跟进",
            "representative_title_zh": "军事事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 35,
            "relevance_score": 34,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "更多", "summary": "伊朗警告美国驱逐舰逼近霍尔木兹海峡"},
                {"title": "快讯", "summary": "霍尔木兹海峡海上对峙继续升级"},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")

        self.assertNotEqual(title, "军事事件跟进")
        self.assertIn("霍尔木兹海峡", title)
        self.assertIn("霍尔木兹海峡", representative_title)
        self.assertIn("霍尔木兹海峡", angle)
        self.assertIn("霍尔木兹海峡", spoken["section_title"])
        self.assertNotIn("事件跟进", spoken["section_title"])

    def test_build_event_angle_prefers_member_derived_military_phrase_before_generic_fallback(self):
        event = {
            "event_title": "军事事件跟进",
            "event_title_zh": "军事事件跟进",
            "representative_title": "军事事件跟进",
            "representative_title_zh": "军事事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 41,
            "relevance_score": 39,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "Israel military says launching new wave of strikes across Iran"},
                {"title": "快讯", "summary": "U.S., Israeli military strikes continue across Iran over the weekend"},
                {"title": "相关事件出现新进展", "summary": "Iran has fired hundreds of missiles and drones in retaliation"},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "相关事件出现新进展", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(angle, "以色列对伊朗发动新一轮打击。")
        self.assertIn("以色列对伊朗发动新一轮打击", spoken["section_title"])
        self.assertIn("以色列对伊朗发动新一轮打击", written["section_title"])
        self.assertNotIn("军事事件跟进", spoken["section_title"])
        self.assertNotIn("军事事件跟进", written["section_title"])


    def test_selection_surface_title_promotes_supported_targeted_military_upgrade(self):
        event = {
            "event_title": "以色列发动新一轮打击",
            "event_title_zh": "以色列发动新一轮打击",
            "representative_title": "以色列发动新一轮打击",
            "representative_title_zh": "以色列发动新一轮打击",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 41,
            "relevance_score": 39,
            "rank_score": 90,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "Israel military says launching new wave of strikes across Iran"},
                {"title": "快讯", "summary": "Israeli military strikes continue across Iran over the weekend"},
                {"title": "相关事件出现新进展", "summary": "Iran has fired hundreds of missiles and drones in retaliation"},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)

        self.assertEqual(surface_title, "以色列对伊朗发动新一轮打击")
        self.assertNotEqual(surface_title, "以色列发动新一轮打击")

    def test_selection_surface_title_keeps_subject_action_surface_when_target_evidence_is_oneoff(self):
        event = {
            "event_title": "以色列发动新一轮打击",
            "event_title_zh": "以色列发动新一轮打击",
            "representative_title": "以色列发动新一轮打击",
            "representative_title_zh": "以色列发动新一轮打击",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 39,
            "relevance_score": 37,
            "rank_score": 88,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "更多", "summary": "Israel military says launching new wave of strikes across Iran"},
                {"title": "快讯", "summary": "Missiles were fired in retaliation"},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertEqual(surface_title, "以色列发动新一轮打击")
        self.assertEqual(title, "以色列发动新一轮打击")
        self.assertEqual(representative_title, "以色列发动新一轮打击")
        self.assertEqual(angle, "以色列发动新一轮打击。")
        self.assertNotIn("对伊朗", surface_title)

    def test_selection_surface_title_upgrades_us_subject_only_attack_when_us_dot_materials_support_target(self):
        event = {
            "event_title": "美国发动新一轮打击",
            "event_title_zh": "美国发动新一轮打击",
            "representative_title": "美国发动新一轮打击",
            "representative_title_zh": "美国发动新一轮打击",
            "summary_material": "U.S. launches new wave of strikes on Iran.",
            "summary_material_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran.", fallback=""),
            "category": "military",
            "heat_score": 43,
            "relevance_score": 40,
            "rank_score": 90,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "美国发动新一轮打击", "summary": "U.S. launches new wave of strikes on Iran."},
                {"title": "更多", "summary": "U.S. military strikes on Iran continue overnight."},
                {"title": "伊朗局势", "summary": "Strikes on Iran continue overnight."},
            ],
            "event_card": {
                "what_happened": "U.S. launches new wave of strikes on Iran.",
                "what_happened_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran.", fallback=""),
                "summary": "U.S. military strikes on Iran continue overnight.",
                "summary_zh": news_demo.chineseize_text("U.S. military strikes on Iran continue overnight.", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "伊朗局势", "url": "https://example.com/b"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(surface_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(title, "美国对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(angle, "美国对伊朗发动新一轮打击。")
        self.assertEqual(written["section_title"], "1. 美国对伊朗发动新一轮打击")
        self.assertNotIn("美国发动新一轮打击", written["section_title"])

    def test_selection_surface_title_prefers_stronger_target_backed_specificity_over_same_axis_generic_attack(self):
        event = {
            "event_title": "美国对伊朗持续打击",
            "event_title_zh": "美国对伊朗持续打击",
            "representative_title": "美国对伊朗持续打击",
            "representative_title_zh": "美国对伊朗持续打击",
            "summary_material": "U.S. launches new wave of strikes on Iran.",
            "summary_material_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran.", fallback=""),
            "category": "military",
            "heat_score": 43,
            "relevance_score": 40,
            "rank_score": 90,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "美国对伊朗持续打击", "summary": "U.S. launches new wave of strikes on Iran."},
                {"title": "更多", "summary": "U.S. military strikes on Iran continue overnight."},
                {"title": "伊朗局势", "summary": "Strikes on Iran continue overnight."},
            ],
            "event_card": {
                "what_happened": "U.S. launches new wave of strikes on Iran.",
                "what_happened_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran.", fallback=""),
                "summary": "U.S. military strikes on Iran continue overnight.",
                "summary_zh": news_demo.chineseize_text("U.S. military strikes on Iran continue overnight.", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "伊朗局势", "url": "https://example.com/b"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        written_surface = news_script_demo.build_written_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(surface_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(written_surface, "美国对伊朗发动新一轮打击")
        self.assertEqual(title, "美国对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(angle, "美国对伊朗发动新一轮打击。")
        self.assertEqual(written["section_title"], "1. 美国对伊朗发动新一轮打击")
        self.assertNotIn("美国对伊朗持续打击", written["section_title"])

    def test_selection_surface_title_demotes_launch_subject_only_attack_without_target_backed_support(self):
        event = {
            "event_title": "美国发动新一轮打击",
            "event_title_zh": "美国发动新一轮打击",
            "representative_title": "美国发动新一轮打击",
            "representative_title_zh": "美国发动新一轮打击",
            "summary_material": "Military update",
            "summary_material_zh": news_demo.chineseize_text("Military update", fallback=""),
            "category": "military",
            "heat_score": 40,
            "relevance_score": 37,
            "rank_score": 84,
            "member_count": 3,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "美国发动新一轮打击", "summary": "Military update"},
                {"title": "更多", "summary": "Military situation remains tense"},
                {"title": "快讯", "summary": "Officials react to overnight developments"},
            ],
            "event_card": {
                "what_happened": "Military update",
                "what_happened_zh": news_demo.chineseize_text("Military update", fallback=""),
                "summary": "Military situation remains tense",
                "summary_zh": news_demo.chineseize_text("Military situation remains tense", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "Military update", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "Military update", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "Officials react to overnight developments", "url": "https://example.com/b"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(surface_title, "军事事件跟进")
        self.assertEqual(title, "军事事件跟进")
        self.assertEqual(representative_title, "军事事件跟进")
        self.assertEqual(angle, "军事事件跟进。")
        self.assertEqual(written["section_title"], "1. 军事事件跟进")
        self.assertNotIn("美国发动新一轮打击", written["section_title"])
        self.assertNotIn("美国发动新一轮打击", angle)

    def test_selection_surface_title_demotes_weak_subject_only_attack_without_clean_rescue(self):
        event = {
            "event_title": "美国新一轮打击",
            "event_title_zh": "美国新一轮打击",
            "representative_title": "美国新一轮打击",
            "representative_title_zh": "美国新一轮打击",
            "summary_material": "Military update",
            "summary_material_zh": news_demo.chineseize_text("Military update", fallback=""),
            "category": "military",
            "heat_score": 39,
            "relevance_score": 36,
            "rank_score": 82,
            "member_count": 3,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "美国新一轮打击", "summary": "Military update"},
                {"title": "更多", "summary": "Military situation remains tense"},
                {"title": "快讯", "summary": "Officials react to overnight developments"},
            ],
            "event_card": {
                "what_happened": "Military update",
                "what_happened_zh": news_demo.chineseize_text("Military update", fallback=""),
                "summary": "Military situation remains tense",
                "summary_zh": news_demo.chineseize_text("Military situation remains tense", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "Military update", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "Military update", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "Officials react to overnight developments", "url": "https://example.com/b"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(surface_title, "军事事件跟进")
        self.assertEqual(title, "军事事件跟进")
        self.assertEqual(representative_title, "军事事件跟进")
        self.assertEqual(angle, "军事事件跟进。")
        self.assertEqual(written["section_title"], "1. 军事事件跟进")
        self.assertNotIn("美国新一轮打击", written["section_title"])
        self.assertNotIn("美国新一轮打击", angle)

    def test_selection_surface_title_demotes_mixed_actor_subject_only_attack_to_stable_axis_phrase(self):
        event = {
            "event_title": "乌克兰发动新一轮打击",
            "event_title_zh": "乌克兰发动新一轮打击",
            "representative_title": "乌克兰发动新一轮打击",
            "representative_title_zh": "乌克兰发动新一轮打击",
            "summary_material": "乌克兰发动新一轮打击",
            "summary_material_zh": "乌克兰发动新一轮打击",
            "category": "military",
            "heat_score": 44,
            "relevance_score": 41,
            "rank_score": 94,
            "member_count": 4,
            "source_count": 4,
            "sources": ["Reuters", "AP News", "BBC", "Al Jazeera"],
            "members": [
                {"title": "更多", "summary": "Ukraine launches new wave of strikes."},
                {"title": "快讯", "summary": "Russia says Ukrainian strikes continue overnight."},
                {"title": "乌克兰发动新一轮打击", "summary": "乌克兰袭击仍在继续"},
                {"title": "World update", "summary": "Russia attacks continue as Ukrainian forces launch overnight drones."},
            ],
            "event_card": {
                "what_happened": "乌克兰发动新一轮打击",
                "what_happened_zh": "乌克兰发动新一轮打击",
                "summary": "乌克兰发动新一轮打击",
                "summary_zh": "乌克兰发动新一轮打击",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "乌克兰发动新一轮打击", "url": "https://example.com/c"},
                    {"source": "半岛电视台", "title": "World update", "url": "https://example.com/d"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertEqual(surface_title, "俄乌军事局势持续紧张")
        self.assertEqual(title, "俄乌军事局势持续紧张")
        self.assertEqual(representative_title, "俄乌军事局势持续紧张")
        self.assertEqual(angle, "俄乌军事局势持续紧张。")
        self.assertNotIn("乌克兰发动新一轮打击", surface_title)

    def test_build_event_angle_realigns_role_mixed_iran_strike_title_to_cluster_consensus(self):
        event = {
            "event_title": "中国对伊朗持续打击",
            "event_title_zh": "中国对伊朗持续打击",
            "representative_title": "中国对伊朗持续打击",
            "representative_title_zh": "中国对伊朗持续打击",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 40,
            "relevance_score": 38,
            "member_count": 3,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "China urges calm as Israeli strikes across Iran continue"},
                {"title": "快讯", "summary": "Attacks on Iran continue for third day"},
                {"title": "相关事件出现新进展", "summary": "Strikes across Iran continue"},
            ],
            "event_card": {
                "what_happened": "中国对伊朗持续打击",
                "what_happened_zh": "中国对伊朗持续打击",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "相关事件出现新进展", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "以色列对伊朗持续打击")
        self.assertEqual(representative_title, "以色列对伊朗持续打击")
        self.assertEqual(angle, "以色列对伊朗持续打击。")
        self.assertIn("以色列对伊朗持续打击", spoken["section_title"])
        self.assertIn("以色列对伊朗持续打击", written["section_title"])
        self.assertNotIn("中国对伊朗持续打击", spoken["section_title"])
        self.assertNotIn("中国对伊朗持续打击", written["section_title"])

    def test_build_event_angle_realigns_exact_role_mixed_attack_fragment_to_cluster_consensus(self):
        event = {
            "event_title": "发动打击以色列",
            "event_title_zh": "发动打击以色列",
            "representative_title": "发动打击以色列",
            "representative_title_zh": "发动打击以色列",
            "summary_material": "发动打击以色列",
            "summary_material_zh": "发动打击以色列",
            "category": "military",
            "heat_score": 41,
            "relevance_score": 39,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "发动打击以色列", "summary": "发动打击以色列"},
                {"title": "更多", "summary": "China urges calm as Israeli strikes across Iran continue"},
                {"title": "快讯", "summary": "Attacks on Iran continue for third day"},
                {"title": "相关事件出现新进展", "summary": "Strikes across Iran continue"},
            ],
            "event_card": {
                "what_happened": "发动打击以色列",
                "what_happened_zh": "发动打击以色列",
                "primary_sources": [{"source": "路透社", "title": "发动打击以色列", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "发动打击以色列", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "更多", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "快讯", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "以色列对伊朗持续打击")
        self.assertEqual(representative_title, "以色列对伊朗持续打击")
        self.assertEqual(angle, "以色列对伊朗持续打击。")
        self.assertIn("以色列对伊朗持续打击", spoken["section_title"])
        self.assertIn("以色列对伊朗持续打击", written["section_title"])
        self.assertNotIn("发动打击以色列", spoken["section_title"])
        self.assertNotIn("发动打击以色列", written["section_title"])

    def test_build_event_angle_promotes_location_backed_mixed_axis_phrase_for_hormuz_cluster(self):
        event = {
            "event_title": "以色列发动新一轮打击",
            "event_title_zh": "以色列发动新一轮打击",
            "representative_title": "以色列发动新一轮打击",
            "representative_title_zh": "以色列发动新一轮打击",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 43,
            "relevance_score": 40,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz."},
                {"title": "快讯", "summary": "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran."},
                {"title": "World update", "summary": "US warship tracks Hormuz route after attacks on Iran."},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "summary": "相关事件出现新进展",
                "summary_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "World update", "url": "https://example.com/c"},
                ],
            },
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertEqual(surface_title, "霍尔木兹海峡军事局势持续紧张")
        self.assertEqual(title, "霍尔木兹海峡军事局势持续紧张")
        self.assertEqual(representative_title, "霍尔木兹海峡军事局势持续紧张")
        self.assertEqual(angle, "霍尔木兹海峡军事局势持续紧张。")
        self.assertNotIn("以色列发动新一轮打击", surface_title)

    def test_build_event_angle_prefers_low_signal_naval_phrase_over_generic_military_fallback(self):
        event = {
            "event_title": "军事事件跟进",
            "event_title_zh": "军事事件跟进",
            "representative_title": "军事事件跟进",
            "representative_title_zh": "军事事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 37,
            "relevance_score": 35,
            "member_count": 3,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "Iran warns destroyer near Hormuz."},
                {"title": "快讯", "summary": "US warship tracks Hormuz route."},
                {"title": "World news", "summary": "Hormuz naval standoff deepens."},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "World news", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "霍尔木兹海峡海上对峙升级")
        self.assertEqual(representative_title, "霍尔木兹海峡海上对峙升级")
        self.assertEqual(angle, "霍尔木兹海峡海上对峙升级。")
        self.assertIn("霍尔木兹海峡海上对峙升级", spoken["section_title"])
        self.assertIn("霍尔木兹海峡海上对峙升级", written["section_title"])
        self.assertNotIn("军事事件跟进", spoken["section_title"])
        self.assertNotIn("军事事件跟进", written["section_title"])

    def test_build_event_angle_prefers_low_signal_air_activity_phrase_over_generic_military_fallback(self):
        event = {
            "event_title": "军事事件跟进",
            "event_title_zh": "军事事件跟进",
            "representative_title": "军事事件跟进",
            "representative_title_zh": "军事事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 36,
            "relevance_score": 35,
            "member_count": 3,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "China warplanes near Taiwan."},
                {"title": "快讯", "summary": "China military aircraft near Taiwan."},
                {"title": "World news", "summary": "Taiwan tracks warplanes near median line."},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "World news", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "中国对台军机活动持续")
        self.assertEqual(representative_title, "中国对台军机活动持续")
        self.assertEqual(angle, "中国对台军机活动持续。")
        self.assertIn("中国对台军机活动持续", spoken["section_title"])
        self.assertIn("中国对台军机活动持续", written["section_title"])
        self.assertNotIn("军事事件跟进", spoken["section_title"])
        self.assertNotIn("军事事件跟进", written["section_title"])

    def test_build_event_angle_prefers_low_signal_exercise_phrase_over_generic_military_fallback(self):
        event = {
            "event_title": "军事事件跟进",
            "event_title_zh": "军事事件跟进",
            "representative_title": "军事事件跟进",
            "representative_title_zh": "军事事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 35,
            "relevance_score": 34,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "更多", "summary": "China military drills around Taiwan continue."},
                {"title": "快讯", "summary": "China military exercises near Taiwan continue."},
                {"title": "World news", "summary": "Military exercises around Taiwan continue."},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "World news", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "中国对台军事演习持续")
        self.assertEqual(representative_title, "中国对台军事演习持续")
        self.assertEqual(angle, "中国对台军事演习持续。")
        self.assertIn("中国对台军事演习持续", spoken["section_title"])
        self.assertIn("中国对台军事演习持续", written["section_title"])
        self.assertNotIn("军事事件跟进", spoken["section_title"])
        self.assertNotIn("军事事件跟进", written["section_title"])

    def test_build_event_angle_keeps_generic_fallback_when_low_signal_exercise_evidence_is_too_thin(self):
        event = {
            "event_title": "军事事件跟进",
            "event_title_zh": "军事事件跟进",
            "representative_title": "军事事件跟进",
            "representative_title_zh": "军事事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "military",
            "heat_score": 31,
            "relevance_score": 31,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "更多", "summary": "Drills near Taiwan."},
                {"title": "快讯", "summary": "More"},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "更多", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "快讯", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertEqual(title, "军事事件跟进")
        self.assertEqual(representative_title, "军事事件跟进")
        self.assertEqual(angle, "军事事件跟进。")

    def test_build_event_angle_prefers_member_phrase_over_geopolitics_fallback(self):
        event = {
            "event_title": "地缘政治事件跟进",
            "event_title_zh": "地缘政治事件跟进",
            "representative_title": "地缘政治事件跟进",
            "representative_title_zh": "地缘政治事件跟进",
            "summary_material": "相关事件出现新进展",
            "summary_material_zh": "相关事件出现新进展",
            "category": "geopolitics",
            "heat_score": 39,
            "relevance_score": 36,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "巴黎美中贸易谈判为峰会铺路", "summary": "巴黎会谈开启后，峰会前景再次成为焦点"},
                {"title": "更多", "summary": "特朗普称习特会或推迟"},
            ],
            "event_card": {
                "what_happened": "相关事件出现新进展",
                "what_happened_zh": "相关事件出现新进展",
                "primary_sources": [{"source": "路透社", "title": "巴黎美中贸易谈判为峰会铺路", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "巴黎美中贸易谈判为峰会铺路", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "更多", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertIn("美中贸易谈判", title)
        self.assertIn("峰会", title)
        self.assertIn("美中贸易谈判", representative_title)
        self.assertIn("峰会", angle)
        self.assertNotIn("地缘政治事件跟进", title)
        self.assertNotIn("地缘政治事件跟进", representative_title)

    def test_build_event_angle_keeps_recovered_military_flight_story_on_military_axis(self):
        event = {
            "event_title": "台湾局势继续升温",
            "event_title_zh": "台湾局势继续升温",
            "representative_title": "台湾局势继续升温",
            "representative_title_zh": "台湾局势继续升温",
            "summary_material": "台湾局势继续升温",
            "summary_material_zh": "台湾局势继续升温",
            "category": "military",
            "heat_score": 42,
            "relevance_score": 40,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "联合早报"],
            "members": [
                {"title": "更多", "summary": "China military flights around Taiwan continue after drills"},
                {"title": "台海周边军事飞行持续 台防务部门称异常架次增加", "summary": "台海周边军事飞行持续，异常架次增加。"},
            ],
            "event_card": {
                "what_happened": "台湾局势继续升温",
                "what_happened_zh": "台湾局势继续升温",
                "primary_sources": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "联合早报", "title": "台海周边军事飞行持续 台防务部门称异常架次增加", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "路透社", "title": "更多", "url": "https://example.com/a"},
                    {"source": "联合早报", "title": "台海周边军事飞行持续 台防务部门称异常架次增加", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertIn("军事飞行", title)
        self.assertIn("军事飞行", representative_title)
        self.assertIn("军事飞行", angle)
        self.assertNotIn("局势继续升温", title)
        self.assertTrue(news_demo.has_strong_military_axis(title))
        self.assertTrue(news_demo.has_strong_military_axis(representative_title))
        self.assertTrue(news_demo.has_strong_military_axis(angle))


    def test_fragmentary_diplomatic_surface_detection_rejects_entity_stack_and_date_pollution(self):
        self.assertTrue(news_script_demo.looks_like_fragmentary_diplomatic_surface("英国峰会2026发动"))
        self.assertTrue(news_script_demo.looks_like_fragmentary_diplomatic_surface("欧盟峰会乌克兰"))
        self.assertFalse(news_script_demo.looks_like_fragmentary_diplomatic_surface("美中峰会聚焦美中议题"))
        self.assertFalse(news_script_demo.looks_like_fragmentary_diplomatic_surface("巴黎美中贸易谈判为峰会铺路"))
        self.assertFalse(news_script_demo.looks_like_fragmentary_diplomatic_surface("特朗普北约峰会面临风险"))

    def test_numeric_tail_fragment_detection_marks_noisy_summit_and_election_scraps(self):
        self.assertEqual(news_script_demo.polish_angle_text("峰会()30"), "峰会")
        self.assertEqual(news_script_demo.polish_angle_text("欧盟选举16"), "欧盟选举")
        self.assertTrue(news_script_demo.is_fragmentary_line("峰会()30"))
        self.assertTrue(news_script_demo.is_fragmentary_line("欧盟选举16"))
        self.assertFalse(news_script_demo.is_fragmentary_line("巴黎美中贸易谈判为峰会铺路"))
        self.assertFalse(news_script_demo.is_fragmentary_line("匈牙利选举中的欧盟对俄制裁争议"))

    def test_build_written_section_drops_numeric_tail_geopolitics_fragments(self):
        summit = make_script_event("g201", "乌克兰与北约峰会相关议题", "峰会()30", category="geopolitics", relevance_score=51)
        election = make_script_event("g202", "欧盟恢复俄罗斯", "欧盟选举16", category="geopolitics", relevance_score=51)

        summit_section = news_script_demo.build_section(summit, 1, mode="written")
        election_section = news_script_demo.build_section(election, 2, mode="written")

        self.assertEqual(summit_section["angle_line"], "这一条先看各方动作，再看谈判有没有推进。")
        self.assertEqual(election_section["angle_line"], "这一条先看各方动作，再看谈判有没有推进。")
        self.assertNotIn("峰会()30", summit_section["body"])
        self.assertNotIn("欧盟选举16", election_section["body"])

    def test_build_event_angle_demotes_weak_geopolitical_titles_without_support(self):
        summit = make_script_event("g201", "乌克兰与北约峰会相关议题", "峰会()30", category="geopolitics", relevance_score=51)
        election = make_script_event("g202", "欧盟恢复俄罗斯", "欧盟选举16", category="geopolitics", relevance_score=51)

        self.assertTrue(news_script_demo.looks_like_weak_geopolitical_surface("乌克兰与北约峰会相关议题"))
        self.assertTrue(news_script_demo.looks_like_weak_geopolitical_surface("欧盟恢复俄罗斯"))

        expected_angles = {
            "乌克兰与北约峰会相关议题": "地缘政治事件跟进。",
            "欧盟恢复俄罗斯": "欧盟选举。",
        }
        for event in (summit, election):
            with self.subTest(title=event["event_title"]):
                surface_title = news_script_demo.selection_surface_title(event)
                title, representative_title, angle = news_script_demo.build_event_angle(event)
                written = news_script_demo.build_section(event, 1, mode="written")

                self.assertEqual(surface_title, "地缘政治事件跟进")
                self.assertEqual(title, "地缘政治事件跟进")
                self.assertEqual(representative_title, "地缘政治事件跟进")
                self.assertEqual(angle, expected_angles[event["event_title"]])
                self.assertEqual(written["section_title"], "1. 地缘政治事件跟进")
                self.assertNotIn(event["event_title"], written["section_title"])
                self.assertNotIn(event["event_title"], angle)

    def test_build_event_angle_replaces_weak_geopolitical_title_when_supported_member_phrase_exists(self):
        event = make_script_event(
            "g203",
            "欧盟恢复俄罗斯",
            "匈牙利选举中的欧盟对俄制裁争议",
            category="geopolitics",
            relevance_score=52,
        )
        event["members"] = [
            {
                "title": "更多",
                "summary": "匈牙利选举中的欧盟对俄制裁争议",
                "source": "路透社",
                "url": "https://example.com/g203/a",
            },
            {
                "title": "匈牙利选举中的欧盟对俄制裁争议",
                "summary": "欧盟对俄制裁争议仍在发酵",
                "source": "美联社",
                "url": "https://example.com/g203/b",
            },
        ]
        event["event_card"] = {
            "what_happened": "匈牙利选举中的欧盟对俄制裁争议",
            "what_happened_zh": "匈牙利选举中的欧盟对俄制裁争议",
            "summary": "匈牙利选举中的欧盟对俄制裁争议",
            "summary_zh": "匈牙利选举中的欧盟对俄制裁争议",
            "primary_sources": [
                {"source": "路透社", "title": "更多", "url": "https://example.com/g203/a"},
                {"source": "美联社", "title": "匈牙利选举中的欧盟对俄制裁争议", "url": "https://example.com/g203/b"},
            ],
            "raw_members": [
                {"source": "路透社", "title": "更多", "url": "https://example.com/g203/a"},
                {"source": "美联社", "title": "匈牙利选举中的欧盟对俄制裁争议", "url": "https://example.com/g203/b"},
            ],
        }

        surface_title = news_script_demo.selection_surface_title(event)
        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(surface_title, "匈牙利选举中的欧盟对俄制裁争议")
        self.assertEqual(title, "匈牙利选举中的欧盟对俄制裁争议")
        self.assertEqual(representative_title, "匈牙利选举中的欧盟对俄制裁争议")
        self.assertEqual(angle, "匈牙利选举中的欧盟对俄制裁争议。")
        self.assertEqual(written["section_title"], "1. 匈牙利选举中的欧盟对俄制裁争议")
        self.assertNotIn("欧盟恢复俄罗斯", written["section_title"])
        self.assertNotIn("欧盟恢复俄罗斯", angle)

    def test_build_event_angle_drops_fragmentary_diplomatic_surface_when_cleaner_member_phrase_exists(self):
        event = {
            "event_title": "英国峰会2026发动",
            "event_title_zh": "英国峰会2026发动",
            "representative_title": "英国峰会2026发动",
            "representative_title_zh": "英国峰会2026发动",
            "summary_material": "欧盟峰会乌克兰",
            "summary_material_zh": "欧盟峰会乌克兰",
            "category": "geopolitics",
            "heat_score": 41,
            "relevance_score": 44,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "美中峰会聚焦美中议题", "summary": "美中会谈仍在推进"},
                {"title": "美中峰会聚焦美中议题", "summary": "峰会准备继续推进"},
                {"title": "英国峰会2026发动", "summary": "欧盟峰会乌克兰"},
            ],
            "event_card": {
                "what_happened": "英国峰会2026发动",
                "what_happened_zh": "英国峰会2026发动",
                "primary_sources": [
                    {"source": "路透社", "title": "美中峰会聚焦美中议题", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "英国峰会2026发动", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "路透社", "title": "美中峰会聚焦美中议题", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "英国峰会2026发动", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "美中峰会聚焦美中议题")
        self.assertEqual(representative_title, "美中峰会聚焦美中议题")
        self.assertNotIn("英国峰会2026发动", angle)
        self.assertNotIn("欧盟峰会乌克兰", angle)
        self.assertIn("美中", angle)
        self.assertNotIn("英国峰会2026发动", written["section_title"])
        self.assertNotIn("欧盟峰会乌克兰", written["angle_line"])
        self.assertIn("美中", written["angle_line"])

    def test_build_event_angle_realigns_polluted_nearby_title_to_trade_talks_axis(self):
        event = {
            "event_title": "特朗普访法引发巴黎抗议",
            "event_title_zh": "特朗普访法引发巴黎抗议",
            "representative_title": "特朗普访法引发巴黎抗议",
            "representative_title_zh": "特朗普访法引发巴黎抗议",
            "summary_material": "巴黎安保收紧，特朗普访问期间出现抗议活动",
            "summary_material_zh": "巴黎安保收紧，特朗普访问期间出现抗议活动",
            "category": "geopolitics",
            "heat_score": 43,
            "relevance_score": 37,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "联合早报"],
            "members": [
                {"title": "巴黎美中贸易谈判为峰会铺路", "summary": "巴黎会谈开启后，峰会前景再次成为焦点"},
                {"title": "美中贸易谈判仍在推进", "summary": "巴黎会谈后，峰会准备继续推进"},
                {"title": "特朗普访法引发巴黎抗议", "summary": "巴黎为特朗普访问部署安保"},
            ],
            "event_card": {
                "what_happened": "巴黎会谈开启后，峰会前景再次成为焦点",
                "what_happened_zh": "巴黎会谈开启后，峰会前景再次成为焦点",
                "primary_sources": [
                    {"source": "路透社", "title": "巴黎美中贸易谈判为峰会铺路", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "美中贸易谈判仍在推进", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "路透社", "title": "巴黎美中贸易谈判为峰会铺路", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "美中贸易谈判仍在推进", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "特朗普访法引发巴黎抗议", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)

        self.assertIn("美中贸易谈判", title)
        self.assertIn("美中贸易谈判", representative_title)
        self.assertIn("峰会", angle)
        self.assertNotIn("巴黎抗议", title)
        self.assertNotIn("巴黎抗议", representative_title)

    def test_build_event_angle_composes_rescue_line_from_fragmentary_material(self):
        event = {
            "event_title": "特朗普在……之后打击",
            "event_title_zh": "特朗普在……之后打击",
            "representative_title": "发动",
            "representative_title_zh": "发动",
            "summary_material": "发动—以色列",
            "summary_material_zh": "发动—以色列",
            "category": "military",
            "heat_score": 42,
            "relevance_score": 39,
            "member_count": 4,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "发动", "summary": "发动—以色列"},
                {"title": "新一轮", "summary": "新一轮打击"},
                {"title": "特朗普在……之后打击", "summary": "相关事件出现新进展"},
            ],
            "event_card": {
                "what_happened": "发动—以色列",
                "what_happened_zh": "发动—以色列",
                "primary_sources": [{"source": "路透社", "title": "发动", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "发动", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "新一轮", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "特朗普在……之后打击", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "以色列发动新一轮打击")
        self.assertEqual(representative_title, "以色列发动新一轮打击")
        self.assertEqual(angle, "以色列发动新一轮打击。")
        self.assertIn("以色列发动新一轮打击", spoken["section_title"])
        self.assertIn("以色列发动新一轮打击", written["section_title"])
        self.assertNotIn("在……之后", angle)
        self.assertNotIn("发动。", angle)

    def test_build_event_angle_demotes_person_subject_military_attack_surface(self):
        event = {
            "event_title": "特朗普新一轮打击",
            "event_title_zh": "特朗普新一轮打击",
            "representative_title": "特朗普新一轮打击",
            "representative_title_zh": "特朗普新一轮打击",
            "summary_material": "US launches new wave of strikes on Iran after Trump warning",
            "summary_material_zh": news_demo.chineseize_text("US launches new wave of strikes on Iran after Trump warning", fallback=""),
            "category": "military",
            "heat_score": 43,
            "relevance_score": 40,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "特朗普新一轮打击", "summary": "Trump warns Iran as U.S. strikes continue"},
                {"title": "更多", "summary": "U.S. launches new wave of strikes on Iran"},
                {"title": "伊朗局势", "summary": "U.S. military strikes on Iran continue overnight"},
            ],
            "event_card": {
                "what_happened": "US launches new wave of strikes on Iran after Trump warning",
                "what_happened_zh": news_demo.chineseize_text("US launches new wave of strikes on Iran after Trump warning", fallback=""),
                "summary": "U.S. launches new wave of strikes on Iran",
                "summary_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "Trump warns Iran as U.S. strikes continue", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "Trump warns Iran as U.S. strikes continue", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "U.S. launches new wave of strikes on Iran", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "U.S. military strikes on Iran continue overnight", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "美国对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(angle, "美国对伊朗发动新一轮打击。")
        self.assertNotIn("特朗普新一轮打击", spoken["section_title"])
        self.assertNotIn("特朗普新一轮打击", written["section_title"])

    def test_build_event_angle_demotes_person_subject_launch_attack_surface_with_warning_tail(self):
        event = {
            "event_title": "特朗普发动打击，警告",
            "event_title_zh": "特朗普发动打击，警告",
            "representative_title": "特朗普发动打击，警告",
            "representative_title_zh": "特朗普发动打击，警告",
            "summary_material": "US launches new wave of strikes on Iran after Trump warning",
            "summary_material_zh": news_demo.chineseize_text("US launches new wave of strikes on Iran after Trump warning", fallback=""),
            "category": "military",
            "heat_score": 43,
            "relevance_score": 40,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "特朗普发动打击，警告", "summary": "Trump warns Iran as U.S. strikes continue"},
                {"title": "更多", "summary": "U.S. launches new wave of strikes on Iran"},
                {"title": "伊朗局势", "summary": "U.S. military strikes on Iran continue overnight"},
            ],
            "event_card": {
                "what_happened": "US launches new wave of strikes on Iran after Trump warning",
                "what_happened_zh": news_demo.chineseize_text("US launches new wave of strikes on Iran after Trump warning", fallback=""),
                "summary": "U.S. launches new wave of strikes on Iran",
                "summary_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "Trump warns Iran as U.S. strikes continue", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "Trump warns Iran as U.S. strikes continue", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "U.S. launches new wave of strikes on Iran", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "U.S. military strikes on Iran continue overnight", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written_surface = news_script_demo.build_written_surface_title(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertTrue(news_script_demo.has_person_subject_military_attack_title("特朗普发动打击，警告"))
        self.assertEqual(title, "美国对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(angle, "美国对伊朗发动新一轮打击。")
        self.assertEqual(written_surface, "美国对伊朗发动新一轮打击")
        self.assertNotIn("特朗普发动打击，警告", written["section_title"])
        self.assertNotIn("特朗普发动打击，警告", written["body"])

    def test_selection_surface_title_demotes_person_subject_target_attack_surface(self):
        event = {
            "event_title": "特朗普对伊朗打击，警告",
            "event_title_zh": "特朗普对伊朗打击，警告",
            "representative_title": "特朗普对伊朗打击，警告",
            "representative_title_zh": "特朗普对伊朗打击，警告",
            "summary_material": "US launches new wave of strikes on Iran after Trump warning",
            "summary_material_zh": news_demo.chineseize_text("US launches new wave of strikes on Iran after Trump warning", fallback=""),
            "category": "military",
            "heat_score": 43,
            "relevance_score": 40,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "特朗普对伊朗打击，警告", "summary": "Trump warns Iran as U.S. strikes continue"},
                {"title": "更多", "summary": "U.S. launches new wave of strikes on Iran"},
                {"title": "伊朗局势", "summary": "U.S. military strikes on Iran continue overnight"},
            ],
            "event_card": {
                "what_happened": "US launches new wave of strikes on Iran after Trump warning",
                "what_happened_zh": news_demo.chineseize_text("US launches new wave of strikes on Iran after Trump warning", fallback=""),
                "summary": "U.S. launches new wave of strikes on Iran",
                "summary_zh": news_demo.chineseize_text("U.S. launches new wave of strikes on Iran", fallback=""),
                "primary_sources": [{"source": "路透社", "title": "Trump warns Iran as U.S. strikes continue", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "Trump warns Iran as U.S. strikes continue", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "U.S. launches new wave of strikes on Iran", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "U.S. military strikes on Iran continue overnight", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertTrue(news_script_demo.has_person_subject_military_attack_title("特朗普对伊朗打击，警告"))
        self.assertEqual(news_script_demo.selection_surface_title(event), "美国对伊朗发动新一轮打击")
        self.assertEqual(news_script_demo.build_written_surface_title(event), "美国对伊朗发动新一轮打击")
        self.assertEqual(title, "美国对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "美国对伊朗发动新一轮打击")
        self.assertEqual(angle, "美国对伊朗发动新一轮打击。")
        self.assertNotIn("特朗普对伊朗打击，警告", written["angle_line"])
        self.assertNotIn("特朗普对伊朗打击，警告", written["body"])

    def test_build_event_angle_cleans_dirty_military_subject_and_action_fragments(self):
        event = {
            "event_title": "以军称对伊朗发动新一轮打击",
            "event_title_zh": "以军称对伊朗发动新一轮打击",
            "representative_title": "打击持续对伊朗",
            "representative_title_zh": "打击持续对伊朗",
            "summary_material": "打击持续对伊朗",
            "summary_material_zh": "打击持续对伊朗",
            "category": "military",
            "heat_score": 44,
            "relevance_score": 40,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "以军 3", "summary": "Israel military says launching new wave of strikes across Iran"},
                {"title": "更多", "summary": "U.S., Israeli military strikes continue across Iran over the weekend"},
                {"title": "发动", "summary": "新一轮打击"},
            ],
            "event_card": {
                "what_happened": "打击持续对伊朗",
                "what_happened_zh": "打击持续对伊朗",
                "primary_sources": [{"source": "路透社", "title": "以军 3", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "以军 3", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "更多", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "发动", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(angle, "以色列对伊朗发动新一轮打击。")
        self.assertIn("以色列对伊朗发动新一轮打击", spoken["section_title"])
        self.assertIn("以色列对伊朗发动新一轮打击", written["section_title"])
        self.assertNotIn("称对伊朗", angle)
        self.assertNotIn("打击持续对伊朗", angle)

    def test_build_event_angle_cleans_mixed_source_hormuz_strike_cluster(self):
        event = {
            "event_title": "打击对伊朗中国霍尔木兹海峡",
            "event_title_zh": "打击对伊朗中国霍尔木兹海峡",
            "representative_title": "打击对伊朗中国霍尔木兹海峡",
            "representative_title_zh": "打击对伊朗中国霍尔木兹海峡",
            "summary_material": "Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz",
            "summary_material_zh": news_demo.chineseize_text("Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz", fallback=""),
            "category": "military",
            "heat_score": 45,
            "relevance_score": 41,
            "member_count": 4,
            "source_count": 3,
            "sources": ["Reuters", "AP News", "BBC"],
            "members": [
                {"title": "Military update", "summary": "Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz"},
                {"title": "Shipping risk rises in the Strait of Hormuz after Israeli strikes across Iran", "summary": "Strait of Hormuz shipping risk rises after Israeli strikes across Iran"},
                {"title": "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran", "summary": "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran"},
            ],
            "event_card": {
                "what_happened": "Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz",
                "what_happened_zh": news_demo.chineseize_text("Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz", fallback=""),
                "primary_sources": [
                    {"source": "路透社", "title": "Military update", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "Shipping risk rises in the Strait of Hormuz after Israeli strikes across Iran", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "路透社", "title": "Military update", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "Shipping risk rises in the Strait of Hormuz after Israeli strikes across Iran", "url": "https://example.com/b"},
                    {"source": "英国广播公司", "title": "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran", "url": "https://example.com/c"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_section(event, 1, mode="spoken")
        written = news_script_demo.build_section(event, 1, mode="written")

        self.assertEqual(title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(representative_title, "以色列对伊朗发动新一轮打击")
        self.assertEqual(angle, "以色列对伊朗发动新一轮打击。")
        self.assertIn("以色列对伊朗发动新一轮打击", spoken["section_title"])
        self.assertIn("以色列对伊朗发动新一轮打击", written["section_title"])
        self.assertNotIn("霍尔木兹海峡", title)
        self.assertNotIn("中国", title)

    def test_military_follow_surfaces_skip_generic_tension_and_subject_target_flip(self):
        event = make_script_event(
            "m205",
            "以色列发动新一轮打击",
            "以色列与美国军事局势持续紧张",
            rank_score=96,
            heat_score=36,
            relevance_score=104,
        )
        event["event_title_zh"] = "以色列发动新一轮打击"
        event["representative_title"] = "以色列发动新一轮打击"
        event["representative_title_zh"] = "以色列发动新一轮打击"
        event["summary_material"] = "以色列与美国军事局势持续紧张"
        event["summary_material_zh"] = "以色列与美国军事局势持续紧张"
        event["members"] = [
            {"title": "以色列发动新一轮打击", "summary": "以色列发动新一轮打击", "source": "路透社", "url": "https://example.com/m205/a"},
            {"title": "更多", "summary": "以色列与美国军事局势持续紧张", "source": "英国广播公司", "url": "https://example.com/m205/b"},
            {"title": "美国打击以色列", "summary": "美国打击以色列", "source": "美联社", "url": "https://example.com/m205/c"},
        ]
        event["event_card"] = {
            "what_happened": "美国打击以色列",
            "what_happened_zh": "美国打击以色列",
            "summary": "以色列与美国军事局势持续紧张",
            "summary_zh": "以色列与美国军事局势持续紧张",
            "primary_sources": [
                {"source": "路透社", "title": "以色列发动新一轮打击", "url": "https://example.com/m205/a"},
                {"source": "美联社", "title": "美国打击以色列", "url": "https://example.com/m205/c"},
            ],
            "raw_members": [
                {"source": "路透社", "title": "以色列发动新一轮打击", "url": "https://example.com/m205/a"},
                {"source": "英国广播公司", "title": "更多", "url": "https://example.com/m205/b"},
                {"source": "美联社", "title": "美国打击以色列", "url": "https://example.com/m205/c"},
            ],
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        written = news_script_demo.build_section(event, 1, mode="written")
        spoken = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        story = spoken["video_script"]["story_segments"][0]

        self.assertEqual(title, "以色列发动新一轮打击")
        self.assertEqual(representative_title, "以色列发动新一轮打击")
        self.assertEqual(angle, "以色列发动新一轮打击。")
        self.assertEqual(written["angle_line"], "这一条重点看以色列这条线的打击动作和后续回应。")
        self.assertNotEqual(written["angle_line"], written["hook"])
        self.assertNotIn("军事局势持续紧张", written["body"])
        self.assertEqual(spoken["hook"], "今天先抓住一条主线：以色列发动新一轮打击。")
        self.assertEqual(story["editorial_focus"], "以色列发动新一轮打击")
        self.assertEqual([beat["role"] for beat in story["beats"]], ["headline", "proof"])
        self.assertNotIn("美国打击以色列", json.dumps(story, ensure_ascii=False))
        self.assertNotIn("军事局势持续紧张", json.dumps(story, ensure_ascii=False))

    def test_collect_member_title_candidates_filters_amount_entity_and_source_scraps(self):
        event = {
            "summary_material": "特朗普 巴黎",
            "summary_material_zh": "特朗普 巴黎",
            "event_card": {
                "what_happened": "500亿美元",
                "what_happened_zh": "500亿美元",
                "primary_sources": [
                    {"source": "路透社", "title": "500亿美元", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "美中贸易谈判为峰会铺路", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "路透社", "title": "500亿美元", "url": "https://example.com/a"},
                    {"source": "英国广播公司", "title": "路透社", "url": "https://example.com/c"},
                    {"source": "美联社", "title": "美中贸易谈判为峰会铺路", "url": "https://example.com/b"},
                ],
            },
            "members": [
                {"title": "500亿美元", "summary": "路透社"},
                {"title": "特朗普", "summary": "巴黎"},
                {"title": "美中贸易谈判为峰会铺路", "summary": "巴黎会谈开启后，峰会前景再次成为焦点"},
            ],
        }

        candidates = news_script_demo.collect_member_title_candidates(event)

        self.assertIn("美中贸易谈判为峰会铺路", candidates)
        self.assertIn("巴黎会谈开启后，峰会前景再次成为焦点", candidates)
        self.assertNotIn("500亿美元", candidates)
        self.assertNotIn("路透社", candidates)
        self.assertNotIn("特朗普", candidates)
        self.assertNotIn("巴黎", candidates)

    def test_compose_rescue_phrase_rejects_amount_entity_and_source_scraps(self):
        self.assertEqual(news_script_demo.compose_rescue_phrase(["500亿美元", "路透社", "特朗普", "巴黎"], sentence=False), "")
        self.assertEqual(news_script_demo.compose_rescue_phrase(["500亿美元", "路透社", "特朗普", "巴黎"], sentence=True), "")

    def test_compose_rescue_phrase_rejects_weak_subject_only_attack_surface_without_target_or_launch(self):
        phrase = news_script_demo.compose_rescue_phrase(
            ["美国新一轮打击", "Military update", "Officials react to overnight developments"],
            sentence=False,
        )
        sentence_phrase = news_script_demo.compose_rescue_phrase(
            ["美国新一轮打击", "Military update", "Officials react to overnight developments"],
            sentence=True,
        )

        self.assertEqual(phrase, "")
        self.assertEqual(sentence_phrase, "")
        self.assertTrue(news_script_demo.is_low_signal_title("美国新一轮打击"))

    def test_collect_member_title_candidates_filters_foreign_surface_and_source_leakage(self):
        event = {
            "summary_material": "路透社，匈牙利选举中的欧盟对俄制裁争议",
            "summary_material_zh": "路透社，匈牙利选举中的欧盟对俄制裁争议",
            "event_card": {
                "what_happened": "路透社，匈牙利选举中的欧盟对俄制裁争议",
                "what_happened_zh": "路透社，匈牙利选举中的欧盟对俄制裁争议",
                "primary_sources": [
                    {"source": "Reuters", "title": "Українськаправда欧盟美国对俄制裁", "url": "https://example.com/a"},
                    {"source": "Summitdaily", "title": "峰会", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "Reuters", "title": "Українськаправда欧盟美国对俄制裁", "url": "https://example.com/a"},
                    {"source": "Summitdaily", "title": "峰会", "url": "https://example.com/b"},
                    {"source": "Table", "title": "匈牙利选举中的欧盟对俄制裁争议", "url": "https://example.com/c"},
                ],
            },
            "members": [
                {"title": "Українськаправда欧盟美国对俄制裁", "summary": "路透社，匈牙利选举中的欧盟对俄制裁争议"},
                {"title": "峰会", "summary": "更多"},
                {"title": "匈牙利选举中的欧盟对俄制裁争议", "summary": "匈牙利选举中的欧盟对俄制裁争议"},
            ],
        }

        candidates = news_script_demo.collect_member_title_candidates(event)

        self.assertIn("匈牙利选举中的欧盟对俄制裁争议", candidates)
        self.assertNotRegex("".join(candidates), r"Укра")
        self.assertNotIn("峰会", candidates)
        self.assertNotRegex("".join(candidates), r"路透社")

    def test_build_event_angle_and_source_note_drop_foreign_surface_and_eventish_source_labels(self):
        event = {
            "event_title": "Українськаправда欧盟美国对俄制裁",
            "event_title_zh": "Українськаправда欧盟美国对俄制裁",
            "representative_title": "Українськаправда欧盟美国对俄制裁",
            "representative_title_zh": "Українськаправда欧盟美国对俄制裁",
            "summary_material": "路透社，匈牙利选举中的欧盟对俄制裁争议",
            "summary_material_zh": "路透社，匈牙利选举中的欧盟对俄制裁争议",
            "category": "geopolitics",
            "heat_score": 42,
            "relevance_score": 39,
            "member_count": 4,
            "source_count": 4,
            "sources": ["Reuters", "AP News", "Summitdaily", "Українська правда"],
            "members": [
                {"title": "Українськаправда欧盟美国对俄制裁", "summary": "路透社，匈牙利选举中的欧盟对俄制裁争议"},
                {"title": "匈牙利选举中的欧盟对俄制裁争议", "summary": "匈牙利选举中的欧盟对俄制裁争议"},
                {"title": "峰会", "summary": "更多"},
            ],
            "event_card": {
                "what_happened": "路透社，匈牙利选举中的欧盟对俄制裁争议",
                "what_happened_zh": "路透社，匈牙利选举中的欧盟对俄制裁争议",
                "primary_sources": [
                    {"source": "Reuters", "title": "匈牙利选举中的欧盟对俄制裁争议", "url": "https://example.com/a"},
                    {"source": "AP News", "title": "欧盟对俄制裁争议", "url": "https://example.com/b"},
                    {"source": "Summitdaily", "title": "峰会", "url": "https://example.com/c"},
                    {"source": "Українська правда", "title": "Українськаправда欧盟美国对俄制裁", "url": "https://example.com/d"},
                ],
                "raw_members": [
                    {"source": "Reuters", "title": "匈牙利选举中的欧盟对俄制裁争议", "url": "https://example.com/a"},
                    {"source": "Summitdaily", "title": "峰会", "url": "https://example.com/c"},
                    {"source": "Українська правда", "title": "Українськаправда欧盟美国对俄制裁", "url": "https://example.com/d"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        section = news_script_demo.build_section(event, 1, mode="spoken")
        spoken = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        written = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="written")

        self.assertEqual(title, "匈牙利选举中的欧盟对俄制裁争议")
        self.assertEqual(representative_title, "匈牙利选举中的欧盟对俄制裁争议")
        self.assertEqual(angle, "匈牙利选举中的欧盟对俄制裁争议。")
        self.assertNotRegex(section["section_title"], r"Укра")
        self.assertNotIn("峰会", section["key_points"][2])
        self.assertIn("路透社", section["key_points"][2])
        self.assertIn("美联社", section["key_points"][2])
        self.assertNotIn("峰会", spoken["source_note"])
        self.assertNotRegex(spoken["source_note"], r"Укра")
        self.assertIn("路透社", spoken["source_note"])
        self.assertIn("美联社", spoken["source_note"])
        self.assertNotIn("峰会", written["source_note"])
        self.assertNotRegex(written["title"], r"Укра")
        self.assertNotRegex(written["body_sections"][0]["section_title"], r"Укра")

    def test_compose_rescue_phrase_prefers_consensus_phrase_over_multilingual_outlier(self):
        materials = [
            "特朗普北约峰会面临风险",
            "Paris US-China trade talks resume ahead of summit",
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎美中贸易谈判仍在推进",
            "Taiwan live updates",
        ]

        phrase = news_script_demo.compose_rescue_phrase(materials, sentence=False)

        self.assertIn("美中贸易谈判", phrase)
        self.assertIn("峰会", phrase)
        self.assertNotIn("北约", phrase)
        self.assertNotRegex(phrase, r"[A-Za-z]")

    def test_title_polish_layer_flows_into_script_titles_and_angles(self):
        event = {
            "event_title": "美国，特朗普北约，峰会面临风险",
            "event_title_zh": "美国，特朗普北约，峰会面临风险",
            "representative_title": "美国，特朗普北约，峰会面临风险",
            "representative_title_zh": "美国，特朗普北约，峰会面临风险",
            "summary_material": "美国，特朗普北约，峰会面临风险",
            "summary_material_zh": "美国，特朗普北约，峰会面临风险",
            "category": "geopolitics",
            "heat_score": 37,
            "relevance_score": 35,
            "member_count": 3,
            "source_count": 2,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "美国，特朗普北约，峰会面临风险", "summary": "美国，特朗普北约，峰会面临风险"},
                {"title": "US, Trump-NATO summit at risk", "summary": "US, Trump-NATO summit at risk"},
            ],
            "event_card": {
                "what_happened": "美国，特朗普北约，峰会面临风险",
                "what_happened_zh": "美国，特朗普北约，峰会面临风险",
                "primary_sources": [{"source": "路透社", "title": "US, Trump-NATO summit at risk", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "US, Trump-NATO summit at risk", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "美国，特朗普北约，峰会面临风险", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        written = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="written")

        self.assertEqual(title, "特朗普北约峰会面临风险")
        self.assertEqual(representative_title, "特朗普北约峰会面临风险")
        self.assertEqual(angle, "特朗普北约峰会面临风险。")
        self.assertIn("特朗普北约峰会面临风险", spoken["script_title"])
        self.assertIn("特朗普北约峰会面临风险", spoken["hook"])
        self.assertIn("特朗普北约峰会面临风险", spoken["main_sections"][0]["section_title"])
        self.assertIn("特朗普北约峰会面临风险", written["title"])
        self.assertIn("特朗普北约峰会面临风险", written["body_sections"][0]["section_title"])
        self.assertNotIn("美国，特朗普北约", spoken["script_title"])
        self.assertNotIn("美国，特朗普北约", written["title"])

    def test_actor_stacked_title_rewriter_flows_into_spoken_and_written_surfaces(self):
        event = {
            "event_title": "特朗普北约美中峰会",
            "event_title_zh": "特朗普北约美中峰会",
            "representative_title": "特朗普北约美中峰会",
            "representative_title_zh": "特朗普北约美中峰会",
            "summary_material": "特朗普北约美中峰会",
            "summary_material_zh": "特朗普北约美中峰会",
            "category": "geopolitics",
            "heat_score": 33,
            "relevance_score": 55,
            "member_count": 6,
            "source_count": 6,
            "sources": ["Reuters", "AP News"],
            "members": [
                {"title": "特朗普北约美中峰会", "summary": "特朗普北约美中峰会"},
                {"title": "美国峰会中国", "summary": "美国峰会中国"},
                {"title": "特朗普北约美国", "summary": "北约美国"},
            ],
            "event_card": {
                "what_happened": "特朗普北约美中峰会",
                "what_happened_zh": "特朗普北约美中峰会",
                "primary_sources": [{"source": "路透社", "title": "特朗普北约美中峰会", "url": "https://example.com/a"}],
                "raw_members": [
                    {"source": "路透社", "title": "特朗普北约美中峰会", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "美国峰会中国", "url": "https://example.com/b"},
                ],
            },
        }

        title, representative_title, angle = news_script_demo.build_event_angle(event)
        spoken = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="spoken")
        written = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="written")

        self.assertEqual(title, "特朗普北约峰会聚焦美中议题")
        self.assertEqual(representative_title, "特朗普北约峰会聚焦美中议题")
        self.assertEqual(angle, "特朗普北约峰会聚焦美中议题。")
        self.assertIn("特朗普北约峰会聚焦美中议题", spoken["script_title"])
        self.assertIn("特朗普北约峰会聚焦美中议题", spoken["hook"])
        self.assertIn("特朗普北约峰会聚焦美中议题", spoken["main_sections"][0]["section_title"])
        self.assertIn("特朗普北约峰会聚焦美中议题", written["title"])
        self.assertIn("特朗普北约峰会聚焦美中议题", written["body_sections"][0]["section_title"])
        self.assertNotIn("特朗普北约美中峰会", spoken["script_title"])
        self.assertNotIn("特朗普北约美中峰会", written["title"])

    def test_source_note_skips_placeholder_source_names(self):
        events = [{
            "sources": ["媒体来源", "未知来源", "路透社"],
            "event_card": {
                "primary_sources": [
                    {"source": "媒体来源", "url": "https://example.com/a"},
                    {"source": "美联社", "url": "https://example.com/b"},
                ]
            },
        }]

        spoken_note = news_script_demo.build_source_note(events, mode="spoken")
        written_note = news_script_demo.build_source_note(events, mode="written")

        self.assertEqual(spoken_note, "口播来源说明：本轮内容参考了 路透社、美联社 等来源。")
        self.assertEqual(written_note, "来源说明：本轮内容参考了 路透社、美联社 等来源。")

    def test_render_written_script_keeps_source_note_label(self):
        event = {
            "event_title": "美国批准台湾导弹方案",
            "event_title_zh": "美国批准台湾导弹方案",
            "representative_title": "美国批准台湾导弹方案",
            "representative_title_zh": "美国批准台湾导弹方案",
            "summary_material": "美国在中国施压背景下批准面向台湾的导弹方案",
            "summary_material_zh": "美国在中国施压背景下批准面向台湾的导弹方案",
            "category": "military",
            "heat_score": 29,
            "relevance_score": 38,
            "member_count": 2,
            "source_count": 2,
            "sources": ["路透社", "美联社"],
            "members": [{"title": "美国批准台湾导弹方案", "summary": "美国在中国施压背景下批准面向台湾的导弹方案"}],
            "event_card": {
                "what_happened": "美国在中国施压背景下批准面向台湾的导弹方案",
                "what_happened_zh": "美国在中国施压背景下批准面向台湾的导弹方案",
                "summary_zh": "美国在中国施压背景下批准面向台湾的导弹方案",
                "primary_sources": [
                    {"source": "路透社", "title": "美国批准台湾导弹方案", "url": "https://example.com/a"},
                    {"source": "美联社", "title": "台湾获批导弹方案", "url": "https://example.com/b"},
                ],
                "raw_members": [
                    {"source": "路透社", "title": "美国批准台湾导弹方案", "url": "https://example.com/a"},
                ],
            },
        }

        script = news_script_demo.build_script([event], news_demo.DEFAULT_TOPICS, script_limit=1, mode="written")
        rendered = news_script_demo.render_written_script_text(script)

        self.assertIn("\n来源说明：本轮内容参考了 路透社、美联社 等来源。\n", f"\n{rendered}\n")
        self.assertIn("小红书标题候选：", rendered)
        self.assertIn("开头模板：", rendered)
        self.assertIn("推荐话题：", rendered)
        self.assertIn("起笔句：美国批准台湾导弹方案。", rendered)
        self.assertNotIn("��源说明", rendered)

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_cli_json_outputs_spoken_shape(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        with patch("sys.argv", ["news_script_demo.py", "--limit", "5", "--script-limit", "2", "--topics", "politics,military", "--json"]):
            from io import StringIO
            import sys

            old_stdout = sys.stdout
            sys.stdout = StringIO()
            try:
                rc = news_script_demo.main()
                payload = json.loads(sys.stdout.getvalue())
            finally:
                sys.stdout = old_stdout

        self.assertEqual(rc, 0)
        self.assertEqual(payload["mode"], "spoken")
        self.assertEqual(payload["meta"]["generated_from"], "event/event_card")
        self.assertEqual(payload["meta"]["section_count"], 2)
        self.assertEqual(payload["meta"]["topics"], ["politics", "military"])
        self.assertEqual(payload["meta"]["language"], "zh-CN")
        self.assertEqual(payload["meta"]["mode"], "spoken")
        self.assertEqual(payload["meta"]["video_script_schema"], news_script_demo.VIDEO_SCRIPT_SCHEMA_VERSION)
        self.assertEqual(payload["meta"]["downstream_handoff_schema"], news_script_demo.DOWNSTREAM_HANDOFF_SCHEMA_VERSION)
        self.assertEqual(len(payload["main_sections"]), 2)
        self.assertIn("source_note", payload)
        self.assertIn("video_script", payload)
        self.assertIn("downstream_handoff", payload)
        self.assertEqual(payload["video_script"]["schema_version"], news_script_demo.VIDEO_SCRIPT_SCHEMA_VERSION)
        self.assertEqual(len(payload["video_script"]["story_segments"]), 2)
        self.assertEqual(payload["downstream_handoff"]["branches"]["video_script"]["package"], payload["video_script"])
        self.assertEqual(payload["downstream_handoff"]["branches"]["xiaohongshu_written_draft"]["package"]["schema_version"], news_script_demo.WRITTEN_DRAFT_SCHEMA_VERSION)
        self.assertIsInstance(payload["references"], list)

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_cli_json_outputs_written_shape(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        with patch("sys.argv", ["news_script_demo.py", "--limit", "5", "--script-limit", "2", "--mode", "written", "--topics", "politics,military", "--json"]):
            from io import StringIO
            import sys

            old_stdout = sys.stdout
            sys.stdout = StringIO()
            try:
                rc = news_script_demo.main()
                payload = json.loads(sys.stdout.getvalue())
            finally:
                sys.stdout = old_stdout

        self.assertEqual(rc, 0)
        self.assertEqual(payload["mode"], "written")
        self.assertEqual(payload["meta"]["generated_from"], "event/event_card")
        self.assertEqual(payload["meta"]["section_count"], 2)
        self.assertEqual(payload["meta"]["topics"], ["politics", "military"])
        self.assertEqual(payload["meta"]["language"], "zh-CN")
        self.assertEqual(payload["meta"]["mode"], "written")
        self.assertEqual(payload["meta"]["written_draft_schema"], news_script_demo.WRITTEN_DRAFT_SCHEMA_VERSION)
        self.assertEqual(payload["meta"]["downstream_handoff_schema"], news_script_demo.DOWNSTREAM_HANDOFF_SCHEMA_VERSION)
        self.assertEqual(len(payload["body_sections"]), 2)
        self.assertEqual(len(payload["title_options"]), 3)
        self.assertIn("opening_template", payload)
        self.assertIn("interaction_prompt", payload)
        self.assertTrue(all(tag.startswith("#") for tag in payload["hashtags"]))
        self.assertIn("hook", payload["body_sections"][0])
        self.assertIn("support_line", payload["body_sections"][0])
        self.assertIn("follow_line", payload["body_sections"][0])
        self.assertIn("source_note", payload)
        self.assertIn("downstream_handoff", payload)
        self.assertEqual(payload["downstream_handoff"]["branches"]["video_script"]["package_schema_version"], news_script_demo.VIDEO_SCRIPT_SCHEMA_VERSION)
        self.assertEqual(payload["downstream_handoff"]["branches"]["xiaohongshu_written_draft"]["package"]["body_sections"], payload["body_sections"])
        self.assertIsInstance(payload["references"], list)

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_cli_output_dir_writes_payload_handoff_and_branch_artifacts(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch("sys.argv", [
                "news_script_demo.py",
                "--limit", "5",
                "--script-limit", "2",
                "--topics", "politics,military",
                "--json",
                "--output-dir", tmpdir,
            ]):
                from io import StringIO
                import sys

                old_stdout = sys.stdout
                sys.stdout = StringIO()
                try:
                    rc = news_script_demo.main()
                    payload = json.loads(sys.stdout.getvalue())
                finally:
                    sys.stdout = old_stdout

            self.assertEqual(rc, 0)
            root = Path(tmpdir)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            payload_from_file = json.loads((root / manifest["files"]["payload_json"]).read_text(encoding="utf-8"))
            handoff_from_file = json.loads((root / manifest["files"]["downstream_handoff_json"]).read_text(encoding="utf-8"))
            bridge_from_file = json.loads((root / manifest["files"]["event_bridge_json"]).read_text(encoding="utf-8"))
            written_branch = json.loads((root / manifest["files"]["written_branch_json"]).read_text(encoding="utf-8"))
            video_branch = json.loads((root / manifest["files"]["video_branch_json"]).read_text(encoding="utf-8"))
            rendered_text = (root / manifest["files"]["payload_text"]).read_text(encoding="utf-8")

            self.assertEqual(manifest["schema_version"], news_script_demo.ARTIFACT_BUNDLE_SCHEMA_VERSION)
            self.assertEqual(manifest["primary_mode"], "spoken")
            self.assertEqual(manifest["topics"], ["politics", "military"])
            self.assertEqual(payload_from_file, payload)
            self.assertEqual(handoff_from_file, payload["downstream_handoff"])
            self.assertEqual(bridge_from_file, payload["downstream_handoff"]["event_bridge"])
            self.assertEqual(written_branch, payload["downstream_handoff"]["branches"]["xiaohongshu_written_draft"]["package"])
            self.assertEqual(video_branch, payload["downstream_handoff"]["branches"]["video_script"]["package"])
            self.assertEqual(rendered_text, news_script_demo.render_script_text(payload) + "\n")


if __name__ == "__main__":
    unittest.main()
