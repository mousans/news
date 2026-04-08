import json
import re
import unittest
from unittest.mock import patch

import news_demo


FEED_XML = """<?xml version='1.0' encoding='UTF-8'?>
<rss><channel>
  <item>
    <title>US approves new missile package for Taiwan amid China pressure - Reuters</title>
    <link>https://example.com/a1</link>
    <description>US approves missile package for Taiwan after summit pressure from China.</description>
    <pubDate>Tue, 11 Mar 2026 10:00:00 GMT</pubDate>
    <source>Reuters</source>
  </item>
  <item>
    <title>Taiwan wins US missile package approval as China pressure grows - AP</title>
    <link>https://example.com/a2</link>
    <description>Taiwan secures US missile package approval amid renewed pressure from China.</description>
    <pubDate>Tue, 11 Mar 2026 09:00:00 GMT</pubDate>
    <source>AP News</source>
  </item>
  <item>
    <title>Israel launches new strike after border warning</title>
    <link>https://example.com/b1</link>
    <description>Israel launches strike near border after warning, officials said.</description>
    <pubDate>Tue, 11 Mar 2026 08:00:00 GMT</pubDate>
    <source>BBC</source>
  </item>
  <item>
    <title>Parliament election vote faces cabinet split</title>
    <link>https://example.com/c1</link>
    <description>Government election dispute widens after cabinet split and parliament vote.</description>
    <pubDate>Tue, 11 Mar 2026 07:00:00 GMT</pubDate>
    <source>Reuters</source>
  </item>
</channel></rss>
"""


def make_cluster_item(title: str, summary: str, source: str = "Reuters", source_domain: str = "reuters.com", rank_score: int = 80) -> dict:
    return {
        "title": title,
        "summary": summary,
        "source": source,
        "source_domain": source_domain,
        "published_ts": 1,
        "event_signal": news_demo.event_signal(title, summary),
        "rank_score": rank_score,
        "admitted": True,
        "event_signature_tokens": news_demo.event_signature_tokens(title, summary),
        "title_norm": news_demo.title_norm(title),
        "quality_penalty": 0,
        "classify": {"military": 0, "geopolitics": 1, "politics": 0},
        "feed_category": "geopolitics",
    }



def make_scored_event_member(
    cluster_id: str,
    title: str,
    summary: str,
    *,
    category: str = "military",
    source: str = "Reuters",
    source_domain: str = "reuters.com",
    rank_score: int = 80,
    heat_score: int = 40,
    relevance_score: int = 38,
) -> dict:
    topics = ["military", "geopolitics"] if category == "military" else ["geopolitics"]
    return {
        "cluster_id": cluster_id,
        "title": title,
        "summary": summary,
        "source": source,
        "source_domain": source_domain,
        "url": f"https://example.com/{cluster_id}/{abs(hash((title, source))) % 100000}",
        "published_ts": 1,
        "event_signal": news_demo.event_signal(title, summary),
        "rank_score": rank_score,
        "heat_score": heat_score,
        "relevance_score": relevance_score,
        "category": category,
        "topics_active": topics,
        "admitted": True,
        "gate_reason": "passed",
        "age_hours": 1.0,
        "cluster_signature": "|".join(news_demo.event_signature_tokens(title, summary)),
        "score_breakdown": {},
        "event_signature_tokens": news_demo.event_signature_tokens(title, summary),
        "title_norm": news_demo.title_norm(title),
        "quality_penalty": 0,
        "classify": {
            "military": 2 if category == "military" else 0,
            "geopolitics": 2 if category != "military" else 1,
            "politics": 0,
        },
        "feed_category": category if category in news_demo.SUPPORTED_TOPICS else "geopolitics",
    }


class NewsDemoTests(unittest.TestCase):
    def fake_fetch(self, url: str) -> str:
        if url in {feed for urls in news_demo.FEEDS.values() for feed in urls}:
            return FEED_XML
        raise AssertionError(f"unexpected url: {url}")

    @patch("news_demo.time.time", return_value=1773226800)  # 2026-03-11 11:00:00 GMT
    @patch("news_demo.fetch")
    def test_default_topics_return_event_objects_and_event_cards(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        events = news_demo.collect()

        self.assertEqual(news_demo.DEFAULT_TOPICS, ("military", "geopolitics"))
        self.assertEqual(len(events), 3)
        self.assertEqual(len(set(event["event_id"] for event in events)), 3)

        taiwan = next(event for event in events if "台湾" in event["event_title"])
        politics_like = next(event for event in events if "议会" in event["representative_title"])

        self.assertEqual(taiwan["event_id"], "c001")
        self.assertEqual(taiwan["topics_active"], ["military", "geopolitics"])
        self.assertGreaterEqual(taiwan["member_count"], 2)
        self.assertGreaterEqual(taiwan["source_count"], 2)
        self.assertGreaterEqual(taiwan["relevance_score"], news_demo.DEFAULT_MIN_RELEVANCE_SCORE)
        self.assertGreaterEqual(taiwan["heat_score"], news_demo.DEFAULT_MIN_HEAT_SCORE)
        self.assertEqual(taiwan["gate_reason"], "passed")
        self.assertIn("what_happened", taiwan["event_card"])
        self.assertIn("what_happened_zh", taiwan["event_card"])
        self.assertIn("summary_zh", taiwan["event_card"])
        self.assertIn("primary_sources", taiwan["event_card"])
        self.assertIn("event_title_zh", taiwan)
        self.assertIn("representative_title_zh", taiwan)
        self.assertIn("summary_material_zh", taiwan)
        self.assertEqual(taiwan["event_card"]["schema_version"], "event-card/v2")
        self.assertEqual(taiwan["event_card"]["card_type"], "event_card")
        self.assertEqual(taiwan["event_card"]["event_id"], taiwan["event_id"])
        self.assertEqual(taiwan["event_card"]["category"], taiwan["category"])
        self.assertEqual(taiwan["event_card"]["topics_active"], taiwan["topics_active"])
        self.assertTrue(taiwan["event_card"]["event_key"])
        self.assertEqual(taiwan["event_card"]["representative_url"], taiwan["representative_url"])
        self.assertEqual(taiwan["event_card"]["coverage"]["member_count"], taiwan["member_count"])
        self.assertEqual(taiwan["event_card"]["coverage"]["source_count"], taiwan["source_count"])
        self.assertEqual(taiwan["event_card"]["coverage"]["primary_source_count"], len(taiwan["event_card"]["primary_sources"]))
        self.assertEqual(taiwan["event_card"]["content_brief"]["headline_seed"], taiwan["event_card"]["event_title"])
        self.assertEqual(taiwan["event_card"]["content_brief"]["summary_seed"], taiwan["event_card"]["summary"])
        self.assertEqual(
            taiwan["event_card"]["content_brief"]["supporting_points"],
            [source["title"] for source in taiwan["event_card"]["primary_sources"][:3]],
        )
        self.assertTrue(taiwan["event_card"]["keywords"])
        self.assertTrue(any("导弹" in kw or "台湾" in kw for kw in taiwan["event_card"]["keywords"]))
        self.assertGreaterEqual(len(taiwan["event_card"]["raw_members"]), 2)
        self.assertFalse(re.search(r"[A-Za-z]", taiwan["event_title_zh"]))
        self.assertFalse(re.search(r"[A-Za-z]", taiwan["event_card"]["what_happened_zh"]))
        self.assertFalse(re.search(r"[A-Za-z]", taiwan["event_title"]))
        self.assertFalse(re.search(r"[A-Za-z]", taiwan["event_card"]["what_happened"]))

        self.assertFalse(politics_like["admitted"])
        self.assertIn("rel<", politics_like["gate_reason"])

    def test_event_card_contract_exposes_axis_and_downstream_brief_fields(self):
        scored = [
            make_scored_event_member(
                "c901",
                "Israel military says launching new wave of strikes across Iran",
                "Israel launches a new wave of strikes across Iran.",
                rank_score=96,
                heat_score=46,
                relevance_score=42,
            ),
            make_scored_event_member(
                "c901",
                "Israel launches new strikes across Iran",
                "Israeli strikes across Iran expand overnight.",
                source="AP News",
                source_domain="apnews.com",
                rank_score=92,
                heat_score=44,
                relevance_score=40,
            ),
        ]

        event = news_demo.build_events(scored)[0]
        card = event["event_card"]

        self.assertEqual(card["schema_version"], "event-card/v2")
        self.assertEqual(card["event_id"], "c901")
        self.assertEqual(card["event_key"], "military_attack|以色列|打击|伊朗")
        self.assertEqual(card["axis_core_terms"], ["以色列", "打击", "伊朗"])
        self.assertEqual(card["source_names"], ["路透社", "美联社"])
        self.assertEqual(
            card["coverage"],
            {"member_count": 2, "source_count": 2, "primary_source_count": 2},
        )
        self.assertEqual(card["content_brief"]["headline_seed"], "以色列对伊朗发动新一轮打击")
        self.assertEqual(card["content_brief"]["angle_seed"], "以色列对伊朗发动新一轮打击")
        self.assertEqual(card["content_brief"]["summary_seed"], card["summary"])
        self.assertEqual(card["content_brief"]["keywords"], card["keywords"])
        self.assertEqual(card["content_brief"]["source_names"], card["source_names"])
        self.assertEqual(
            card["content_brief"]["supporting_points"],
            ["以色列对伊朗发动新一轮打击", "以色列对伊朗发动新一轮打击"],
        )
        self.assertIn("以色列", card["keywords"])
        self.assertIn("伊朗", card["keywords"])
        self.assertEqual(card["representative_source"], "路透社")

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_explicit_topics_can_enable_politics_event_axis(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        events = news_demo.collect(topics=("politics",))

        self.assertEqual(len(events), 3)
        politics_event = next(event for event in events if "议会" in event["representative_title"])
        self.assertEqual(politics_event["category"], "politics")
        self.assertEqual(politics_event["topics_active"], ["politics"])
        self.assertGreaterEqual(politics_event["relevance_score"], news_demo.DEFAULT_MIN_RELEVANCE_SCORE)

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_explicit_thresholds_change_event_gate(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        events = news_demo.collect(min_relevance=100, min_heat=40)

        self.assertEqual(len(events), 3)
        self.assertTrue(all(not event["admitted"] for event in events))
        self.assertTrue(any("rel<100" in event["gate_reason"] or "heat<40" in event["gate_reason"] for event in events))

    def test_parse_topics_arg_rejects_unknown_topic(self):
        with self.assertRaises(ValueError):
            news_demo.parse_topics_arg("military,finance")

    @patch("news_demo.urllib.request.urlopen")
    def test_translation_local_mode_skips_remote_calls(self, mock_urlopen):
        from pathlib import Path
        Path("/tmp/news_demo_translation_cache_test_local_case.json").unlink(missing_ok=True)
        news_demo.configure_translation(mode="local", remote_limit=5, budget_ms=5000, cache_path="/tmp/news_demo_translation_cache_test_local_case.json")
        out = news_demo.translate_text_base("US approves new missile package for Taiwan")

        self.assertTrue(out)
        mock_urlopen.assert_not_called()

    @patch("news_demo.urllib.request.urlopen")
    def test_translation_remote_limit_zero_blocks_remote_calls(self, mock_urlopen):
        from pathlib import Path
        Path("/tmp/news_demo_translation_cache_test_zero_case.json").unlink(missing_ok=True)
        news_demo.configure_translation(mode="hybrid", remote_limit=0, budget_ms=5000, cache_path="/tmp/news_demo_translation_cache_test_zero_case.json")
        out = news_demo.translate_text_base("Israel launches new strike after border warning")

        self.assertTrue(out)
        mock_urlopen.assert_not_called()

    @patch("news_demo.urllib.request.urlopen")
    def test_translation_remote_limit_caps_calls(self, mock_urlopen):
        class FakeResp:
            def __enter__(self):
                return self
            def __exit__(self, exc_type, exc, tb):
                return False
            def read(self):
                return json.dumps({"responseData": {"translatedText": "这是远端翻译结果"}}).encode("utf-8")

        from pathlib import Path
        Path("/tmp/news_demo_translation_cache_test_limit_case.json").unlink(missing_ok=True)
        mock_urlopen.return_value = FakeResp()
        news_demo.configure_translation(mode="hybrid", remote_limit=1, budget_ms=5000, remote_timeout=0.5, cache_path="/tmp/news_demo_translation_cache_test_limit_case.json")

        first = news_demo.translate_text_base("First remote text")
        second = news_demo.translate_text_base("Second remote text")

        self.assertIn("远端翻译结果", first)
        self.assertTrue(second)
        self.assertEqual(mock_urlopen.call_count, 1)

    def test_chineseize_source_name_avoids_placeholder_media_source(self):
        self.assertEqual(news_demo.chineseize_source_name("Reuters"), "路透社")
        self.assertEqual(news_demo.chineseize_source_name("news.google.com"), "谷歌新闻")
        self.assertEqual(news_demo.chineseize_source_name(""), "未知来源")

    def test_build_event_title_prefers_member_title_over_generic_or_polluted_titles(self):
        cluster_items = [
            {
                "title": "Geopolitics update",
                "summary": "",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 0,
                "rank_score": 82,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "US-China trade talks open in Paris, paving the way for Trump-Xi summit - AP News",
                "summary": "Trade talks open in Paris, paving the way for a Trump-Xi summit.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "event_signal": 3,
                "rank_score": 71,
                "published_ts": 2,
                "admitted": True,
            },
            {
                "title": "US-China summit | 2026-03-16 | Example News",
                "summary": "",
                "source": "Example News",
                "source_domain": "example.com",
                "event_signal": 1,
                "rank_score": 70,
                "published_ts": 3,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)
        title = news_demo.build_event_title(representative, cluster_items)

        self.assertIn("US-China trade talks open in Paris", title)
        self.assertNotIn("Geopolitics update", title)
        self.assertNotIn("2026-03-16", title)
        self.assertNotIn("AP News", title)

    def test_choose_representative_item_penalizes_generic_member_when_stronger_title_exists(self):
        cluster_items = [
            {
                "title": "Military update",
                "summary": "Iran warns destroyer near Hormuz.",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 2,
                "rank_score": 100,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "Iran warns destroyer near Hormuz - AP News",
                "summary": "Iran warns destroyer near Hormuz.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "event_signal": 2,
                "rank_score": 72,
                "published_ts": 2,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)

        self.assertIn("Iran warns destroyer near Hormuz", representative["title"])
        self.assertNotEqual(representative["title"], "Military update")

    def test_build_event_title_recovers_short_summary_signal_before_generic_fallback(self):
        cluster_items = [
            {
                "title": "Military update",
                "summary": "Iran warns destroyer near Hormuz.",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 2,
                "rank_score": 88,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "Defense briefing",
                "summary": "US warship tracks Hormuz route.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "event_signal": 1,
                "rank_score": 83,
                "published_ts": 2,
                "admitted": True,
            },
            {
                "title": "World news",
                "summary": "Hormuz naval standoff deepens.",
                "source": "BBC",
                "source_domain": "bbc.com",
                "event_signal": 1,
                "rank_score": 81,
                "published_ts": 3,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)
        title = news_demo.build_event_title(representative, cluster_items)

        self.assertEqual(title, "Iran warns destroyer near Hormuz")
        self.assertNotIn("Military update", title)
        self.assertNotIn("Defense briefing", title)
        self.assertNotIn("World news", title)

    def test_military_title_recovery_uses_summary_signal_and_action_pattern(self):
        cluster_items = [
            {
                "title": "Military update",
                "summary": "Israel military says launching new wave of strikes across Iran.",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 2,
                "rank_score": 90,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "Defense briefing",
                "summary": "U.S., Israeli military strikes continue across Iran over the weekend.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "event_signal": 2,
                "rank_score": 84,
                "published_ts": 2,
                "admitted": True,
            },
            {
                "title": "World update",
                "summary": "Iran has fired hundreds of missiles and drones in retaliation.",
                "source": "BBC",
                "source_domain": "bbc.com",
                "event_signal": 2,
                "rank_score": 81,
                "published_ts": 3,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)
        title = news_demo.build_event_title(representative, cluster_items)
        title_zh = news_demo.chineseize_title(title, source=representative["source"], fallback="军事事件跟进")
        rescue_zh = news_demo.recover_military_cn_title(
            [item["title"] for item in cluster_items] + [item["summary"] for item in cluster_items],
            fallback="",
        )

        self.assertIn("strikes across Iran", title)
        self.assertEqual(title_zh, "以色列对伊朗发动新一轮打击")
        self.assertEqual(rescue_zh, "以色列对伊朗发动新一轮打击")
        self.assertNotEqual(title_zh, "军事事件跟进")
        self.assertIn("打击", title_zh)
        self.assertIn("伊朗", title_zh)


    def test_recover_military_title_promotes_subject_action_surface_when_target_repeats(self):
        materials = [
            "以色列发动新一轮打击",
            "Israel military says launching new wave of strikes across Iran.",
            "Israeli military strikes continue across Iran over the weekend.",
        ]

        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertEqual(rescue, "以色列对伊朗发动新一轮打击")
        self.assertNotEqual(rescue, "以色列发动新一轮打击")

    def test_recover_military_title_keeps_subject_action_surface_when_target_evidence_is_oneoff(self):
        materials = [
            "以色列发动新一轮打击",
            "Israel military says launching new wave of strikes across Iran.",
            "Missiles were fired in retaliation.",
        ]

        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertEqual(rescue, "以色列发动新一轮打击")
        self.assertNotIn("对伊朗", rescue)

    def test_recover_military_title_upgrades_us_subject_only_attack_when_us_dot_surface_has_target_consensus(self):
        materials = [
            "美国发动新一轮打击",
            "U.S. launches new wave of strikes on Iran.",
            "U.S. military strikes on Iran continue overnight.",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertIn("美国发动新一轮打击", candidates)
        self.assertIn("美国对伊朗发动新一轮打击", candidates)
        self.assertIn("美国对伊朗持续打击", candidates)
        self.assertEqual(rescue, "美国对伊朗发动新一轮打击")
        self.assertTrue(news_demo.should_prefer_military_rescue_title("美国发动新一轮打击", rescue))

    def test_should_prefer_military_rescue_title_for_same_axis_target_backed_specificity_upgrade(self):
        materials = [
            "美国对伊朗持续打击",
            "U.S. launches new wave of strikes on Iran.",
            "U.S. military strikes on Iran continue overnight.",
        ]

        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertEqual(rescue, "美国对伊朗发动新一轮打击")
        self.assertTrue(news_demo.should_prefer_military_rescue_title("美国对伊朗持续打击", rescue))
        self.assertFalse(news_demo.should_prefer_military_rescue_title(rescue, "美国对伊朗持续打击"))

    def test_recover_military_title_demotes_mixed_actor_subject_only_attack_to_stable_axis_phrase(self):
        materials = [
            "乌克兰发动新一轮打击",
            "Ukraine launches new wave of strikes.",
            "Russia says Ukrainian strikes continue overnight.",
            "乌克兰袭击仍在继续",
            "Russia attacks continue as Ukrainian forces launch overnight drones.",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertIn("乌克兰发动新一轮打击", candidates)
        self.assertIn("俄罗斯打击持续", candidates)
        self.assertEqual(rescue, "俄乌军事局势持续紧张")
        self.assertNotEqual(rescue, "乌克兰发动新一轮打击")
        self.assertNotIn("新一轮打击", rescue)

    def test_recover_military_title_uses_location_backed_mixed_axis_phrase_for_hormuz_cluster(self):
        materials = [
            "Military update",
            "Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz.",
            "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran.",
            "US warship tracks Hormuz route after attacks on Iran.",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertIn("以色列对伊朗发动新一轮打击", candidates)
        self.assertIn("中国对伊朗打击", candidates)
        self.assertIn("美国对伊朗打击", candidates)
        self.assertEqual(rescue, "霍尔木兹海峡军事局势持续紧张")
        self.assertNotEqual(rescue, "以色列发动新一轮打击")
        self.assertNotIn("打击", rescue)

    def test_recover_military_title_keeps_generic_fallback_when_hormuz_mixed_axis_support_is_too_thin(self):
        materials = [
            "Military update",
            "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran.",
            "US warship tracks Hormuz route.",
        ]

        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertEqual(rescue, "军事事件跟进")
        self.assertNotIn("中国打击", rescue)

    def test_recover_military_title_uses_low_signal_naval_consensus_before_generic_fallback(self):
        materials = [
            "Military update",
            "Iran warns destroyer near Hormuz.",
            "US warship tracks Hormuz route.",
            "Hormuz naval standoff deepens.",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertIn("霍尔木兹海峡海上对峙升级", candidates)
        self.assertEqual(rescue, "霍尔木兹海峡海上对峙升级")
        self.assertNotEqual(rescue, "军事事件跟进")
        self.assertIn("海上对峙", rescue)

    def test_recover_military_title_uses_low_signal_air_activity_consensus_before_generic_fallback(self):
        materials = [
            "Defense update",
            "China warplanes near Taiwan.",
            "China military aircraft near Taiwan.",
            "Taiwan tracks warplanes near median line.",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertIn("中国战机靠近台湾", candidates)
        self.assertIn("中国军机靠近台湾", candidates)
        self.assertIn("台湾追踪战机靠近中线", candidates)
        self.assertEqual(rescue, "中国对台军机活动持续")
        self.assertNotEqual(rescue, "军事事件跟进")
        self.assertIn("军机活动", rescue)

    def test_recover_military_title_keeps_generic_fallback_when_low_signal_air_evidence_is_too_thin(self):
        materials = [
            "Defense update",
            "Warplanes near Taiwan.",
            "Military aircraft near median line.",
        ]

        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertEqual(rescue, "军事事件跟进")

    def test_recover_military_title_uses_low_signal_exercise_consensus_before_generic_fallback(self):
        materials = [
            "Defense update",
            "China military drills around Taiwan continue.",
            "China military exercises near Taiwan continue.",
            "Military exercises around Taiwan continue.",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertIn("中国台海周边军事演习持续", candidates)
        self.assertIn("中国对台军事演习持续", candidates)
        self.assertIn("台海周边军事演习持续", candidates)
        self.assertEqual(rescue, "中国对台军事演习持续")
        self.assertNotEqual(rescue, "军事事件跟进")
        self.assertIn("军事演习", rescue)

    def test_recover_military_title_keeps_generic_fallback_when_low_signal_exercise_evidence_is_too_thin(self):
        materials = [
            "Defense update",
            "Military drills around Taiwan.",
            "Exercises near Taiwan.",
        ]

        rescue = news_demo.recover_military_cn_title(materials, fallback="军事事件跟进")

        self.assertEqual(rescue, "军事事件跟进")

    def test_build_events_cleans_dirty_military_numeric_and_action_fragments(self):
        cluster_items = [
            {
                "cluster_id": "cm001",
                "title": "Alert",
                "summary": "U.S., Israeli military strikes continue across Iran over the weekend.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "url": "https://example.com/m1",
                "published_ts": 2,
                "event_signal": 2,
                "rank_score": 92,
                "heat_score": 47,
                "relevance_score": 43,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm001",
                "score_breakdown": {},
            },
            {
                "cluster_id": "cm001",
                "title": "以军 3",
                "summary": "Israel military says launching new wave of strikes across Iran.",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "url": "https://example.com/m2",
                "published_ts": 1,
                "event_signal": 2,
                "rank_score": 88,
                "heat_score": 45,
                "relevance_score": 41,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm001",
                "score_breakdown": {},
            },
            {
                "cluster_id": "cm001",
                "title": "发动",
                "summary": "新一轮打击",
                "source": "BBC",
                "source_domain": "bbc.com",
                "url": "https://example.com/m3",
                "published_ts": 3,
                "event_signal": 1,
                "rank_score": 79,
                "heat_score": 39,
                "relevance_score": 36,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm001",
                "score_breakdown": {},
            },
        ]

        events = news_demo.build_events(cluster_items)
        event = events[0]
        materials = [item["title"] for item in cluster_items] + [item["summary"] for item in cluster_items]
        rescue = news_demo.recover_military_cn_title(materials, fallback="")
        candidates = news_demo._military_material_cn_candidates(materials)

        self.assertEqual(rescue, "以色列对伊朗发动新一轮打击")
        self.assertEqual(event["event_title"], "以色列对伊朗发动新一轮打击")
        self.assertEqual(event["representative_title"], "以色列对伊朗发动新一轮打击")
        self.assertIn("以色列对伊朗发动新一轮打击", candidates)
        self.assertIn("以军", candidates)
        self.assertNotIn("以军3", candidates)
        self.assertNotIn("称对伊朗", event["event_title"])
        self.assertNotIn("打击持续对伊朗", event["event_title"])

    def test_recover_military_title_drops_mixed_source_context_entity_pile(self):
        materials = [
            "Military update",
            "Israel launches new wave of strikes across Iran as concerns rise over shipping through Strait of Hormuz",
            "China calls for restraint as Strait of Hormuz tensions deepen after attacks on Iran",
            "Shipping risk rises in the Strait of Hormuz after Israeli strikes across Iran",
            "新一轮打击",
        ]

        polluted_surface = news_demo.chineseize_text(materials[1], fallback="")
        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="")

        self.assertIn("霍尔木兹海峡", polluted_surface)
        self.assertIn("以色列对伊朗发动新一轮打击", candidates)
        self.assertEqual(rescue, "以色列对伊朗发动新一轮打击")
        self.assertNotIn("霍尔木兹海峡", rescue)
        self.assertNotIn("中国", rescue)

    def test_numeric_fragmentary_military_surface_detection_marks_live_feed_scraps(self):
        self.assertTrue(news_demo._is_numeric_fragmentary_military_surface("31打击。以色列"))
        self.assertTrue(news_demo._is_numeric_fragmentary_military_surface("17美国以色列打击"))
        self.assertTrue(news_demo._is_numeric_fragmentary_military_surface("4新一轮。升级打击"))
        self.assertFalse(news_demo._is_numeric_fragmentary_military_surface("以色列发动新一轮打击"))
        self.assertTrue(news_demo._is_dirty_military_cn_candidate("31打击。以色列"))
        self.assertTrue(news_demo._is_dirty_military_cn_candidate("4新一轮。升级打击"))
        self.assertEqual(news_demo._normalize_fragmentary_military_attack_surface("4新一轮。升级打击打击"), "新一轮打击")

    def test_build_events_replaces_numeric_fragmentary_live_feed_military_titles_with_safe_fallback(self):
        cluster_items = [
            {
                "cluster_id": "cm-live-noise",
                "title": "31打击。以色列",
                "summary": "乌克兰打击",
                "source": "Al Jazeera",
                "source_domain": "aljazeera.com",
                "url": "https://example.com/live-noise-1",
                "published_ts": 3,
                "event_signal": 2,
                "rank_score": 97,
                "heat_score": 46,
                "relevance_score": 44,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm-live-noise",
                "score_breakdown": {},
            },
            {
                "cluster_id": "cm-live-noise",
                "title": "17美国以色列打击",
                "summary": "17美国-以色列打击",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "url": "https://example.com/live-noise-2",
                "published_ts": 2,
                "event_signal": 2,
                "rank_score": 95,
                "heat_score": 45,
                "relevance_score": 43,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm-live-noise",
                "score_breakdown": {},
            },
            {
                "cluster_id": "cm-live-noise",
                "title": "打击",
                "summary": "打击",
                "source": "BBC",
                "source_domain": "bbc.com",
                "url": "https://example.com/live-noise-3",
                "published_ts": 1,
                "event_signal": 1,
                "rank_score": 88,
                "heat_score": 41,
                "relevance_score": 38,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm-live-noise",
                "score_breakdown": {},
            },
        ]

        events = news_demo.build_events(cluster_items)
        event = events[0]

        self.assertTrue(event["had_numeric_fragmentary_military_surface"])
        self.assertEqual(event["event_title"], "军事事件跟进")
        self.assertEqual(event["representative_title"], "军事事件跟进")
        self.assertNotIn("31打击。以色列", event["event_title"])
        self.assertNotIn("17美国以色列打击", event["event_title"])

    def test_build_events_replaces_numeric_qualifier_attack_fragment_with_rescue_title(self):
        cluster_items = [
            {
                "cluster_id": "cm-live-qualifier-noise",
                "title": "4新一轮。升级打击",
                "summary": "4新一轮。升级打击",
                "source": "Facebook",
                "source_domain": "facebook.com",
                "url": "https://example.com/live-qualifier-noise-1",
                "published_ts": 3,
                "event_signal": 2,
                "rank_score": 97,
                "heat_score": 47,
                "relevance_score": 45,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm-live-qualifier-noise",
                "score_breakdown": {},
            },
            {
                "cluster_id": "cm-live-qualifier-noise",
                "title": "以色列对伊朗发动新一轮打击",
                "summary": "以色列对伊朗发动新一轮打击，相关行动仍在继续。",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "url": "https://example.com/live-qualifier-noise-2",
                "published_ts": 2,
                "event_signal": 3,
                "rank_score": 95,
                "heat_score": 46,
                "relevance_score": 44,
                "category": "military",
                "topics_active": ["military", "geopolitics"],
                "admitted": True,
                "gate_reason": "passed",
                "age_hours": 1.0,
                "cluster_signature": "cm-live-qualifier-noise",
                "score_breakdown": {},
            },
        ]

        events = news_demo.build_events(cluster_items)
        event = events[0]

        self.assertIn("以色列对伊朗发动新一轮打击", event["event_title"])
        self.assertIn("以色列对伊朗发动新一轮打击", event["representative_title"])
        self.assertNotIn("4新一轮。升级打击", event["event_title"])
        self.assertFalse(news_demo._is_dirty_military_cn_candidate(event["event_title"]))

    def test_recover_military_title_prefers_repeated_israeli_strike_axis_over_context_actor_noise(self):
        materials = [
            "China urges calm as Israeli strikes across Iran continue",
            "Attacks on Iran continue for third day",
            "Strikes across Iran continue",
        ]

        candidates = news_demo._military_material_cn_candidates(materials)
        rescue = news_demo.recover_military_cn_title(materials, fallback="")

        self.assertIn("以色列对伊朗持续打击", candidates)
        self.assertEqual(rescue, "以色列对伊朗持续打击")
        self.assertNotIn("中国对伊朗", rescue)

    def test_multilingual_cluster_prefers_coherent_cn_title_over_generic_and_live_noise(self):
        cluster_items = [
            {
                "title": "Military update",
                "summary": "China military flights around Taiwan continue after drills.",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 2,
                "rank_score": 95,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "台海周边军事飞行持续 台防务部门称异常架次增加",
                "summary": "台海周边军事飞行持续，异常架次增加。",
                "source": "联合早报",
                "source_domain": "zaobao.com",
                "event_signal": 3,
                "rank_score": 76,
                "published_ts": 2,
                "admitted": True,
            },
            {
                "title": "Taiwan live updates",
                "summary": "Latest live coverage and photos.",
                "source": "BBC",
                "source_domain": "bbc.com",
                "event_signal": 0,
                "rank_score": 92,
                "published_ts": 3,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)
        title = news_demo.build_event_title(representative, cluster_items)

        self.assertEqual(representative["title"], "台海周边军事飞行持续 台防务部门称异常架次增加")
        self.assertEqual(title, "台海周边军事飞行持续 台防务部门称异常架次增加")
        self.assertTrue(news_demo.looks_like_low_quality_title_candidate("Taiwan live updates", source="BBC", summary="Latest live coverage and photos."))
        self.assertGreater(
            news_demo.candidate_cluster_support_score("台海周边军事飞行持续 台防务部门称异常架次增加", cluster_items, source="联合早报"),
            news_demo.candidate_cluster_support_score("Taiwan live updates", cluster_items, source="BBC"),
        )
        self.assertNotIn("Military update", title)
        self.assertNotIn("live updates", title)


    def test_build_clusters_splits_nearby_but_different_event_axes(self):
        trade_story = make_cluster_item(
            "Trump-Xi summit talks resume in Paris ahead of trade push",
            "Officials say trade talks resume in Paris ahead of a Trump-Xi summit.",
            source="Reuters",
            source_domain="reuters.com",
            rank_score=77,
        )
        protest_story = make_cluster_item(
            "Trump visit draws Paris protests before summit speech",
            "Paris braces for protests and security measures before Trump summit speech.",
            source="AP News",
            source_domain="apnews.com",
            rank_score=91,
        )
        cn_trade_story = make_cluster_item(
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎会谈开启后，峰会前景再次成为焦点。",
            source="联合早报",
            source_domain="zaobao.com",
            rank_score=79,
        )

        self.assertTrue(
            news_demo.cluster_match(trade_story["event_signature_tokens"], protest_story["event_signature_tokens"]),
            "legacy signature-only heuristic would consider these nearby enough to merge",
        )

        clusters, _cluster_sources, _cluster_feed_counts = news_demo.build_clusters([trade_story, protest_story, cn_trade_story])
        cluster_titles = {cluster_id: [item["title"] for item in members] for cluster_id, members in clusters.items()}

        self.assertEqual(len(clusters), 2)
        trade_cluster = next(
            members for members in clusters.values()
            if any("贸易谈判" in item["title"] or "trade push" in item["title"] for item in members)
        )
        trade_titles = {item["title"] for item in trade_cluster}
        self.assertIn("Trump-Xi summit talks resume in Paris ahead of trade push", trade_titles)
        self.assertIn("巴黎美中贸易谈判为峰会铺路", trade_titles)
        self.assertNotIn("Trump visit draws Paris protests before summit speech", trade_titles)

        representative = news_demo.choose_representative_item(trade_cluster)
        event_title = news_demo.build_event_title(representative, trade_cluster)
        self.assertNotIn("protests", event_title.lower())
        self.assertTrue(
            "trade" in event_title.lower() or any(term in event_title for term in ("贸易谈判", "会谈", "峰会"))
        )

    def test_cluster_membership_score_prefers_shared_trade_axis_over_nearby_visit_axis(self):
        trade_story = make_cluster_item(
            "Trump-Xi summit talks resume in Paris ahead of trade push",
            "Officials say trade talks resume in Paris ahead of a Trump-Xi summit.",
            source="Reuters",
            source_domain="reuters.com",
            rank_score=77,
        )
        protest_story = make_cluster_item(
            "Trump visit draws Paris protests before summit speech",
            "Paris braces for protests and security measures before Trump summit speech.",
            source="AP News",
            source_domain="apnews.com",
            rank_score=91,
        )
        cn_trade_story = make_cluster_item(
            "巴黎美中贸易谈判为峰会铺路",
            "巴黎会谈开启后，峰会前景再次成为焦点。",
            source="联合早报",
            source_domain="zaobao.com",
            rank_score=79,
        )

        self.assertGreater(
            news_demo.cluster_membership_score(cn_trade_story, [trade_story]),
            news_demo.cluster_membership_score(protest_story, [trade_story]),
        )
        self.assertGreater(
            news_demo.cluster_pair_match_score(trade_story, cn_trade_story),
            news_demo.cluster_pair_match_score(trade_story, protest_story),
        )

    def test_build_events_demotes_near_duplicate_iran_strike_axis_when_other_axis_is_available(self):
        scored = [
            make_scored_event_member(
                "c001",
                "Israel military says launching new wave of strikes across Iran",
                "Israel launches a new wave of strikes across Iran.",
                rank_score=96,
                heat_score=46,
                relevance_score=42,
            ),
            make_scored_event_member(
                "c001",
                "Israel launches new strikes across Iran",
                "Israeli strikes across Iran expand overnight.",
                source="AP News",
                source_domain="apnews.com",
                rank_score=92,
                heat_score=44,
                relevance_score=40,
            ),
            make_scored_event_member(
                "c002",
                "Israeli strikes across Iran continue for third day",
                "Attacks across Iran continue for a third day.",
                rank_score=93,
                heat_score=45,
                relevance_score=41,
            ),
            make_scored_event_member(
                "c002",
                "Attacks on Iran continue as Israeli military keeps pressure",
                "Israeli military keeps pressure on Iran as strikes continue.",
                source="BBC",
                source_domain="bbc.com",
                rank_score=90,
                heat_score=43,
                relevance_score=39,
            ),
            make_scored_event_member(
                "c003",
                "EU summit struggles over sanctions package",
                "EU leaders struggle to agree on a sanctions package at a summit.",
                category="geopolitics",
                source="Reuters",
                source_domain="reuters.com",
                rank_score=88,
                heat_score=40,
                relevance_score=38,
            ),
        ]

        events = news_demo.build_events(scored)
        naive_titles = [event["event_title"] for event in sorted(events, key=news_demo.event_sort_key, reverse=True)]
        diversified_titles = [event["event_title"] for event in events]

        self.assertIn("以色列对伊朗", naive_titles[0])
        self.assertIn("以色列对伊朗", naive_titles[1])
        self.assertIn("以色列对伊朗", diversified_titles[0])
        self.assertNotIn("以色列对伊朗", diversified_titles[1])
        self.assertIn("欧盟", diversified_titles[1])

    def test_build_events_keeps_distinct_same_axis_military_updates_when_meaningful_details_diverge(self):
        scored = [
            make_scored_event_member(
                "c101",
                "以色列打击伊朗核设施",
                "以色列打击伊朗核设施，相关迹象持续发酵。",
                rank_score=96,
                heat_score=46,
                relevance_score=42,
            ),
            make_scored_event_member(
                "c102",
                "以色列打击伊朗指挥中心",
                "以色列打击伊朗指挥中心，军方继续评估影响。",
                source="AP News",
                source_domain="apnews.com",
                rank_score=94,
                heat_score=45,
                relevance_score=41,
            ),
            make_scored_event_member(
                "c103",
                "欧盟制裁方案在峰会上遇阻",
                "欧盟制裁方案在峰会上遇阻，成员国仍在协调。",
                category="geopolitics",
                source="Reuters",
                source_domain="reuters.com",
                rank_score=88,
                heat_score=40,
                relevance_score=38,
            ),
        ]

        events = news_demo.build_events(scored)
        top_titles = [event["event_title"] for event in events[:2]]

        self.assertEqual(sum("以色列" in title for title in top_titles), 2)
        self.assertLess(
            news_demo.event_duplicate_overlap_score(events[0], events[1]),
            news_demo.EVENT_TOP_DIVERSITY_DUPLICATE_THRESHOLD,
        )
        self.assertTrue(any("核设施" in title for title in top_titles))
        self.assertTrue(any("指挥中心" in title for title in top_titles))

    def test_build_event_title_prefers_member_phrase_over_residual_generic_fallback(self):
        cluster_items = [
            {
                "title": "Geopolitics update",
                "summary": "",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 1,
                "rank_score": 96,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "Military briefing",
                "summary": "US-China trade talks resume in Paris ahead of summit.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "event_signal": 3,
                "rank_score": 82,
                "published_ts": 2,
                "admitted": True,
            },
            {
                "title": "World update",
                "summary": "Summit planning resumes after Paris trade talks.",
                "source": "BBC",
                "source_domain": "bbc.com",
                "event_signal": 2,
                "rank_score": 80,
                "published_ts": 3,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)
        title = news_demo.build_event_title(representative, cluster_items)

        self.assertEqual(title, "US-China trade talks resume in Paris ahead of summit")
        self.assertNotIn("Geopolitics update", title)
        self.assertNotIn("Military briefing", title)
        self.assertNotIn("World update", title)

    def test_classify_score_keeps_clear_military_signal_on_military_axis_even_with_neighboring_geo_terms(self):
        cases = [
            (
                "World update",
                "China military flights around Taiwan continue after drills.",
            ),
            (
                "US approves new missile package for Taiwan amid China pressure",
                "US approves missile package for Taiwan after summit pressure from China.",
            ),
        ]

        for title, summary in cases:
            with self.subTest(title=title):
                classify = news_demo.classify_score(title, summary, ("military", "geopolitics"))
                item = {
                    "classify": classify,
                    "feed_category": "geopolitics",
                    "event_signal": news_demo.event_signal(title, summary),
                    "quality_penalty": 0,
                }
                category, rel_score, _detail = news_demo.relevance_score(item, ("military", "geopolitics"))

                self.assertTrue(news_demo.has_strong_military_axis(title, summary))
                self.assertGreater(classify["military"], classify["geopolitics"])
                self.assertEqual(category, "military")
                self.assertGreater(rel_score, 0)

    def test_extract_summary_title_candidates_rejects_amount_and_source_scraps(self):
        summary = "$500 million. US-China trade talks resume in Paris ahead of summit. Reuters."

        candidates = news_demo.extract_summary_title_candidates(summary, source="Reuters")

        self.assertEqual(candidates, ["US-China trade talks resume in Paris ahead of summit"])
        self.assertNotIn("$500 million", candidates)
        self.assertNotIn("Reuters", candidates)

    def test_build_event_title_prefers_clean_chinese_candidate_over_foreign_surface_noise(self):
        cluster_items = [
            {
                "title": "Українськаправда欧盟美国对俄制裁",
                "summary": "欧盟美国俄罗斯。",
                "source": "Українська правда",
                "source_domain": "pravda.com.ua",
                "event_signal": 1,
                "rank_score": 96,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "匈牙利选举中的欧盟对俄制裁争议",
                "summary": "匈牙利选举中的欧盟对俄制裁争议。",
                "source": "Table",
                "source_domain": "table.media",
                "event_signal": 3,
                "rank_score": 80,
                "published_ts": 2,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)
        title = news_demo.build_event_title(representative, cluster_items)

        self.assertEqual(representative["title"], "匈牙利选举中的欧盟对俄制裁争议")
        self.assertEqual(title, "匈牙利选举中的欧盟对俄制裁争议")
        self.assertNotIn("Укра", title)
        self.assertEqual(
            news_demo.clean_title_candidate("Українськаправда欧盟美国对俄制裁", source="Українська правда"),
            "欧盟美国对俄制裁",
        )

    def test_choose_representative_item_penalizes_amount_fragment_title_even_if_ranked_high(self):
        cluster_items = [
            {
                "title": "$500 million | Reuters",
                "summary": "US-China trade talks resume in Paris ahead of summit.",
                "source": "Reuters",
                "source_domain": "reuters.com",
                "event_signal": 3,
                "rank_score": 95,
                "published_ts": 1,
                "admitted": True,
            },
            {
                "title": "US-China trade talks resume in Paris ahead of summit - AP News",
                "summary": "Trade talks resume in Paris ahead of summit.",
                "source": "AP News",
                "source_domain": "apnews.com",
                "event_signal": 3,
                "rank_score": 80,
                "published_ts": 2,
                "admitted": True,
            },
        ]

        representative = news_demo.choose_representative_item(cluster_items)

        self.assertIn("US-China trade talks resume in Paris", representative["title"])
        self.assertNotIn("$500 million", representative["title"])
        self.assertNotIn("Reuters", representative["title"])

    def test_chineseize_title_cleans_source_and_date_pollution(self):
        title = news_demo.chineseize_title("US-China summit | 2026-03-16 | AP News", source="AP News")

        self.assertTrue(title)
        self.assertNotRegex(title, r"2026|AP|News")
        self.assertIn("峰会", title)

    def test_polish_cn_title_rewrites_comma_heavy_extracts(self):
        self.assertEqual(
            news_demo.polish_cn_title("对俄制裁，欧盟匈牙利选举", fallback=""),
            "匈牙利选举中的欧盟对俄制裁争议",
        )
        self.assertEqual(
            news_demo.polish_cn_title("美国，特朗普北约，峰会面临风险", fallback=""),
            "特朗普北约峰会面临风险",
        )
        self.assertEqual(
            news_demo.polish_cn_title("中国贸易谈判开启巴黎，为……铺路特朗普，峰会", fallback=""),
            "巴黎中国贸易谈判为峰会铺路",
        )
        self.assertEqual(
            news_demo.polish_cn_title("特朗普北约美中峰会", fallback=""),
            "特朗普北约峰会聚焦美中议题",
        )

    def test_actor_stacked_cn_title_rewriter_detects_and_normalizes_dense_titles(self):
        self.assertTrue(news_demo.is_actor_stacked_cn_title("特朗普北约美中峰会"))
        self.assertFalse(news_demo.is_actor_stacked_cn_title("巴黎美中贸易谈判聚焦峰会"))
        self.assertEqual(
            news_demo.chineseize_title("Trump NATO US-China summit", fallback=""),
            "特朗普北约峰会聚焦美中议题",
        )

    def test_chineseize_title_applies_polish_layer_for_extract_like_inputs(self):
        self.assertEqual(
            news_demo.chineseize_title("EU sanctions against Russia, Hungarian election", fallback=""),
            "匈牙利选举中的欧盟对俄制裁争议",
        )
        self.assertEqual(
            news_demo.chineseize_title("US, Trump-NATO summit at risk", fallback=""),
            "特朗普北约峰会面临风险",
        )
        self.assertEqual(
            news_demo.chineseize_title("US-China trade talks open in Paris, paving the way for Trump-Xi summit", fallback=""),
            "巴黎美中贸易谈判为峰会铺路",
        )

    @patch("news_demo.time.time", return_value=1773226800)
    @patch("news_demo.fetch")
    def test_json_output_includes_event_shape_and_card_layer(self, mock_fetch, _mock_time):
        mock_fetch.side_effect = self.fake_fetch
        with patch("sys.argv", ["news_demo.py", "--limit", "2", "--topics", "politics,military", "--min-rel", "30", "--min-heat", "9", "--json"]):
            from io import StringIO
            import sys

            old_stdout = sys.stdout
            sys.stdout = StringIO()
            try:
                rc = news_demo.main()
                payload = json.loads(sys.stdout.getvalue())
            finally:
                sys.stdout = old_stdout

        self.assertEqual(rc, 0)
        self.assertEqual(
            payload["config"],
            {
                "min_rel": 30,
                "min_heat": 9,
                "fetch_top_content": 0,
                "topics": ["politics", "military"],
                "output_object": "event",
                "card_layer": "event_card",
            },
        )
        self.assertEqual(len(payload["events"]), 2)
        self.assertTrue(all("event_card" in event for event in payload["events"]))
        self.assertTrue(all("representative_url" in event for event in payload["events"]))


if __name__ == "__main__":
    unittest.main()
