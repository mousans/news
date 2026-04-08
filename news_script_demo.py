#!/usr/bin/env python3
"""Minimal downstream demo: convert event/event_card objects into Chinese news outputs.

Two downstream output modes are supported:
- spoken: oral narration script for Bilibili/YouTube
- written: Xiaohongshu-oriented written draft template
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import news_demo


DEFAULT_SCRIPT_EVENT_LIMIT = 3
DEFAULT_OUTPUT_MODE = "spoken"
OUTPUT_MODES = ("spoken", "written")
VIDEO_SCRIPT_SCHEMA_VERSION = "video-script/v1"
WRITTEN_DRAFT_SCHEMA_VERSION = "written-draft/v1"
DOWNSTREAM_HANDOFF_SCHEMA_VERSION = "downstream-handoff/v1"
DEFAULT_VIDEO_CHARS_PER_SECOND = 4.2
VIDEO_BEAT_BASE_SECONDS = {
    "hook": 1.8,
    "setup": 2.2,
    "headline": 1.8,
    "detail": 1.6,
    "proof": 2.0,
    "wrap": 1.8,
    "sources": 2.0,
}
VIDEO_BEAT_MAX_SUBTITLE_CHARS = {
    "hook": 12,
    "setup": 14,
    "headline": 14,
    "detail": 16,
    "proof": 16,
    "wrap": 14,
    "sources": 18,
}
VIDEO_PLATFORM_PACING_PRESETS = {
    "bilibili": {
        "display_name": "B站",
        "pace_bias": "punchy",
        "subtitle_density": "dense",
        "overall_strategy": "前几秒尽快抛标题和信息点，来源说明尽量短停留。",
        "segment_strategy": {
            "opening": "前3秒尽量把总标题和主线关键词一起抛出去。",
            "story": "事件段信息点前置，证据位短停留。",
            "closing": "收尾和来源说明快速扫过，不拖尾。",
        },
        "beat_duration_multipliers": {
            "hook": 0.9,
            "setup": 0.92,
            "headline": 0.94,
            "detail": 0.92,
            "proof": 0.95,
            "wrap": 0.9,
            "sources": 0.88,
        },
        "subtitle_max_chars_per_group": {
            "hook": 10,
            "setup": 12,
            "headline": 12,
            "detail": 14,
            "proof": 14,
            "wrap": 12,
            "sources": 16,
        },
    },
    "youtube": {
        "display_name": "YouTube",
        "pace_bias": "explanatory",
        "subtitle_density": "relaxed",
        "overall_strategy": "允许解释句和证据位多停一拍，段间节奏更舒展。",
        "segment_strategy": {
            "opening": "钩子后给一点背景铺垫，再进入主线。",
            "story": "信息点保持清楚，细节和证据位可多停一拍。",
            "closing": "结尾允许比短视频口播多一点收束感。",
        },
        "beat_duration_multipliers": {
            "hook": 1.04,
            "setup": 1.08,
            "headline": 1.02,
            "detail": 1.08,
            "proof": 1.1,
            "wrap": 1.04,
            "sources": 1.1,
        },
        "subtitle_max_chars_per_group": {
            "hook": 14,
            "setup": 16,
            "headline": 16,
            "detail": 18,
            "proof": 18,
            "wrap": 16,
            "sources": 20,
        },
    },
}
SOURCE_SUFFIX_RE = re.compile(r"\s*[-–—|]\s*(?:Reuters|AP(?: News)?|BBC(?: News)?|Yahoo(?: News)?|CNN|CNBC|Bloomberg|Fox News|The Guardian|New York Times|NYT|Google News)\s*$", re.I)
BAD_TITLE_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+")
NUMERIC_GARBAGE_RE = re.compile(r"(?:\d[\d.:/%-]*){2,}|\d{4,}")
GENERIC_BAD_TITLES = {"媒体来源", "未知来源", "更多", "详情", "快讯", "报道", "新闻", "最新", "头条"}
EVENTFUL_TERMS = {"批准", "打击", "宣布", "警告", "会谈", "冲突", "局势", "行动", "停火", "制裁", "部署", "袭击", "援助", "投票", "选举", "协议", "争议", "施压", "升级", "交锋", "焦点", "回应", "推进", "计划", "磋商", "谈判", "表态", "遇袭", "进展", "峰会", "飞行", "恢复", "演习", "军演"}
GENERIC_SOURCE_WORDS = {"中国", "美国", "俄罗斯", "乌克兰", "以色列", "伊朗", "英国", "法国", "德国", "欧洲", "亚洲"}
GENERIC_FALLBACK_TITLES = {"相关事件出现新进展", "今日热点更新", "军事事件跟进", "地缘政治事件跟进", "政治事件跟进"}
SHORT_COMMA_FRAGMENT_RE = re.compile(r"^[一-鿿]{1,4}(?:，[一-鿿]{1,4}){1,3}$")
TRAILING_SOURCE_HINT_RE = re.compile(r"[，、-](?:[^，、-]{1,14}(?:社|报|報|新闻网|新聞|新闻|雜誌|杂志|电视台|電視台|時報|时报|周刊|日报|日報|广播公司|頻道|频道))$")
LEADING_SOURCE_HINT_RE = re.compile(r"^(?:[^，、-]{1,14}(?:社|报|報|新闻网|新聞|新闻|雜誌|杂志|电视台|電視台|時報|时报|周刊|日报|日報|广播公司|頻道|频道))[，、:：-]+")
SCRIPT_CONTEXT_MARKERS = ("在……背景下", "在……之后")
MISSILE_PACKAGE_TARGET_SUFFIX_RE = re.compile(r"^(?P<actor>[\u4e00-\u9fff]{2,8})(?P<verb>批准|通过|推动|启动|公布|宣布)(?:新一轮)?导弹方案(?P<target>台湾|乌克兰|以色列|伊朗)$")
VOTE_SPLIT_STITCH_RE = re.compile(r"^(?P<head>(?:议会|政府)?选举投票)(?P<tail>内阁分裂)$")
DIRTY_REPEAT_SEGMENTS = (
    "新一轮", "持续", "继续", "升级", "发酵", "推进", "打击", "袭击", "制裁", "部署", "行动", "冲突", "局势", "会谈", "谈判", "峰会", "飞行", "演习", "军演",
)
DIRTY_REPEAT_SEGMENT_RE = re.compile(r"(?P<seg>" + "|".join(map(re.escape, DIRTY_REPEAT_SEGMENTS)) + r")(?P=seg)+")
INTERSTITIAL_DIRTY_DIGIT_RE = re.compile(
    r"(?<=[\u4e00-\u9fff])\d(?=(?:" + "|".join(map(re.escape, DIRTY_REPEAT_SEGMENTS + ("发动",))) + r"))"
)
FRAGMENT_ONLY_TITLES = {
    "更多", "详情", "快讯", "报道", "新闻", "最新", "头条", "新一轮", "发动", "美国", "中国", "英国", "俄罗斯",
    "乌克兰", "以色列", "伊朗", "欧洲", "亚洲", "峰会", "会谈", "谈判", "磋商", "局势", "冲突",
}
ENTITY_HINT_TERMS = {
    "特朗普", "习近平", "普京", "拜登", "美中", "美国", "中国", "俄罗斯", "乌克兰", "欧盟", "北约", "英国", "法国", "德国",
    "伊朗", "以色列", "台湾", "巴黎", "北京", "伦敦", "布鲁塞尔", "日内瓦", "华盛顿", "莫斯科", "东京", "首尔", "霍尔木兹海峡",
}
DANGLING_TAIL_TERMS = {"路透社", "美联社", "英国广播公司", "美国消费者新闻与商业频道", "谷歌新闻"}
DANGLING_ENTITY_TAIL_TERMS = {"特朗普", "习近平", "普京", "拜登", "美中", "美国", "中国", "俄罗斯", "乌克兰", "欧盟", "北约", "英国", "法国", "德国", "伊朗", "以色列", "台湾"}
SOFT_CONNECTOR_TERMS = {
    "称", "将", "已", "被", "遭", "向", "对", "与", "和", "因", "在", "后", "前", "面临", "可能", "继续", "再次", "仍在", "聚焦",
    "铺路", "恢复", "重启", "开启", "推进", "获批", "警告", "批准", "打击", "部署", "峰会", "会谈", "谈判", "磋商",
}
DIPLOMATIC_EVENT_TERMS = {"峰会", "会谈", "谈判", "磋商", "议程"}
DIPLOMATIC_FRAGMENT_CONNECTORS = {
    "聚焦", "铺路", "推进", "恢复", "重启", "开启", "推迟", "遇阻", "面临", "准备", "安排", "举行", "召开", "达成",
    "相关议题", "风险", "焦点", "前景", "仍在", "继续", "再次", "讨论", "磋商", "谈判", "会谈", "为", "在", "与", "和", "对", "向", "将", "已", "因", "后", "前",
}
DIPLOMATIC_DIRTY_ACTION_TERMS = {"发动", "打击", "袭击", "空袭", "攻击", "反击", "部署", "军演", "演习", "飞行"}
WEAK_GEOPOLITICAL_RELATION_VERBS = {"恢复", "重启", "推进", "推动", "安排"}
GEOPOLITICAL_COMPLETION_TERMS = set(DIPLOMATIC_EVENT_TERMS) | {"制裁", "选举", "投票", "协议", "争议", "局势", "冲突", "交锋", "援助", "部署", "议程", "关系", "方案"}
DIPLOMATIC_DATE_FRAGMENT_RE = re.compile(r"(?:(?:19|20)\d{2}|\d{1,2}月\d{0,2}日?|\d{1,2}日)")
EVENT_NUMERIC_TAIL_FRAGMENT_RE = re.compile(
    r"(?P<head>(?:[\u4e00-\u9fff]{0,10})?(?:峰会|会谈|谈判|磋商|选举|投票))(?:\s|[()（）\[\]【】/._-]|—)*\d{1,3}$"
)
FRAGMENTARY_EVENT_VERB_ONLY_RE = re.compile(
    r"^(?:(?:特朗普|习近平|普京|拜登|美中|美国|中国|俄罗斯|乌克兰|欧盟|北约|英国|法国|德国|伊朗|以色列|台湾){0,2})"
    r"(?:(?:已|将|拟|正|再|又|获|被)){0,2}"
    r"(?:批准|通过|宣布|启动|开启|推进|恢复|重启|部署|计划|警告)"
    r"(?:新一轮|进一步|继续|持续|升级)?$"
)
EVENT_NOUN_PRIORITY = ("打击", "会谈", "谈判", "磋商", "峰会", "制裁", "部署", "援助", "选举", "投票", "协议", "冲突", "局势", "交锋", "飞行", "争议", "演习", "军演")
EVENT_COMPLETION_HINT_TERMS = set(EVENT_NOUN_PRIORITY) | {"导弹方案", "导弹", "议程", "方案", "计划", "援助包", "援助方案", "制裁方案", "内阁", "选举"}
MILITARY_ATTACK_TERMS = {"打击", "袭击", "空袭", "攻击", "反击", "行动"}
MILITARY_ATTACK_LEAD_TERMS = {"发动", "持续", "继续", "新一轮", "再次", "再度", "升级"}
PERSON_LED_MILITARY_ATTACK_BODY_RE = re.compile(
    rf"^(?:对[\u4e00-\u9fff]{{2,12}})?"
    rf"(?:(?:{'|'.join(sorted(map(re.escape, MILITARY_ATTACK_LEAD_TERMS), key=len, reverse=True))})){{0,2}}"
    rf"(?:{'|'.join(sorted(map(re.escape, MILITARY_ATTACK_TERMS), key=len, reverse=True))})"
    rf"(?:[，,、；;:：].*)?$"
)
MILITARY_ROLE_MIXED_TARGET_TERMS = {"美国", "中国", "伊朗", "以色列", "台湾", "乌克兰", "俄罗斯", "欧盟", "北约"}
ROLE_MIXED_MILITARY_RE = re.compile(
    r"^(?:\d{1,3})?(?:(?:发动|持续|继续|新一轮|再次|再度|升级){0,2})?(?:打击|袭击|空袭|攻击|反击|行动)(?:对)?(?:美国|中国|伊朗|以色列|台湾|乌克兰|俄罗斯|欧盟|北约)$"
)
STACKED_MILITARY_ENTITY_RE = re.compile(
    r"^(?:\d{1,3})?(?:美国|中国|伊朗|以色列|台湾|乌克兰|俄罗斯|欧盟|北约){2,}(?:打击|袭击|空袭|攻击|反击|行动)$"
)
AMOUNT_ONLY_FRAGMENT_RE = re.compile(r"^(?:约|近|超|超过|逾|至少|高达|达|多达)?\s*(?:[0-9０-９]+(?:[.,，][0-9０-９]+)?|[一二两三四五六七八九十百千万亿]+)\s*(?:万|亿|千)?\s*(?:美元|美金|元|人|名|架|艘|枚|次|%|％|票|席|吨|公里|小时|天|周|个月|月|年|亿美元|万亿美元)?$")
SOURCE_LABEL_TITLES = {"路透社", "美联社", "英国广播公司", "美国消费者新闻与商业频道", "谷歌新闻", "雅虎新闻", "媒体来源", "未知来源"}
SOURCE_LIKE_FRAGMENT_RE = re.compile(r"(?:社|报|報|新闻网|新聞|新闻|雜誌|杂志|电视台|電視台|時報|时报|周刊|日报|日報|广播公司|頻道|频道)$")
EVENT_LIKE_SOURCE_LABELS = FRAGMENT_ONLY_TITLES | ENTITY_HINT_TERMS | EVENTFUL_TERMS | {"国际", "世界", "热点", "焦点", "更新", "快讯", "今日", "相关议题"}
GENERIC_MILITARY_TENSION_TERMS = {"军事局势持续紧张", "军事局势仍然紧张", "军事局势再度紧张", "军事局势紧张"}


def preview_event_angle(event: dict[str, Any]) -> tuple[str, str, str]:
    cached = event.get("_script_angle_preview")
    if cached is not None:
        return cached
    preview = build_event_angle(event)
    event["_script_angle_preview"] = preview
    return preview



def selection_surface_title(event: dict[str, Any]) -> str:
    preview_title, _preview_representative, _preview_angle = preview_event_angle(event)
    raw_title = choose_best_title(
        event.get("event_title_zh"),
        event.get("event_title"),
        event.get("representative_title_zh"),
        event.get("representative_title"),
        fallback=preview_title,
    )
    preview_best = choose_best_title(preview_title, fallback=raw_title)
    military_materials = collect_angle_materials(event) + collect_member_candidates(event, include_summaries=True) + collect_member_title_candidates(event) + collect_member_candidates(event)
    if event.get("category") == "military" and (
        is_weak_subject_only_attack_title(raw_title)
        or should_demote_launch_subject_only_attack_title(raw_title, military_materials)
        or has_person_subject_military_attack_title(raw_title)
    ):
        return preview_title or preview_best or raw_title
    if raw_title and preview_best and preview_best != raw_title:
        if event.get("category") == "military" and news_demo.should_prefer_military_rescue_title(raw_title, preview_best):
            return preview_best
        if event.get("category") == "military" and is_same_attack_target_upgrade(raw_title, preview_best):
            return preview_best
        if (preview_best.endswith(raw_title) or preview_best.startswith(raw_title)) and len(preview_best) >= len(raw_title) + 4:
            return raw_title
    if raw_title and not is_low_signal_title(raw_title) and title_quality_score(raw_title) + 6 >= title_quality_score(preview_best):
        return raw_title
    return preview_best or raw_title



def top_event_selection_score(event: dict[str, Any]) -> int:
    preview_title, _preview_representative, preview_angle = preview_event_angle(event)
    surface_title = selection_surface_title(event)
    score = (
        event.get("rank_score", 0) * 4
        + event.get("heat_score", 0) * 2
        + event.get("relevance_score", 0)
        + min(10, max(0, event.get("member_count", 0) - 1) * 2)
        + min(8, max(0, event.get("source_count", 0) - 1) * 2)
    )

    title_score = title_quality_score(surface_title)
    angle_score = line_quality_score(preview_angle)
    score += title_score * 3 + max(-18, angle_score * 2)

    if is_low_signal_title(surface_title):
        score -= 90
    if is_fragmentary_line(surface_title):
        score -= 40
    if news_demo._is_numeric_fragmentary_military_surface(surface_title) or news_demo._is_numeric_fragmentary_military_surface(event.get("event_title_zh") or event.get("event_title")):
        score -= 120
    if event.get("had_numeric_fragmentary_military_surface"):
        score -= 90
    if looks_like_dirty_repeated_surface(surface_title) or looks_like_dirty_repeated_surface(event.get("event_title_zh") or event.get("event_title")):
        score -= 110
    if looks_like_role_mixed_military_title(surface_title) or looks_like_role_mixed_military_title(event.get("event_title_zh") or event.get("event_title")):
        score -= 80
    if event.get("category") == "military" and news_demo._is_dirty_military_cn_candidate(surface_title):
        score -= 36
    if event.get("category") == "military" and is_subject_only_attack_title(surface_title):
        score -= 44
    if event.get("category") == "military" and has_person_subject_military_attack_title(surface_title):
        score -= 120
    if news_demo.has_strong_military_axis(surface_title, preview_angle or preview_title):
        score += 12
    return score



MIN_ADDITIONAL_TOP_EVENT_SCORE = 300



def should_keep_additional_top_event(event: dict[str, Any], score: int) -> bool:
    surface_title = selection_surface_title(event)
    _preview_title, _preview_representative, preview_angle = preview_event_angle(event)
    if score < MIN_ADDITIONAL_TOP_EVENT_SCORE:
        return False
    if event.get("rank_score", 0) < 10 and event.get("relevance_score", 0) < 16:
        return False
    if is_low_signal_title(surface_title) or is_fragmentary_line(preview_angle):
        return False
    return True



def pick_top_events(events: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    remaining = list(news_demo.diversify_event_order(events))
    selected: list[dict[str, Any]] = []
    baseline_positions = {id(event): idx for idx, event in enumerate(remaining)}

    while remaining and len(selected) < max(1, limit):
        best_idx = 0
        best_score = -10**9
        best_baseline = 10**9
        for idx, event in enumerate(remaining):
            score = top_event_selection_score(event)
            baseline_pos = baseline_positions[id(event)]
            score -= baseline_pos
            for previous in selected[:3]:
                overlap_score = news_demo.event_duplicate_overlap_score(event, previous)
                if overlap_score >= news_demo.EVENT_TOP_DIVERSITY_DUPLICATE_THRESHOLD:
                    score -= news_demo.EVENT_TOP_DIVERSITY_DUPLICATE_PENALTY + min(24, overlap_score - news_demo.EVENT_TOP_DIVERSITY_DUPLICATE_THRESHOLD)
            if score > best_score or (score == best_score and baseline_pos < best_baseline):
                best_idx = idx
                best_score = score
                best_baseline = baseline_pos
        candidate = remaining[best_idx]
        if selected and not should_keep_additional_top_event(candidate, best_score):
            break
        selected.append(remaining.pop(best_idx))
    return selected



def clean_text(text: str | None) -> str:
    if not text:
        return ""
    text = news_demo.chineseize_text(text, fallback="")
    text = news_demo.strip_foreign_surface_noise(text)
    text = re.sub(r"[\"'“”‘’`´]+", "", text)
    text = re.sub(r"[$€£¥]+", "", text)
    text = re.sub(r"[&®©™]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = SOURCE_SUFFIX_RE.sub("", text).strip(" -–—|，。；;:：")
    text = LEADING_SOURCE_HINT_RE.sub("", text)
    text = re.sub(r"(?<=[\u4e00-\u9fff])-(?=[\u4e00-\u9fff])", "，", text)
    text = text.replace("-，", "，").replace("，-", "，")
    text = re.sub(r"[、，,]{2,}", "，", text)
    text = re.sub(r"([，。])(?:\1)+", r"\1", text)
    if len(text) > 10:
        text = TRAILING_SOURCE_HINT_RE.sub("", text)
    return text.strip(" -–—|，。；;:：")



def _collect_term_hits(text: str, terms: set[str] | tuple[str, ...]) -> list[str]:
    clean = text or ""
    out: list[str] = []
    for term in sorted(terms, key=len, reverse=True):
        if term and term in clean and term not in out:
            out.append(term)
    return out



def _count_term_hits(text: str, terms: set[str] | tuple[str, ...]) -> int:
    return len(_collect_term_hits(text, terms))



def _contains_soft_connector(text: str) -> bool:
    return any(term in (text or "") for term in SOFT_CONNECTOR_TERMS)



def looks_like_role_mixed_military_title(text: str | None) -> bool:
    clean = polish_title_text(text)
    if not clean:
        return False
    if ROLE_MIXED_MILITARY_RE.fullmatch(clean) or STACKED_MILITARY_ENTITY_RE.fullmatch(clean):
        return True
    if clean.startswith(tuple(term + action for term in MILITARY_ATTACK_LEAD_TERMS for action in MILITARY_ATTACK_TERMS)):
        target_hits = _collect_term_hits(clean, MILITARY_ROLE_MIXED_TARGET_TERMS)
        if target_hits:
            return True
    if news_demo._is_dirty_military_cn_candidate(clean):
        action_hits = _collect_term_hits(clean, MILITARY_ATTACK_TERMS)
        if action_hits:
            return True
    action_hits = _collect_term_hits(clean, MILITARY_ATTACK_TERMS)
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS | MILITARY_ROLE_MIXED_TARGET_TERMS)
    subject, target = news_demo._military_extract_roles(clean)
    if action_hits and entity_hits and not target and clean.startswith(tuple(MILITARY_ATTACK_LEAD_TERMS | MILITARY_ATTACK_TERMS)):
        return True
    if action_hits and subject and not target and len(entity_hits) >= 2 and "对" not in clean and len(clean) <= 8:
        return True
    return False



def _strip_dangling_tail_from_clean(clean: str) -> str:
    out = (clean or "").strip()
    if not out:
        return ""
    for term in sorted(DANGLING_TAIL_TERMS, key=len, reverse=True):
        if not out.endswith(term) or len(out) < len(term) + 4:
            continue
        body = out[: -len(term)].rstrip("，、- ")
        if len(body) < 4:
            continue
        if _count_term_hits(body, EVENTFUL_TERMS | {"聚焦", "铺路"}) < 1:
            continue
        if not _collect_term_hits(body, ENTITY_HINT_TERMS - {term}):
            continue
        return body
    for term in sorted(DANGLING_ENTITY_TAIL_TERMS, key=len, reverse=True):
        if not out.endswith(term) or len(out) <= len(term) + 4:
            continue
        body = out[: -len(term)].rstrip("，、- ")
        if len(body) < 6:
            continue
        if body.endswith(("逼近", "进入", "靠近", "围绕", "驶向", "前往", "赴", "抵达", "接近")):
            continue
        if _count_term_hits(body, EVENTFUL_TERMS | {"聚焦", "铺路"}) < 1:
            continue
        if not _collect_term_hits(body, ENTITY_HINT_TERMS - {term}):
            continue
        return body
    return out



def strip_dangling_tail(text: str | None) -> str:
    return _strip_dangling_tail_from_clean(clean_text(text))



def _trim_script_context_clause(text: str) -> str:
    out = (text or "").strip()
    for marker in SCRIPT_CONTEXT_MARKERS:
        if marker not in out:
            continue
        head, tail = out.split(marker, 1)
        head = head.rstrip(" ，。；;:：-—|")
        tail = tail.lstrip(" ，。；;:：-—|")
        if len(head) < 4:
            continue
        if _count_term_hits(head, EVENTFUL_TERMS | ENTITY_HINT_TERMS | {"导弹方案", "内阁", "议会", "选举"}) == 0:
            continue
        if not tail:
            return head
        if len(tail) <= 10 or _count_term_hits(tail, EVENTFUL_TERMS) <= 1:
            return head
    return out



def _normalize_dirty_repeated_surface(text: str) -> str:
    out = (text or "").strip()
    if not out:
        return ""
    out = INTERSTITIAL_DIRTY_DIGIT_RE.sub("", out)
    for _ in range(4):
        collapsed = DIRTY_REPEAT_SEGMENT_RE.sub(lambda m: m.group("seg"), out)
        if collapsed == out:
            break
        out = collapsed
    return out



def looks_like_dirty_repeated_surface(text: str | None) -> bool:
    clean = clean_text(text)
    if not clean:
        return False
    if INTERSTITIAL_DIRTY_DIGIT_RE.search(clean):
        return True
    if DIRTY_REPEAT_SEGMENT_RE.search(clean):
        return True
    normalized = _normalize_dirty_repeated_surface(clean)
    return normalized != clean and _count_term_hits(clean, EVENTFUL_TERMS | {"新一轮"}) > 0



def looks_like_fragmentary_diplomatic_surface(text: str | None) -> bool:
    clean = _strip_dangling_tail_from_clean(_rewrite_script_surface_patterns(clean_text(text)))
    if not clean:
        return False
    if not any(term in clean for term in DIPLOMATIC_EVENT_TERMS):
        return False
    connector_hits = any(term in clean for term in DIPLOMATIC_FRAGMENT_CONNECTORS)
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS)
    has_cross_domain_action = any(term in clean for term in DIPLOMATIC_DIRTY_ACTION_TERMS)
    has_date_fragment = bool(DIPLOMATIC_DATE_FRAGMENT_RE.search(clean))
    if has_cross_domain_action and "对" not in clean and "向" not in clean and not connector_hits:
        return True
    if has_date_fragment and len(clean) <= 14 and not connector_hits:
        return True
    if len(entity_hits) >= 2 and len(clean) <= 10 and not connector_hits:
        return True
    return False



def looks_like_weak_geopolitical_surface(text: str | None) -> bool:
    clean = _strip_dangling_tail_from_clean(_rewrite_script_surface_patterns(clean_text(text)))
    if not clean:
        return False
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS)
    if clean.endswith("相关议题") and len(entity_hits) >= 2 and any(term in clean for term in DIPLOMATIC_EVENT_TERMS | {"制裁", "援助", "选举"}):
        return True
    if len(clean) > 12 or len(entity_hits) < 2:
        return False
    if any(term in clean for term in GEOPOLITICAL_COMPLETION_TERMS):
        return False
    first = next((term for term in entity_hits if clean.startswith(term)), "")
    last = next((term for term in entity_hits if term != first and clean.endswith(term)), "")
    if not first or not last:
        return False
    middle = clean[len(first): len(clean) - len(last)].strip(" ，、-—")
    if not middle:
        return False
    return middle in WEAK_GEOPOLITICAL_RELATION_VERBS



def looks_like_fragmentary_event_surface(text: str | None) -> bool:
    clean = _strip_dangling_tail_from_clean(_rewrite_script_surface_patterns(clean_text(text)))
    if not clean:
        return False
    event_hits = _count_term_hits(clean, EVENTFUL_TERMS)
    if event_hits <= 0:
        return False
    if any(term in clean for term in EVENT_COMPLETION_HINT_TERMS):
        return False
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS)
    if FRAGMENTARY_EVENT_VERB_ONLY_RE.fullmatch(clean):
        return True
    if clean.endswith(("新一轮", "继续", "持续", "升级")) and len(clean) <= 12 and len(entity_hits) <= 1:
        if not any(connector in clean for connector in ("对", "向", "为", "与", "和", "在", "就", "把")):
            return True
    if len(clean) <= 8 and event_hits == 1 and len(entity_hits) == 0 and clean.startswith(("已", "将", "拟", "正", "再", "又", "获", "被")):
        return True
    return False



def _rewrite_script_surface_patterns(text: str) -> str:
    out = _trim_script_context_clause(text)
    out = MISSILE_PACKAGE_TARGET_SUFFIX_RE.sub(lambda m: f"{m.group('actor')}{m.group('verb')}{m.group('target')}导弹方案", out)
    out = VOTE_SPLIT_STITCH_RE.sub(lambda m: f"{m.group('head')}引发{m.group('tail')}", out)
    out = EVENT_NUMERIC_TAIL_FRAGMENT_RE.sub(lambda m: m.group("head"), out)
    out = _normalize_dirty_repeated_surface(out)
    fragmentary_military = news_demo._normalize_fragmentary_military_attack_surface(out)
    if fragmentary_military:
        out = fragmentary_military
    return out.strip(" ，。；;:：-—|")



def polish_title_text(text: str | None) -> str:
    clean = clean_text(text)
    if not clean:
        return ""
    clean = _rewrite_script_surface_patterns(clean)
    fragments = [fragment.strip(" ，。；;:：") for fragment in re.split(r"[，、]+", clean) if fragment.strip(" ，。；;:：")]
    if len(fragments) >= 2:
        first_fragment = fragments[0]
        second_fragment = fragments[1]
        if _count_term_hits(first_fragment, EVENTFUL_TERMS) >= 1 and (
            "仍在" in second_fragment or "持续" in second_fragment or "继续" in second_fragment or second_fragment.endswith(("升级", "发酵", "推进"))
        ):
            clean = first_fragment
    polished = news_demo.polish_cn_title(clean, fallback="") or clean
    polished = _rewrite_script_surface_patterns(polished)
    return _strip_dangling_tail_from_clean(polished)



def polish_angle_text(text: str | None) -> str:
    clean = clean_text(text)
    if not clean:
        return ""
    clean = _rewrite_script_surface_patterns(clean)
    if clean.count("，") >= 2 or len(clean) <= 32 or "……" in clean:
        clean = news_demo.polish_cn_title(clean, fallback=clean)
        clean = _rewrite_script_surface_patterns(clean)
    return _strip_dangling_tail_from_clean(clean)



def title_quality_score(text: str | None) -> int:
    original_raw = clean_text(text)
    raw_clean = _rewrite_script_surface_patterns(original_raw)
    clean = _strip_dangling_tail_from_clean(raw_clean)
    if not clean:
        return -100
    tokens = BAD_TITLE_TOKEN_RE.findall(clean)
    contains_cjk = bool(re.search(r"[一-鿿]", clean))
    event_hits = _count_term_hits(clean, EVENTFUL_TERMS)
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS)
    has_event_term = event_hits > 0
    actor_stacked = news_demo.is_actor_stacked_cn_title(original_raw) or news_demo.is_actor_stacked_cn_title(raw_clean) or news_demo.is_actor_stacked_cn_title(clean)
    role_mixed_military = looks_like_role_mixed_military_title(original_raw) or looks_like_role_mixed_military_title(raw_clean) or looks_like_role_mixed_military_title(clean)
    numeric_fragment_military = news_demo._is_numeric_fragmentary_military_surface(original_raw) or news_demo._is_numeric_fragmentary_military_surface(raw_clean) or news_demo._is_numeric_fragmentary_military_surface(clean)
    dirty_fragmentary_military = news_demo._is_dirty_military_cn_candidate(original_raw) or news_demo._is_dirty_military_cn_candidate(raw_clean) or news_demo._is_dirty_military_cn_candidate(clean)
    dirty_repeated_surface = looks_like_dirty_repeated_surface(original_raw)
    dirty_fragmentary_diplomatic = looks_like_fragmentary_diplomatic_surface(original_raw) or looks_like_fragmentary_diplomatic_surface(raw_clean) or looks_like_fragmentary_diplomatic_surface(clean)
    weak_geopolitical_surface = looks_like_weak_geopolitical_surface(original_raw) or looks_like_weak_geopolitical_surface(raw_clean) or looks_like_weak_geopolitical_surface(clean)
    fragmentary_event_surface = looks_like_fragmentary_event_surface(original_raw) or looks_like_fragmentary_event_surface(raw_clean) or looks_like_fragmentary_event_surface(clean)
    score = min(40, len(clean) + len(tokens) * 4)
    if clean in GENERIC_BAD_TITLES:
        score -= 60
    if clean in GENERIC_FALLBACK_TITLES:
        score -= 70
    if clean in FRAGMENT_ONLY_TITLES:
        score -= 70
    if clean in ENTITY_HINT_TERMS:
        score -= 44
    if len(clean) <= 3:
        score -= 40
    elif len(clean) <= 5:
        score -= 18
    if len(tokens) <= 1 and not contains_cjk:
        score -= 24
    if NUMERIC_GARBAGE_RE.search(clean):
        score -= 24
    if re.fullmatch(r"[\W_]+", clean):
        score -= 80
    if clean.endswith(("，", "、", "-", "—", ":", "：", "/")):
        score -= 12
    if re.search(r"(?:^|[，、])\d{2,}(?:$|[，、])", clean):
        score -= 18
    if len(set(tokens)) <= 1 and len(clean) <= 6 and not contains_cjk:
        score -= 18
    if SHORT_COMMA_FRAGMENT_RE.fullmatch(clean):
        score -= 34
    if TRAILING_SOURCE_HINT_RE.search(clean):
        score -= 26
    if "-，" in clean or "，-" in clean:
        score -= 16
    if "在……之后" in clean and len(clean) <= 16:
        score -= 26
    if any(marker in clean for marker in SCRIPT_CONTEXT_MARKERS):
        score -= 24
    if "……" in clean and len(clean) <= 16 and event_hits <= 1:
        score -= 14
    if "……" in clean and len(clean) > 16:
        score -= 18
    if len(entity_hits) >= 2 and event_hits <= 1 and len(clean) <= 12 and not _contains_soft_connector(clean):
        score -= 28
    if len(clean) >= 18 and event_hits >= 2 and "，" not in clean and not _contains_soft_connector(clean):
        score -= 18
    if re.search(r"(?:特朗普|习近平|普京|拜登|美国|中国|俄罗斯|乌克兰|欧盟|北约){3,}", clean) and not has_event_term:
        score -= 24
    if actor_stacked:
        score -= 34
    if role_mixed_military:
        score -= 58
    if numeric_fragment_military:
        score -= 84
    if dirty_fragmentary_military:
        score -= 62
    if dirty_repeated_surface:
        score -= 54
    if dirty_fragmentary_diplomatic:
        score -= 58
    if weak_geopolitical_surface:
        score -= 40
    if fragmentary_event_surface:
        score -= 74
    if raw_clean != clean:
        score -= 4
    if has_event_term:
        score += 16
    if any(term in clean for term in {"贸易谈判", "贸易会谈", "会谈", "谈判", "磋商"}) and "峰会" in clean:
        score += 10
    if any(term in clean for term in {"美中贸易谈判", "中美贸易谈判", "美中贸易会谈", "中美贸易会谈"}):
        score += 14
    if "为峰会铺路" in clean:
        score += 8
    if any(loc in clean for loc in {"巴黎", "北京", "伦敦", "布鲁塞尔", "日内瓦", "华盛顿"}) and has_event_term:
        score += 6
    if "聚焦" in clean:
        score += 6
    if "，" in clean and len(clean) > 14:
        score -= 14
    if any(term in clean for term in {"再次成为", "前景", "焦点", "背景下", "之后"}) and len(clean) > 12:
        score -= 10
    if clean.endswith(("焦点", "发酵")) and len(clean) > 10:
        score -= 8
    if "，" in clean and len(clean) <= 10 and not has_event_term:
        score -= 26
    if not has_event_term and len(clean) <= 8:
        score -= 18
    if is_weak_subject_only_attack_title(clean):
        score -= 42
    return score



def choose_best_title(*candidates: str | None, fallback: str = "今日热点更新") -> str:
    best = ""
    best_score = -10**9
    for candidate in candidates:
        clean = polish_title_text(candidate)
        score = title_quality_score(clean)
        if score > best_score:
            best = clean
            best_score = score
    if best and best_score >= 0:
        return best
    fallback_clean = polish_title_text(fallback)
    return fallback_clean or "今日热点更新"



def is_fragmentary_line(text: str | None) -> bool:
    clean = polish_angle_text(text)
    if not clean:
        return True
    event_hits = _count_term_hits(clean, EVENTFUL_TERMS)
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS)
    if looks_like_dirty_repeated_surface(text) or looks_like_dirty_repeated_surface(clean):
        return True
    if news_demo.is_actor_stacked_cn_title(text) or news_demo.is_actor_stacked_cn_title(clean):
        return True
    if looks_like_role_mixed_military_title(clean):
        return True
    if news_demo._is_dirty_military_cn_candidate(text) or news_demo._is_dirty_military_cn_candidate(clean):
        return True
    if news_demo._is_numeric_fragmentary_military_surface(clean):
        return True
    if looks_like_fragmentary_diplomatic_surface(text) or looks_like_fragmentary_diplomatic_surface(clean):
        return True
    if looks_like_weak_geopolitical_surface(text) or looks_like_weak_geopolitical_surface(clean):
        return True
    if looks_like_fragmentary_event_surface(text) or looks_like_fragmentary_event_surface(clean):
        return True
    if clean in GENERIC_BAD_TITLES or clean in GENERIC_FALLBACK_TITLES or clean in FRAGMENT_ONLY_TITLES:
        return True
    if is_weak_subject_only_attack_title(clean):
        return True
    if clean in ENTITY_HINT_TERMS:
        return True
    if len(clean) <= 4:
        return True
    if SHORT_COMMA_FRAGMENT_RE.fullmatch(clean):
        return True
    if "在……之后" in clean and len(clean) <= 16:
        return True
    if len(clean) <= 8 and event_hits == 0:
        return True
    if len(entity_hits) >= 2 and event_hits <= 1 and len(clean) <= 12 and not _contains_soft_connector(clean):
        return True
    return False



def is_low_signal_title(text: str | None) -> bool:
    clean = polish_title_text(text)
    if not clean:
        return True
    return clean in GENERIC_FALLBACK_TITLES or title_quality_score(clean) < 12 or is_fragmentary_line(clean)



def line_quality_score(text: str | None) -> int:
    clean = polish_angle_text(text)
    if not clean:
        return -100
    score = title_quality_score(clean)
    if _count_term_hits(clean, EVENTFUL_TERMS):
        score += 10
    if 10 <= len(clean) <= 36:
        score += 8
    elif len(clean) > 52:
        score -= 12
    if is_fragmentary_line(clean):
        score -= 42
    return score



def is_low_quality_material_candidate(text: str | None, sentence: bool = False) -> bool:
    clean = polish_angle_text(text) if sentence else polish_title_text(text)
    if not clean:
        return True
    event_hits = _count_term_hits(clean, EVENTFUL_TERMS)
    entity_hits = _collect_term_hits(clean, ENTITY_HINT_TERMS)
    if clean in GENERIC_BAD_TITLES or clean in GENERIC_FALLBACK_TITLES or clean in FRAGMENT_ONLY_TITLES:
        return True
    if is_weak_subject_only_attack_title(clean):
        return True
    if looks_like_role_mixed_military_title(clean):
        return True
    if news_demo._is_dirty_military_cn_candidate(text) or news_demo._is_dirty_military_cn_candidate(clean):
        return True
    if news_demo._is_numeric_fragmentary_military_surface(clean):
        return True
    if looks_like_fragmentary_diplomatic_surface(text) or looks_like_fragmentary_diplomatic_surface(clean):
        return True
    if looks_like_weak_geopolitical_surface(text) or looks_like_weak_geopolitical_surface(clean):
        return True
    if looks_like_fragmentary_event_surface(text) or looks_like_fragmentary_event_surface(clean):
        return True
    if looks_like_dirty_repeated_surface(text) or looks_like_dirty_repeated_surface(clean):
        return True
    if clean in ENTITY_HINT_TERMS and event_hits == 0:
        return True
    if clean in SOURCE_LABEL_TITLES and event_hits == 0:
        return True
    if clean_source_label(clean) and SOURCE_LIKE_FRAGMENT_RE.search(clean) and event_hits == 0:
        return True
    if AMOUNT_ONLY_FRAGMENT_RE.fullmatch(clean):
        return True
    if TRAILING_SOURCE_HINT_RE.search(clean) and event_hits == 0:
        return True
    if len(entity_hits) >= 2 and event_hits <= 1 and len(clean) <= 12 and not _contains_soft_connector(clean):
        return True
    if len(entity_hits) >= 1 and event_hits == 0 and len(clean) <= 6:
        return True
    return False



def rescue_candidate_score(text: str | None, sentence: bool = False) -> int:
    clean = polish_angle_text(text) if sentence else polish_title_text(text)
    if not clean or is_low_quality_material_candidate(clean, sentence=sentence):
        return -1000
    event_hits = _count_term_hits(clean, EVENTFUL_TERMS)
    entity_hits = len(_collect_term_hits(clean, ENTITY_HINT_TERMS))
    score = line_quality_score(clean) if sentence else title_quality_score(clean)
    score += event_hits * 10
    score += min(8, entity_hits * 3)
    if any(term in clean for term in EVENT_NOUN_PRIORITY):
        score += 6
    if _contains_soft_connector(clean):
        score += 4
    if len(clean) <= 6 and event_hits <= 1:
        score -= 18
    return score



def choose_best_line(*candidates: str | None, fallback: str = "相关事件出现新进展") -> str:
    best = ""
    best_score = -10**9
    for candidate in candidates:
        clean = polish_angle_text(candidate)
        score = line_quality_score(clean)
        if score > best_score:
            best = clean
            best_score = score
    if best and best_score >= 0:
        return best
    fallback_clean = polish_angle_text(fallback)
    return fallback_clean or "相关事件出现新进展"


def collect_member_candidates(event: dict[str, Any], include_summaries: bool = False) -> list[str]:
    out: list[str] = []
    card = event.get("event_card") or {}
    for source in card.get("primary_sources") or []:
        title = source.get("title")
        if title:
            out.append(title)
    for member in card.get("raw_members") or []:
        title = member.get("title")
        if title:
            out.append(title)
    for member in event.get("members") or []:
        title = member.get("title")
        if title:
            out.append(title)
        if include_summaries:
            summary = member.get("summary")
            if summary:
                out.append(summary)
    return out



def material_semantic_units(text: str | None) -> list[str]:
    clean = polish_angle_text(text)
    if not clean:
        return []

    units: list[str] = []
    for term in _collect_term_hits(clean, ENTITY_HINT_TERMS):
        if term not in units:
            units.append(term)
    for term in _collect_term_hits(clean, EVENTFUL_TERMS):
        if term not in units:
            units.append(term)

    fragments = [fragment.strip(" ，。；;:：") for fragment in re.split(r"[，、]+", clean) if fragment.strip(" ，。；;:：")]
    for fragment in fragments:
        if len(fragment) < 2 or len(fragment) > 18:
            continue
        if fragment in GENERIC_BAD_TITLES or fragment in GENERIC_FALLBACK_TITLES or fragment in FRAGMENT_ONLY_TITLES:
            continue
        if _count_term_hits(fragment, ENTITY_HINT_TERMS | EVENTFUL_TERMS) == 0:
            continue
        if fragment not in units:
            units.append(fragment)
    return units[:8]


def material_consensus_counts(materials: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for material in materials:
        for unit in dict.fromkeys(material_semantic_units(material)):
            counts[unit] = counts.get(unit, 0) + 1
    return counts


def material_consensus_score(text: str | None, counts: dict[str, int]) -> int:
    score = 0
    for unit in material_semantic_units(text):
        repeats = max(0, counts.get(unit, 0) - 1)
        if repeats <= 0:
            continue
        score += repeats * (3 if unit in EVENTFUL_TERMS or unit in ENTITY_HINT_TERMS else 2)
    return min(18, score)


def material_axis_units(text: str | None) -> list[str]:
    clean = polish_angle_text(text)
    if not clean:
        return []

    units: list[str] = []
    for term in _collect_term_hits(clean, EVENTFUL_TERMS):
        if term not in units:
            units.append(term)

    fragments = [fragment.strip(" ，。；;:：") for fragment in re.split(r"[，、]+", clean) if fragment.strip(" ，。；;:：")]
    for fragment in fragments:
        if len(fragment) < 2 or len(fragment) > 18:
            continue
        if fragment in GENERIC_BAD_TITLES or fragment in GENERIC_FALLBACK_TITLES or fragment in FRAGMENT_ONLY_TITLES:
            continue
        if _count_term_hits(fragment, EVENTFUL_TERMS) == 0:
            continue
        if fragment not in units:
            units.append(fragment)
    return units[:6]


def material_axis_consensus_counts(materials: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for material in materials:
        for unit in dict.fromkeys(material_axis_units(material)):
            counts[unit] = counts.get(unit, 0) + 1
    return counts


def material_axis_consensus_score(text: str | None, counts: dict[str, int]) -> int:
    score = 0
    for unit in material_axis_units(text):
        repeats = max(0, counts.get(unit, 0) - 1)
        if repeats <= 0:
            continue
        score += repeats * (4 if unit in EVENTFUL_TERMS else 3)
    return min(20, score)


def collect_member_title_candidates(event: dict[str, Any]) -> list[str]:
    raw_candidates: list[str] = []
    card = event.get("event_card") or {}
    raw_candidates.extend(collect_member_candidates(event, include_summaries=True))
    for key in ("what_happened_zh", "what_happened", "summary_zh", "summary"):
        value = card.get(key)
        if value:
            raw_candidates.append(value)
    for key in ("summary_material_zh", "summary_material"):
        value = event.get(key)
        if value:
            raw_candidates.append(value)

    out: list[str] = []
    seen = set()
    for candidate in raw_candidates:
        clean = polish_title_text(candidate)
        if not clean or clean in seen:
            continue
        if is_low_quality_material_candidate(clean):
            continue
        if title_quality_score(clean) < 8:
            continue
        if is_fragmentary_line(clean):
            continue
        out.append(clean)
        seen.add(clean)

    consensus = material_consensus_counts(out)
    axis_consensus = material_axis_consensus_counts(out)
    out.sort(
        key=lambda candidate: (
            material_axis_consensus_score(candidate, axis_consensus),
            material_consensus_score(candidate, consensus),
            title_quality_score(candidate),
            len(candidate),
        ),
        reverse=True,
    )
    return out



def _join_subject_terms(terms: list[str]) -> str:
    unique: list[str] = []
    for term in terms:
        if term not in unique:
            unique.append(term)
    if not unique:
        return ""
    if len(unique) == 1:
        return unique[0]
    if len(unique) == 2:
        return f"{unique[0]}与{unique[1]}"
    return "、".join(unique[:-1]) + f"与{unique[-1]}"



def collect_angle_materials(event: dict[str, Any]) -> list[str]:
    card = event.get("event_card") or {}
    materials: list[str] = []
    for value in (
        card.get("what_happened_zh"),
        card.get("what_happened"),
        card.get("summary_zh"),
        card.get("summary"),
        event.get("summary_material_zh"),
        event.get("summary_material"),
        event.get("representative_title_zh"),
        event.get("representative_title"),
        event.get("event_title_zh"),
        event.get("event_title"),
    ):
        if value:
            materials.append(value)
    materials.extend(collect_member_candidates(event, include_summaries=True))
    return materials



def has_military_role_drift(current: str | None, rescue: str | None) -> bool:
    current_clean = polish_title_text(current)
    rescue_clean = polish_title_text(rescue)
    if not current_clean or not rescue_clean:
        return False
    rescue_subject, rescue_target = news_demo._military_extract_roles(rescue_clean)
    current_subject, current_target = news_demo._military_extract_roles(current_clean)
    if not (rescue_subject and rescue_target):
        return False
    if current_target == rescue_target and current_subject and current_subject != rescue_subject:
        return True
    if current_target == rescue_target and not current_subject:
        return True
    if current_subject == rescue_target and not current_target:
        return True
    return False



def looks_like_generic_military_tension_surface(text: str | None) -> bool:
    clean = polish_angle_text(text)
    if not clean:
        return False
    if not any(term in clean for term in GENERIC_MILITARY_TENSION_TERMS):
        return False
    if "与" not in clean and "和" not in clean:
        return False
    if _count_term_hits(clean, MILITARY_ATTACK_TERMS) > 0:
        return False
    if len(_collect_term_hits(clean, ENTITY_HINT_TERMS)) < 2:
        return False
    return True



def has_military_anchor_subject_target_flip(candidate: str | None, anchor: str | None) -> bool:
    candidate_clean = polish_title_text(candidate)
    anchor_clean = polish_title_text(anchor)
    if not candidate_clean or not anchor_clean:
        return False
    anchor_subject, anchor_target = news_demo._military_extract_roles(anchor_clean)
    candidate_subject, candidate_target = news_demo._military_extract_roles(candidate_clean)
    candidate_actions = _collect_term_hits(candidate_clean, MILITARY_ATTACK_TERMS)
    anchor_actions = _collect_term_hits(anchor_clean, MILITARY_ATTACK_TERMS)
    if not anchor_subject or not candidate_actions or not anchor_actions:
        return False
    if (not candidate_subject or not candidate_target) and candidate_actions:
        action = candidate_actions[0]
        if action in candidate_clean:
            head, tail = candidate_clean.split(action, 1)
            head = head.strip(" ，。；;:：-—|")
            tail = tail.strip(" ，。；;:：-—|")
            if head and tail:
                candidate_subject = candidate_subject or head
                candidate_target = candidate_target or tail
    if not candidate_subject or not candidate_target:
        return False
    if candidate_target != anchor_subject or candidate_subject == anchor_subject:
        return False
    if anchor_target and candidate_target != anchor_target:
        return False
    return candidate_actions[0] == anchor_actions[0]



def is_off_axis_military_surface(candidate: str | None, anchor: str | None) -> bool:
    candidate_clean = polish_angle_text(candidate)
    anchor_clean = polish_title_text(anchor)
    if not candidate_clean or not anchor_clean:
        return False
    if looks_like_generic_military_tension_surface(candidate_clean) and news_demo.has_strong_military_axis(anchor_clean):
        return True
    if has_military_role_drift(candidate_clean, anchor_clean):
        return True
    if has_military_anchor_subject_target_flip(candidate_clean, anchor_clean):
        return True
    return False



def is_same_attack_target_upgrade(base: str | None, candidate: str | None) -> bool:
    base_clean = polish_title_text(base)
    candidate_clean = polish_title_text(candidate)
    if not base_clean or not candidate_clean or base_clean == candidate_clean:
        return False
    base_subject, base_target = news_demo._military_extract_roles(base_clean)
    candidate_subject, candidate_target = news_demo._military_extract_roles(candidate_clean)
    if not (base_subject and candidate_subject and candidate_target):
        return False
    if base_target or base_subject != candidate_subject:
        return False
    base_action = next((term for term in _collect_term_hits(base_clean, MILITARY_ATTACK_TERMS) if term in MILITARY_ATTACK_TERMS), "")
    candidate_action = next((term for term in _collect_term_hits(candidate_clean, MILITARY_ATTACK_TERMS) if term in MILITARY_ATTACK_TERMS), "")
    return bool(base_action and base_action == candidate_action)



def is_subject_only_attack_title(text: str | None) -> bool:
    clean = polish_title_text(text)
    if not clean:
        return False
    subject, target = news_demo._military_extract_roles(clean)
    if not subject or target:
        return False
    action = next((term for term in _collect_term_hits(clean, MILITARY_ATTACK_TERMS) if term in MILITARY_ATTACK_TERMS), "")
    return bool(action)



def has_person_subject_military_attack_title(text: str | None) -> bool:
    clean = polish_title_text(text)
    if not clean:
        return False
    person_terms = getattr(news_demo, "MILITARY_PERSON_TERMS", set())
    subject, _target = news_demo._military_extract_roles(clean)
    if subject and subject in person_terms:
        action = next((term for term in _collect_term_hits(clean, MILITARY_ATTACK_TERMS) if term in MILITARY_ATTACK_TERMS), "")
        if action:
            return True

    lead_person = next((term for term in sorted(person_terms, key=len, reverse=True) if clean.startswith(term)), "")
    if not lead_person:
        return False
    body = clean[len(lead_person):].strip(" ，。；;:：-—|")
    if not body or not any(term in body for term in MILITARY_ATTACK_TERMS):
        return False
    return bool(PERSON_LED_MILITARY_ATTACK_BODY_RE.match(body))



def is_weak_subject_only_attack_title(text: str | None) -> bool:
    clean = polish_title_text(text)
    if not clean or not is_subject_only_attack_title(clean):
        return False
    if "对" in clean:
        return False
    if any(term in clean for term in {"发动", "持续", "继续"}):
        return False
    return True



def has_launch_subject_only_attack_title(text: str | None) -> bool:
    clean = polish_title_text(text)
    if not clean or not is_subject_only_attack_title(clean):
        return False
    if "对" in clean:
        return False
    return "发动" in clean



def has_target_backed_military_support(materials: list[str]) -> bool:
    for candidate in news_demo._military_material_cn_candidates(materials):
        _subject, target = news_demo._military_extract_roles(candidate)
        if target:
            return True
    return False



def has_fragment_backed_launch_subject_only_support(text: str | None, materials: list[str]) -> bool:
    anchor = polish_title_text(text)
    candidates: list[str] = []
    for candidate in news_demo._military_material_cn_candidates(materials):
        clean = polish_title_text(candidate)
        if not clean or clean in candidates:
            continue
        candidates.append(clean)
    if len(candidates) >= 2:
        return True
    if anchor:
        return any(candidate != anchor for candidate in candidates)
    return False



def should_demote_launch_subject_only_attack_title(text: str | None, materials: list[str]) -> bool:
    return (
        has_launch_subject_only_attack_title(text)
        and not has_target_backed_military_support(materials)
        and not has_fragment_backed_launch_subject_only_support(text, materials)
    )



def compose_rescue_phrase(materials: list[str], fallback_subject: str = "", sentence: bool = False) -> str:
    normalizer = polish_angle_text if sentence else polish_title_text
    cleaned: list[str] = []
    hint_candidates: list[str] = []
    seen: set[str] = set()
    for material in materials:
        candidate = normalizer(material)
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if looks_like_weak_geopolitical_surface(candidate):
            continue
        hint_candidates.append(candidate)
        if is_low_quality_material_candidate(candidate, sentence=sentence):
            continue
        cleaned.append(candidate)

    strong_candidates = [candidate for candidate in cleaned if not is_fragmentary_line(candidate) and not is_low_signal_title(candidate)]
    if strong_candidates:
        consensus = material_consensus_counts(cleaned or hint_candidates)
        return max(
            strong_candidates,
            key=lambda candidate: (
                rescue_candidate_score(candidate, sentence=sentence) + material_consensus_score(candidate, consensus),
                line_quality_score(candidate) if sentence else title_quality_score(candidate),
            ),
        )

    subject_terms: list[str] = []
    for candidate in hint_candidates:
        has_rescue_event_signal = _count_term_hits(candidate, EVENTFUL_TERMS) > 0 or any(term in candidate for term in {"发动", "新一轮"})
        if not has_rescue_event_signal and not _contains_soft_connector(candidate):
            continue
        for term in _collect_term_hits(candidate, ENTITY_HINT_TERMS):
            if term not in subject_terms:
                subject_terms.append(term)
            if len(subject_terms) >= 3:
                break
        if len(subject_terms) >= 3:
            break

    fallback_clean = normalizer(fallback_subject) if fallback_subject else ""
    if fallback_clean and is_low_quality_material_candidate(fallback_clean, sentence=sentence):
        fallback_clean = ""
    if subject_terms:
        subject = _join_subject_terms(subject_terms)
    elif fallback_clean and not is_fragmentary_line(fallback_clean) and fallback_clean not in GENERIC_FALLBACK_TITLES:
        subject = fallback_clean
    else:
        subject = ""

    main_event = ""
    for term in EVENT_NOUN_PRIORITY:
        if any(term in candidate for candidate in hint_candidates):
            main_event = term
            break

    has_launch = any("发动" in candidate for candidate in hint_candidates)
    has_new_round = any("新一轮" in candidate for candidate in hint_candidates)

    if subject and main_event == "打击":
        preferred_subject_terms = [term for term in subject_terms if term not in {"特朗普", "习近平", "普京", "拜登"}]
        if preferred_subject_terms:
            subject = preferred_subject_terms[0]
        prefix = "发动" if has_launch and "发动" not in subject else ""
        qualifier = "新一轮" if has_new_round else ""
        attack_phrase = f"{subject}{prefix}{qualifier}打击"
        if is_weak_subject_only_attack_title(attack_phrase):
            return ""
        return attack_phrase
    if subject and main_event in {"峰会", "会谈", "谈判", "磋商"}:
        return f"{subject}{main_event}相关议题" + ("仍在发酵" if sentence else "")
    if subject and main_event:
        qualifier = "新一轮" if has_new_round and main_event in {"制裁", "部署", "援助", "冲突", "局势", "交锋"} else ""
        return f"{subject}{qualifier}{main_event}" + ("持续发酵" if sentence and main_event in {"峰会", "会谈", "谈判", "磋商", "冲突", "局势", "交锋"} else "")
    if subject and sentence:
        return f"{subject}相关进展仍在发酵"
    return subject



def clean_source_label(source: str | None) -> str:
    clean = news_demo.chineseize_source_name(source)
    clean = news_demo.strip_foreign_surface_noise(clean).strip(" -–—|，。；;:：")
    if not clean or clean in {"媒体来源", "未知来源"}:
        return ""
    if len(clean) <= 1:
        return ""
    if any(ch.isdigit() for ch in clean):
        return ""
    if clean in GENERIC_SOURCE_WORDS:
        return ""
    if clean in EVENT_LIKE_SOURCE_LABELS:
        return ""
    if not news_demo.contains_cjk(clean):
        return ""
    if clean not in SOURCE_LABEL_TITLES and not SOURCE_LIKE_FRAGMENT_RE.search(clean):
        return ""
    return clean



def shorten(text: str, limit: int) -> str:
    text = clean_text(text)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"



def as_cn_sentence(text: str, limit: int) -> str:
    text = shorten(text, limit).rstrip("。.!?！？")
    if not text:
        return ""
    return text + "。"



def dedupe_lead(title: str, body: str) -> str:
    title = clean_text(title)
    body = clean_text(body)
    if not body:
        return ""
    lowered_title = title.lower()
    lowered_body = body.lower()
    if lowered_body.startswith(lowered_title):
        body = body[len(title):].lstrip("：:，,。. ")
    return body



def normalize_compare(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", clean_text(text).lower()).strip()



def is_similar_line(a: str, b: str) -> bool:
    na = normalize_compare(a)
    nb = normalize_compare(b)
    return bool(na and nb and (na == nb or na in nb or nb in na))



def topic_label(topics: tuple[str, ...]) -> str:
    mapping = {
        "military": "军事",
        "geopolitics": "地缘政治",
        "politics": "政治",
    }
    return "、".join(mapping.get(topic, topic) for topic in topics)



def category_label(category: str) -> str:
    return {"military": "军事", "geopolitics": "地缘政治", "politics": "政治"}.get(category, category)



def _clean_overlay_text(text: str, limit: int = 28) -> str:
    return shorten(clean_text(text).rstrip("。.!?！？"), limit)



def build_video_metric_overlay(event: dict[str, Any], source_labels: list[str]) -> str:
    overlay_parts = [f"{event['member_count']}条相近报道"]
    if source_labels:
        overlay_parts.append("来源：" + "、".join(source_labels[:3]))
    overlay_parts.extend([f"热度{event['heat_score']}", f"相关性{event['relevance_score']}"])
    return "｜".join(overlay_parts)



def build_video_segment_shot_hint(category: str, role: str) -> str:
    shot_hints = {
        "military": {
            "headline": "先打标题卡，再切地图/兵力或装备相关素材",
            "detail": "补一张行动线路、地点或时间线信息卡",
            "proof": "用来源条和数据角标收住画面",
        },
        "geopolitics": {
            "headline": "先打标题卡，再切谈判地点、人物或会场素材",
            "detail": "补一张议题关系图或时间线卡",
            "proof": "用来源条和关键数据角标收住画面",
        },
        "politics": {
            "headline": "先打标题卡，再切人物、会场或投票画面",
            "detail": "补一张议题脉络或结果变化信息卡",
            "proof": "用来源条和票数/热度角标收住画面",
        },
    }
    defaults = {
        "headline": "先打标题卡，再切主题素材",
        "detail": "补一张解释当前进展的信息卡",
        "proof": "用来源条和数据角标收住画面",
    }
    return shot_hints.get(category, {}).get(role, defaults[role])



def _count_readable_chars(text: str | None) -> int:
    clean = clean_text(text).rstrip("。.!?！？")
    return len(re.sub(r"\s+", "", clean))



def _split_text_for_subtitles(text: str, max_chars: int) -> list[str]:
    clean = clean_text(text).rstrip("。.!?！？")
    if not clean:
        return []

    units: list[str] = []
    for fragment in re.split(r"[，。；;:：！？!?]+", clean):
        fragment = fragment.strip(" ，。；;:：！？!?")
        if not fragment:
            continue
        while len(fragment) > max_chars:
            units.append(fragment[:max_chars])
            fragment = fragment[max_chars:]
        if fragment:
            units.append(fragment)

    groups: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + 1 + len(unit) > max_chars:
            groups.append(current)
            current = unit
        elif current:
            current = f"{current}，{unit}"
        else:
            current = unit
    if current:
        groups.append(current)

    if len(groups) >= 2 and len(groups[-1]) < 4:
        previous = groups[-2]
        steal = min(4 - len(groups[-1]), max(0, len(previous) - 8))
        if steal > 0:
            groups[-2] = previous[:-steal]
            groups[-1] = previous[-steal:] + groups[-1]
    return groups



def build_video_pace_hint(estimated_duration_sec: float) -> str:
    if estimated_duration_sec <= 2.8:
        return "fast"
    if estimated_duration_sec <= 4.8:
        return "steady"
    return "extended"



def estimate_video_beat_duration(voiceover: str | None, on_screen_text: str | None, role: str) -> float:
    spoken_chars = _count_readable_chars(voiceover)
    overlay_chars = _count_readable_chars(on_screen_text)
    base_seconds = VIDEO_BEAT_BASE_SECONDS.get(role, 1.8)
    spoken_seconds = spoken_chars / DEFAULT_VIDEO_CHARS_PER_SECOND if spoken_chars else 0.0
    overlay_seconds = min(1.2, overlay_chars * 0.03) if overlay_chars else 0.0
    return round(max(1.2, base_seconds + spoken_seconds + overlay_seconds), 1)



def build_video_subtitle_groups(
    text: str | None,
    role: str,
    *,
    max_chars: int | None = None,
    total_duration: float | None = None,
) -> list[dict[str, Any]]:
    max_chars = max_chars or VIDEO_BEAT_MAX_SUBTITLE_CHARS.get(role, 14)
    groups = _split_text_for_subtitles(text or "", max_chars)
    if not groups:
        return []

    total_chars = max(1, sum(len(group) for group in groups))
    total_duration = max(1.0, round(total_duration if total_duration is not None else estimate_video_beat_duration(text, "", role) - 0.4, 1))
    remaining = total_duration
    subtitle_groups: list[dict[str, Any]] = []
    for idx, group in enumerate(groups, start=1):
        if idx == len(groups):
            group_duration = round(max(0.8, remaining), 1)
        else:
            group_duration = round(max(0.8, total_duration * (len(group) / total_chars)), 1)
            remaining = round(max(0.8 * (len(groups) - idx), remaining - group_duration), 1)
        subtitle_groups.append({
            "group_id": f"{role}-sub-{idx}",
            "text": group,
            "char_count": len(group),
            "estimated_duration_sec": group_duration,
        })
    return subtitle_groups



def estimate_platform_video_beat_duration(base_duration: float, platform: str, role: str) -> float:
    preset = VIDEO_PLATFORM_PACING_PRESETS.get(platform, {})
    multipliers = preset.get("beat_duration_multipliers") or {}
    multiplier = multipliers.get(role, 1.0)
    return round(max(0.8, base_duration * multiplier), 1)



def build_platform_video_beat_pacing(beat: dict[str, Any], platform: str) -> dict[str, Any]:
    preset = VIDEO_PLATFORM_PACING_PRESETS[platform]
    role = beat["role"]
    target_duration = estimate_platform_video_beat_duration(beat["timing"]["estimated_duration_sec"], platform, role)
    max_chars = preset["subtitle_max_chars_per_group"].get(role, beat["timing"]["max_subtitle_chars_per_group"])
    subtitle_total_duration = max(1.0, round(target_duration - 0.4, 1))
    subtitle_groups = build_video_subtitle_groups(
        beat.get("voiceover"),
        role,
        max_chars=max_chars,
        total_duration=subtitle_total_duration,
    )
    return {
        "beat_id": beat["beat_id"],
        "role": role,
        "duration_multiplier": preset["beat_duration_multipliers"].get(role, 1.0),
        "target_timing": {
            "estimated_duration_sec": target_duration,
            "pace_hint": build_video_pace_hint(target_duration),
        },
        "subtitle_strategy": {
            "max_chars_per_group": max_chars,
            "group_count": len(subtitle_groups),
        },
        "subtitle_groups": subtitle_groups,
    }



def build_video_segment_platform_pacing(segment: dict[str, Any]) -> dict[str, Any]:
    beats = segment.get("beats") or []
    segment_type = segment.get("segment_type") or "story"
    out: dict[str, Any] = {}
    for platform, preset in VIDEO_PLATFORM_PACING_PRESETS.items():
        beat_overrides = [build_platform_video_beat_pacing(beat, platform) for beat in beats]
        estimated_duration = round(sum(item["target_timing"]["estimated_duration_sec"] for item in beat_overrides), 1)
        subtitle_group_count = sum(item["subtitle_strategy"]["group_count"] for item in beat_overrides)
        out[platform] = {
            "platform": platform,
            "display_name": preset["display_name"],
            "pace_bias": preset["pace_bias"],
            "subtitle_density": preset["subtitle_density"],
            "segment_strategy": preset["segment_strategy"].get(segment_type, "保持当前段落节奏稳定。"),
            "target_timing": {
                "estimated_duration_sec": estimated_duration,
                "subtitle_group_count": subtitle_group_count,
                "pace_hint": build_video_pace_hint(estimated_duration),
            },
            "beat_overrides": beat_overrides,
        }
    return out



def build_video_outline_platform_pacing(all_segments: list[dict[str, Any]], story_count: int) -> dict[str, Any]:
    segment_order = [segment["segment_id"] for segment in all_segments]
    out: dict[str, Any] = {}
    for platform, preset in VIDEO_PLATFORM_PACING_PRESETS.items():
        segment_refs = []
        estimated_duration = 0.0
        subtitle_group_count = 0
        for segment in all_segments:
            platform_segment = (segment.get("platform_pacing") or {}).get(platform) or {}
            target_timing = platform_segment.get("target_timing") or {}
            estimated_duration += target_timing.get("estimated_duration_sec", 0.0)
            subtitle_group_count += target_timing.get("subtitle_group_count", 0)
            segment_refs.append({
                "segment_id": segment.get("segment_id", ""),
                "segment_type": segment.get("segment_type", "story"),
                "pace_bias": platform_segment.get("pace_bias", preset["pace_bias"]),
                "target_timing": target_timing,
            })
        out[platform] = {
            "platform": platform,
            "display_name": preset["display_name"],
            "pace_bias": preset["pace_bias"],
            "subtitle_density": preset["subtitle_density"],
            "overall_strategy": preset["overall_strategy"],
            "segment_order": segment_order,
            "target_timing": {
                "estimated_duration_sec": round(estimated_duration, 1),
                "story_count": story_count,
                "subtitle_group_count": subtitle_group_count,
            },
            "segment_refs": segment_refs,
        }
    return out



def build_video_segment_timing(beats: list[dict[str, Any]]) -> dict[str, Any]:
    estimated_duration = round(sum(beat["timing"]["estimated_duration_sec"] for beat in beats), 1)
    subtitle_group_count = sum(len(beat["subtitle_groups"]) for beat in beats)
    return {
        "estimated_duration_sec": estimated_duration,
        "subtitle_group_count": subtitle_group_count,
        "pace_hint": build_video_pace_hint(estimated_duration),
    }



def attach_video_segment_pacing(segment: dict[str, Any]) -> dict[str, Any]:
    beats = segment.get("beats") or []
    segment["timing"] = build_video_segment_timing(beats)
    segment["subtitle_pacing"] = [
        {
            "beat_id": beat["beat_id"],
            "role": beat["role"],
            "groups": beat["subtitle_groups"],
        }
        for beat in beats
        if beat["subtitle_groups"]
    ]
    segment["platform_pacing"] = build_video_segment_platform_pacing(segment)
    return segment



def make_video_beat(
    segment_id: str,
    role: str,
    voiceover: str,
    on_screen_text: str,
    visual_cue: str,
    shot_hint: str,
    *,
    source_refs: list[str] | None = None,
) -> dict[str, Any]:
    estimated_duration_sec = estimate_video_beat_duration(voiceover, on_screen_text, role)
    subtitle_groups = build_video_subtitle_groups(voiceover, role)
    return {
        "beat_id": f"{segment_id}-{role}",
        "role": role,
        "voiceover": voiceover,
        "on_screen_text": on_screen_text,
        "visual_cue": visual_cue,
        "shot_hint": shot_hint,
        "source_refs": list(source_refs or []),
        "timing": {
            "estimated_duration_sec": estimated_duration_sec,
            "pace_hint": build_video_pace_hint(estimated_duration_sec),
            "max_subtitle_chars_per_group": VIDEO_BEAT_MAX_SUBTITLE_CHARS.get(role, 14),
        },
        "subtitle_groups": subtitle_groups,
    }



def build_spoken_video_segment(event: dict[str, Any], index: int, total_sections: int | None = None) -> dict[str, Any]:
    card = event.get("event_card") or {}
    refs = [src.get("url") for src in card.get("primary_sources") or [] if src.get("url")][:3]
    event_title, representative_title, angle = build_event_angle(event)
    source_labels = collect_source_labels(event)
    angle_core = dedupe_lead(event_title, angle) or angle
    raw_video_focus = choose_best_line(
        card.get("what_happened_zh"),
        card.get("what_happened"),
        event.get("summary_material_zh"),
        event.get("summary_material"),
        fallback=angle_core,
    )
    video_focus_core = dedupe_lead(event_title, raw_video_focus) or raw_video_focus
    if event.get("category") == "military" and is_off_axis_military_surface(video_focus_core, event_title):
        video_focus_core = angle_core or event_title
    if is_low_signal_title(video_focus_core):
        video_focus_core = angle_core
    editorial_focus = clean_text(video_focus_core).rstrip("。.!?！？") or clean_text(angle_core).rstrip("。.!?！？") or event_title
    spoken_detail_voiceover = as_cn_sentence(f"更具体一点，{angle_core}", 90) if clean_text(angle_core) and not is_similar_line(angle_core, event_title) else ""
    segment_id = f"event-{index}"

    headline_voiceover = build_spoken_section_intro(event_title, index, total_sections)
    proof_voiceover = (
        f"这条目前聚合{event['member_count']}条相近报道，{build_source_follow_sentence(source_labels, spoken=True)}，热度{event['heat_score']}，相关性{event['relevance_score']}。"
        if source_labels
        else f"这条目前聚合{event['member_count']}条相近报道，热度{event['heat_score']}，相关性{event['relevance_score']}。"
    )

    beats = [
        make_video_beat(
            segment_id,
            "headline",
            headline_voiceover,
            _clean_overlay_text(event_title, 26),
            f"标题卡突出{category_label(event['category'])}主线",
            build_video_segment_shot_hint(event.get("category"), "headline"),
            source_refs=refs,
        )
    ]
    if clean_text(editorial_focus) and not is_similar_line(editorial_focus, event_title):
        beats.append(
            make_video_beat(
                segment_id,
                "detail",
                spoken_detail_voiceover,
                _clean_overlay_text(editorial_focus, 30),
                "补一句具体进展或结果，让画面有可切的解释点",
                build_video_segment_shot_hint(event.get("category"), "detail"),
                source_refs=refs,
            )
        )
    beats.append(
        make_video_beat(
            segment_id,
            "proof",
            proof_voiceover,
            build_video_metric_overlay(event, source_labels),
            "来源条 + 热度/相关性角标，给后续剪辑保留证据位",
            build_video_segment_shot_hint(event.get("category"), "proof"),
            source_refs=refs,
        )
    )

    narration = "".join(beat["voiceover"] for beat in beats if beat["voiceover"])
    return attach_video_segment_pacing({
        "segment_id": segment_id,
        "event_id": event.get("event_id") or f"event-{index}",
        "segment_type": "story",
        "headline": event_title,
        "editorial_focus": editorial_focus or event_title,
        "category": event.get("category"),
        "shot_hint": build_video_segment_shot_hint(event.get("category"), "headline"),
        "overlay_text": _clean_overlay_text(event_title, 26),
        "source_labels": source_labels,
        "representative_title": representative_title,
        "beats": beats,
        "references": refs,
        "narration": narration,
    })



def build_video_script_outline(
    script_title: str,
    hook: str,
    opening: str,
    story_segments: list[dict[str, Any]],
    closing: str,
    source_note: str,
    topics: tuple[str, ...],
) -> dict[str, Any]:
    opening_segment = attach_video_segment_pacing({
        "segment_id": "opening",
        "segment_type": "opening",
        "headline": script_title,
        "editorial_focus": topic_label(topics),
        "shot_hint": "先出总标题，再把主线关键词快速打出来",
        "beats": [
            make_video_beat(
                "opening",
                "hook",
                hook,
                _clean_overlay_text(script_title, 24),
                "总标题卡 + 主线关键词闪现",
                "1-2秒内打出总标题，再切主线关键词",
            ),
            make_video_beat(
                "opening",
                "setup",
                opening,
                f"{len(story_segments)}条主线｜{topic_label(topics)}",
                "给观众一个本轮脚本范围的总览卡",
                "总览卡后切到第一条事件",
            ),
        ],
    })
    closing_segment = attach_video_segment_pacing({
        "segment_id": "closing",
        "segment_type": "closing",
        "headline": "收束",
        "editorial_focus": "提醒后续继续跟进",
        "shot_hint": "用收尾卡和来源说明把尾段收住",
        "beats": [
            make_video_beat(
                "closing",
                "wrap",
                closing,
                f"本轮共{len(story_segments)}条主线",
                "收尾卡总结本轮主线数量",
                "收尾卡停留后淡出",
            ),
            make_video_beat(
                "closing",
                "sources",
                source_note,
                _clean_overlay_text(source_note.replace("口播来源说明：", ""), 32),
                "来源说明条，方便后续挂字幕或备注",
                "来源条轻量扫过，不抢正文画面",
            ),
        ],
    })
    all_segments = [opening_segment, *story_segments, closing_segment]
    return {
        "schema_version": VIDEO_SCRIPT_SCHEMA_VERSION,
        "target_platforms": ["bilibili", "youtube"],
        "aspect_ratio": "16:9",
        "voice_language": "zh-CN",
        "opening_segment": opening_segment,
        "story_segments": story_segments,
        "closing_segment": closing_segment,
        "assembly_order": [opening_segment["segment_id"], *[segment["segment_id"] for segment in story_segments], closing_segment["segment_id"]],
        "timing": {
            "estimated_duration_sec": round(sum(segment.get("timing", {}).get("estimated_duration_sec", 0.0) for segment in all_segments), 1),
            "story_count": len(story_segments),
            "subtitle_group_count": sum(segment.get("timing", {}).get("subtitle_group_count", 0) for segment in all_segments),
        },
        "platform_pacing": build_video_outline_platform_pacing(all_segments, len(story_segments)),
    }



def collect_source_labels(event: dict[str, Any], limit: int = 3) -> list[str]:
    labels: list[str] = []
    seen = set()
    card = event.get("event_card") or {}
    for source in card.get("primary_sources") or []:
        label = clean_source_label(source.get("source"))
        if label and label not in seen:
            labels.append(label)
            seen.add(label)
        if len(labels) >= limit:
            return labels
    for source in event.get("sources") or []:
        label = clean_source_label(source)
        if label and label not in seen:
            labels.append(label)
            seen.add(label)
        if len(labels) >= limit:
            return labels
    return labels



def build_event_angle(event: dict[str, Any]) -> tuple[str, str, str]:
    card = event.get("event_card") or {}
    generic_title_fallback = f"{category_label(event['category'])}事件跟进"
    member_titles = collect_member_candidates(event)
    member_lines = collect_member_candidates(event, include_summaries=True)
    member_title_candidates = collect_member_title_candidates(event)
    angle_materials = collect_angle_materials(event)
    axis_source_materials = member_title_candidates + member_titles + angle_materials
    title_consensus = material_consensus_counts(axis_source_materials)
    axis_consensus = material_axis_consensus_counts(axis_source_materials)
    military_materials = angle_materials + member_lines + member_title_candidates + member_titles
    military_rescue_title = ""
    member_consensus_military_title = ""
    if event.get("category") == "military":
        military_rescue_title = news_demo.recover_military_cn_title(
            military_materials,
            fallback="",
        )
        member_consensus_military_title = news_demo.recover_military_cn_title(
            member_lines + member_titles,
            fallback="",
        )

    def _title_axis_score(candidate: str | None) -> int:
        return material_axis_consensus_score(candidate, axis_consensus) + material_consensus_score(candidate, title_consensus)

    event_title = choose_best_title(
        event.get("event_title_zh"),
        event.get("event_title"),
        event.get("representative_title_zh"),
        event.get("representative_title"),
        *member_title_candidates,
        *member_titles,
        fallback=generic_title_fallback,
    )
    representative_title = choose_best_title(
        event.get("representative_title_zh"),
        event.get("representative_title"),
        *member_title_candidates,
        *member_titles,
        event.get("event_title_zh"),
        event.get("event_title"),
        fallback=event_title,
    )
    raw_surface_title = choose_best_title(
        event.get("event_title_zh"),
        event.get("event_title"),
        event.get("representative_title_zh"),
        event.get("representative_title"),
        fallback=generic_title_fallback,
    )
    conservative_military_title = member_consensus_military_title or military_rescue_title

    def _is_demotable_military_surface(candidate: str | None) -> bool:
        clean = polish_title_text(candidate) or candidate or ""
        if event.get("category") != "military":
            return False
        return (
            is_weak_subject_only_attack_title(clean)
            or should_demote_launch_subject_only_attack_title(clean, military_materials)
            or has_person_subject_military_attack_title(clean)
        )

    def _replace_weak_military_surface(current: str | None, fallback: str) -> str:
        clean = polish_title_text(current) or current or ""
        if not _is_demotable_military_surface(clean):
            return clean
        if (
            conservative_military_title
            and not is_low_signal_title(conservative_military_title)
            and not _is_demotable_military_surface(conservative_military_title)
        ):
            return conservative_military_title
        return fallback

    if event.get("category") == "military" and conservative_military_title and not is_low_signal_title(conservative_military_title) and not _is_demotable_military_surface(conservative_military_title):
        if has_person_subject_military_attack_title(event_title):
            event_title = conservative_military_title
        if has_person_subject_military_attack_title(representative_title):
            representative_title = conservative_military_title
        if has_person_subject_military_attack_title(raw_surface_title):
            raw_surface_title = conservative_military_title

    if member_consensus_military_title and not is_low_signal_title(member_consensus_military_title) and not _is_demotable_military_surface(member_consensus_military_title):
        if has_military_role_drift(event_title, member_consensus_military_title) or has_military_role_drift(representative_title, member_consensus_military_title):
            military_rescue_title = member_consensus_military_title

    if military_rescue_title and not is_low_signal_title(military_rescue_title) and not _is_demotable_military_surface(military_rescue_title):
        if has_military_role_drift(event_title, military_rescue_title) or news_demo.should_prefer_military_rescue_title(event_title, military_rescue_title) or is_low_signal_title(event_title) or title_quality_score(military_rescue_title) >= title_quality_score(event_title) + 6:
            event_title = military_rescue_title
        if has_military_role_drift(representative_title, military_rescue_title) or news_demo.should_prefer_military_rescue_title(representative_title, military_rescue_title) or is_low_signal_title(representative_title) or title_quality_score(military_rescue_title) >= title_quality_score(representative_title) + 6:
            representative_title = military_rescue_title
        if news_demo.has_strong_military_axis(military_rescue_title):
            if not news_demo.has_strong_military_axis(event_title):
                event_title = military_rescue_title
            if not news_demo.has_strong_military_axis(representative_title):
                representative_title = military_rescue_title

    event_title = _replace_weak_military_surface(event_title, generic_title_fallback)
    representative_title = _replace_weak_military_surface(representative_title, event_title)
    raw_surface_title = _replace_weak_military_surface(raw_surface_title, generic_title_fallback)

    if is_low_signal_title(event_title) or is_fragmentary_line(event_title):
        replacement = choose_best_title(*member_title_candidates, *member_titles, representative_title, fallback=event_title)
        if not is_low_signal_title(replacement) and not is_fragmentary_line(replacement) and not _is_demotable_military_surface(replacement):
            event_title = replacement
        else:
            rescued_title = compose_rescue_phrase(angle_materials + member_title_candidates + member_titles, fallback_subject=representative_title, sentence=False)
            if rescued_title and not is_low_signal_title(rescued_title) and not _is_demotable_military_surface(rescued_title):
                event_title = rescued_title

    if is_low_signal_title(representative_title) or is_fragmentary_line(representative_title):
        representative_replacement = choose_best_title(*member_title_candidates, *member_titles, event_title, fallback=representative_title)
        if not is_low_signal_title(representative_replacement) and not is_fragmentary_line(representative_replacement) and not _is_demotable_military_surface(representative_replacement):
            representative_title = representative_replacement
        else:
            rescued_representative = compose_rescue_phrase(angle_materials + member_title_candidates + member_titles, fallback_subject=event_title, sentence=False)
            if rescued_representative and not is_low_signal_title(rescued_representative) and not _is_demotable_military_surface(rescued_representative):
                representative_title = rescued_representative

    best_axis_title = choose_best_title(*member_title_candidates, *member_titles, fallback=event_title)
    if best_axis_title and not is_low_signal_title(best_axis_title) and not _is_demotable_military_surface(best_axis_title):
        if _title_axis_score(best_axis_title) >= _title_axis_score(event_title) + 4:
            event_title = best_axis_title
        if _title_axis_score(best_axis_title) >= _title_axis_score(representative_title) + 4:
            representative_title = best_axis_title

    if military_rescue_title and not is_low_signal_title(military_rescue_title) and not _is_demotable_military_surface(military_rescue_title):
        rescue_axis_score = _title_axis_score(military_rescue_title)
        if has_military_role_drift(event_title, military_rescue_title) or news_demo.should_prefer_military_rescue_title(event_title, military_rescue_title) or (
            rescue_axis_score >= _title_axis_score(event_title) - 1 and title_quality_score(military_rescue_title) >= title_quality_score(event_title) - 2
        ):
            event_title = military_rescue_title
        if has_military_role_drift(representative_title, military_rescue_title) or news_demo.should_prefer_military_rescue_title(representative_title, military_rescue_title) or (
            rescue_axis_score >= _title_axis_score(representative_title) - 1 and title_quality_score(military_rescue_title) >= title_quality_score(representative_title) - 2
        ):
            representative_title = military_rescue_title

    raw_surface_blocked = False
    if event.get("category") == "military" and conservative_military_title and not is_low_signal_title(conservative_military_title) and not _is_demotable_military_surface(conservative_military_title):
        raw_surface_blocked = has_military_role_drift(raw_surface_title, conservative_military_title) or news_demo.should_prefer_military_rescue_title(raw_surface_title, conservative_military_title)
    if _is_demotable_military_surface(raw_surface_title):
        raw_surface_blocked = True
    if raw_surface_title and not is_low_signal_title(raw_surface_title) and not raw_surface_blocked:
        if event_title and event_title != raw_surface_title and not is_same_attack_target_upgrade(raw_surface_title, event_title):
            if (event_title.endswith(raw_surface_title) or event_title.startswith(raw_surface_title)) and len(event_title) >= len(raw_surface_title) + 4:
                event_title = raw_surface_title
            elif title_quality_score(raw_surface_title) + 4 >= title_quality_score(event_title):
                event_title = raw_surface_title
        if representative_title and representative_title != raw_surface_title and not is_same_attack_target_upgrade(raw_surface_title, representative_title):
            if (representative_title.endswith(raw_surface_title) or representative_title.startswith(raw_surface_title)) and len(representative_title) >= len(raw_surface_title) + 4:
                representative_title = raw_surface_title
            elif title_quality_score(raw_surface_title) + 4 >= title_quality_score(representative_title):
                representative_title = raw_surface_title
    if event.get("category") == "military" and conservative_military_title and not is_low_signal_title(conservative_military_title) and not _is_demotable_military_surface(conservative_military_title):
        if is_same_attack_target_upgrade(raw_surface_title, event_title) and not is_same_attack_target_upgrade(raw_surface_title, conservative_military_title):
            event_title = conservative_military_title
        if is_same_attack_target_upgrade(raw_surface_title, representative_title) and not is_same_attack_target_upgrade(raw_surface_title, conservative_military_title):
            representative_title = conservative_military_title

    event_title = polish_title_text(event_title) or event_title
    representative_title = polish_title_text(representative_title) or representative_title

    raw_angle = choose_best_line(
        card.get("what_happened_zh"),
        card.get("what_happened"),
        event.get("summary_material_zh"),
        event.get("summary_material"),
        *member_lines,
        *member_title_candidates,
        representative_title,
        fallback=event_title,
    )
    angle_body = polish_angle_text(dedupe_lead(event_title, raw_angle) or raw_angle)
    if is_low_signal_title(angle_body) or is_fragmentary_line(angle_body) or is_similar_line(angle_body, event_title):
        fallback_angle = choose_best_line(*member_lines, *member_title_candidates, representative_title, fallback=event_title)
        candidate = polish_angle_text(dedupe_lead(event_title, fallback_angle) or fallback_angle)
        if clean_text(candidate):
            angle_body = candidate
    if is_low_signal_title(angle_body) or is_fragmentary_line(angle_body) or is_similar_line(angle_body, event_title):
        if military_rescue_title and not is_low_signal_title(military_rescue_title) and not _is_demotable_military_surface(military_rescue_title):
            angle_body = military_rescue_title
        else:
            rescued_angle = compose_rescue_phrase(angle_materials + member_title_candidates + [event_title, representative_title], fallback_subject=event_title or representative_title, sentence=True)
            if rescued_angle:
                angle_body = rescued_angle
    if is_low_signal_title(angle_body) or is_fragmentary_line(angle_body):
        if military_rescue_title and not is_low_signal_title(military_rescue_title) and not _is_demotable_military_surface(military_rescue_title):
            angle_body = military_rescue_title
        else:
            strong_member_title = choose_best_title(*member_title_candidates, fallback=event_title)
            if not is_low_signal_title(strong_member_title) and not is_fragmentary_line(strong_member_title):
                angle_body = strong_member_title
            else:
                angle_body = compose_rescue_phrase(angle_materials + [event_title, representative_title], fallback_subject=event_title or representative_title, sentence=True) or (
                    representative_title if not is_low_signal_title(representative_title) else event_title
                )
    if military_rescue_title:
        rescue_axis_score = _title_axis_score(military_rescue_title)
        if has_military_role_drift(angle_body, military_rescue_title) or news_demo.should_prefer_military_rescue_title(angle_body, military_rescue_title):
            angle_body = military_rescue_title
        elif rescue_axis_score >= _title_axis_score(angle_body) - 1 and title_quality_score(military_rescue_title) >= title_quality_score(angle_body) - 2:
            angle_body = military_rescue_title
        elif news_demo.has_strong_military_axis(military_rescue_title) and not news_demo.has_strong_military_axis(angle_body):
            angle_body = military_rescue_title
    if event.get("category") == "military" and conservative_military_title and not is_low_signal_title(conservative_military_title) and not _is_demotable_military_surface(conservative_military_title):
        if is_same_attack_target_upgrade(raw_surface_title, angle_body) and not is_same_attack_target_upgrade(raw_surface_title, conservative_military_title):
            angle_body = conservative_military_title
    if raw_surface_title and not is_low_signal_title(raw_surface_title) and angle_body and angle_body != raw_surface_title:
        if not is_same_attack_target_upgrade(raw_surface_title, angle_body):
            if (angle_body.endswith(raw_surface_title) or angle_body.startswith(raw_surface_title)) and len(angle_body) >= len(raw_surface_title) + 4:
                angle_body = raw_surface_title
    military_anchor = event_title or conservative_military_title or military_rescue_title
    if event.get("category") == "military" and is_off_axis_military_surface(angle_body, military_anchor):
        angle_body = military_anchor
    if event.get("category") == "military" and (
        is_weak_subject_only_attack_title(angle_body)
        or should_demote_launch_subject_only_attack_title(angle_body, military_materials)
        or has_person_subject_military_attack_title(angle_body)
    ):
        angle_body = military_anchor or generic_title_fallback
    angle_body = polish_angle_text(angle_body) or angle_body
    angle_sentence = as_cn_sentence(angle_body, 90)
    return event_title, representative_title, angle_sentence



def build_spoken_title(events: list[dict[str, Any]], topics: tuple[str, ...]) -> str:
    if not events:
        return f"口播热点速览｜{topic_label(topics)}"
    lead = shorten(build_event_angle(events[0])[0], 24)
    if len(events) == 1:
        return f"口播热点速览｜{lead}"
    return f"口播热点速览｜{lead}等{len(events)}条"



def build_spoken_hook(events: list[dict[str, Any]]) -> str:
    if not events:
        return "今天这一轮监测里，还没有筛出足够强的热点事件。"
    lead_title, _rep_title, lead_angle = build_event_angle(events[0])
    lead_core = dedupe_lead(lead_title, lead_angle) or lead_title
    lead = shorten(lead_core if not is_low_signal_title(lead_core) else lead_title, 28)
    if len(events) == 1:
        return f"今天先抓住一条主线：{lead}。"
    second_title, _second_rep, second_angle = build_event_angle(events[1])
    second_core = dedupe_lead(second_title, second_angle) or second_title
    second = shorten(second_core if not is_low_signal_title(second_core) else second_title, 24)
    if len(events) == 2:
        return f"今天先看{lead}，另一条也得盯住：{second}。"
    return f"今天先抓两条主线：{lead}，以及{second}；后面再补{len(events) - 2}条要一起看的进展。"



def build_spoken_opening(events: list[dict[str, Any]], topics: tuple[str, ...]) -> str:
    if not events:
        return f"这是一份基于当前{topic_label(topics)}事件卡片自动生成的中文口播底稿。"
    return (
        f"这一轮{topic_label(topics)}里，先筛出{len(events)}条值得直接往下讲的线。"
        "下面不绕背景，按短视频旁白的节奏从重点开始过。"
    )



def written_surface_title_score(text: str | None) -> int:
    clean = polish_title_text(text)
    if not clean:
        return -1000
    event_hits = _count_term_hits(clean, EVENTFUL_TERMS)
    entity_hits = len(_collect_term_hits(clean, ENTITY_HINT_TERMS))
    score = title_quality_score(clean)
    if len(clean) <= 18:
        score += 8
    else:
        score -= min(18, len(clean) - 18)
    if len(clean) <= 12 and event_hits >= 1:
        score += 4
    if entity_hits >= 3 and event_hits <= 1:
        score -= 10
    if len(clean) >= 16 and entity_hits >= 2 and event_hits <= 1 and not _contains_soft_connector(clean):
        score -= 10
    if clean.startswith(("以军", "美军", "俄军", "乌军")) and event_hits >= 1:
        score -= 4
    if has_launch_subject_only_attack_title(clean):
        score -= 90
    if has_person_subject_military_attack_title(clean):
        score -= 120
    if "背景下" in clean:
        score -= 6
    if "面向" in clean:
        score -= 4
    if clean.count("在") >= 2 and len(clean) >= 16:
        score -= 6
    return score



def build_written_surface_title(event: dict[str, Any]) -> str:
    fallback_title, _representative_title, _angle = build_event_angle(event)
    raw_title = choose_best_title(
        event.get("event_title_zh"),
        event.get("event_title"),
        event.get("representative_title_zh"),
        event.get("representative_title"),
        fallback=fallback_title,
    )
    surface_title = selection_surface_title(event)
    military_materials = collect_angle_materials(event) + collect_member_candidates(event, include_summaries=True) + collect_member_title_candidates(event) + collect_member_candidates(event)
    if event.get("category") == "military" and fallback_title:
        if should_demote_launch_subject_only_attack_title(raw_title, military_materials):
            return fallback_title if fallback_title != raw_title else (surface_title or fallback_title)
        fallback_score = written_surface_title_score(fallback_title)
        for candidate in (raw_title, surface_title):
            if candidate and news_demo.should_prefer_military_rescue_title(candidate, fallback_title):
                if fallback_score >= written_surface_title_score(candidate):
                    return fallback_title
    candidates = [candidate for candidate in (raw_title, surface_title, fallback_title) if candidate]
    return max(candidates, key=written_surface_title_score, default=fallback_title or surface_title or raw_title)



def build_written_title_candidates(events: list[dict[str, Any]], topics: tuple[str, ...]) -> list[str]:
    def unique_candidates(raw_candidates: list[str], *, keep: int) -> list[str]:
        out: list[str] = []
        for candidate in raw_candidates:
            clean = clean_text(candidate)
            if not clean:
                continue
            if any(is_similar_line(clean, existing) for existing in out):
                continue
            out.append(clean)
        short_candidates = [candidate for candidate in out if len(candidate) <= 20]
        if len(short_candidates) >= keep:
            out = short_candidates + [candidate for candidate in out if len(candidate) > 20]
        return out[:keep]

    if not events:
        base = f"{topic_label(topics)}热点"
        return unique_candidates([
            f"{base}，先留一版草稿",
            f"{base}，先看重点",
            f"{base}，等下一轮补内容",
            f"{base}，先放模板空位",
        ], keep=4)

    if len(events) == 1:
        surface_title = build_written_surface_title(events[0])
        primary = clean_text(surface_title)
        if len(primary) > 18:
            primary = f"{shorten(surface_title, 12)}，今晚先看"
        lead = shorten(surface_title, 12)
        return unique_candidates([
            primary,
            f"{lead}｜先抓重点",
            f"{lead}，先留短稿",
            f"{lead}，继续跟进",
        ], keep=4)

    lead = shorten(build_written_surface_title(events[0]), 10)
    count = len(events)
    return unique_candidates([
        f"今晚热点先看{lead}等{count}条",
        f"{lead}等{count}条，今晚先看",
        f"{lead}等{count}条，先看重点",
        f"{lead}等{count}条，先看主线",
        f"{lead}等{count}条，先看变化",
    ], keep=4)



def build_written_title_options(events: list[dict[str, Any]], topics: tuple[str, ...]) -> list[str]:
    candidates = build_written_title_candidates(events, topics)
    return candidates[1:4]



def build_written_title(events: list[dict[str, Any]], topics: tuple[str, ...]) -> str:
    candidates = build_written_title_candidates(events, topics)
    return candidates[0] if candidates else f"{topic_label(topics)}热点"



def build_written_intro(events: list[dict[str, Any]], topics: tuple[str, ...]) -> str:
    if not events:
        return f"这一轮{topic_label(topics)}暂未筛出足够强的事件样本，小红书草稿先留空。"
    lead_titles = [shorten(build_written_surface_title(event), 18) for event in events[:2]]
    if len(events) > 2:
        lead_preview = "、".join(lead_titles) + f"等{len(events)}条"
    elif len(events) == 2:
        lead_preview = "、".join(lead_titles)
    else:
        lead_preview = lead_titles[0]
    if len(events) == 1:
        return f"先放一版可直接改成小红书正文的草稿：主线是{lead_preview}。结构先按“抛结论、补细节、留关注点”来排，方便继续改稿。"
    return f"先放一版可直接改成小红书正文的热点草稿：这一轮挑出{len(events)}条，主线是{lead_preview}。每条都按“先抛结论—再补细节—最后留关注点”的顺序排。"



def build_written_opening_template(events: list[dict[str, Any]], topics: tuple[str, ...]) -> str:
    if not events:
        return f"今天这轮{topic_label(topics)}还没有足够强的热点，先把草稿位留出来。"
    lead_titles = [shorten(build_written_surface_title(event), 18) for event in events[:2]]
    lead_preview = "、".join(lead_titles)
    if len(events) == 1:
        return f"今天先看{lead_preview}，这条线的信息量主要集中在这几个点。"
    return f"今天先看{lead_preview}，这几条里最值得先写的是前排那条。"



def build_written_interaction_prompt(events: list[dict[str, Any]]) -> str:
    if not events:
        return "等下一轮热点更清晰后，再继续补成稿。"
    if len(events) == 1:
        return "如果继续扩写，我会优先补新增动作、直接回应和后续影响。"
    return "如果继续扩写，可以先挑其中一条写成完整正文，再把其余几条压成列表收束。"



def build_written_hashtags(events: list[dict[str, Any]], topics: tuple[str, ...]) -> list[str]:
    topic_tags = {
        "military": "军事热点",
        "geopolitics": "国际局势",
        "politics": "政治观察",
    }
    tags: list[str] = []
    for topic in topics:
        tag = topic_tags.get(topic)
        if tag:
            tags.append(tag)
    if events:
        lead = re.sub(r"[，。；;:：！？!?、\s]+", "", shorten(build_written_surface_title(events[0]), 14))
        if lead:
            tags.append(lead)
    tags.extend(["今日热点", "信息整理"])

    out: list[str] = []
    for tag in tags:
        tag = clean_text(tag).replace(" ", "")
        if not tag:
            continue
        hashtag = f"#{tag}"
        if hashtag not in out:
            out.append(hashtag)
    return out[:5]



def build_spoken_section_intro(event_title: str, index: int, total_sections: int | None = None) -> str:
    title_sentence = as_cn_sentence(event_title, 90)
    if total_sections == 1:
        return f"这一条先看{title_sentence}"
    if index == 1:
        return f"第一条先看{title_sentence}"
    if total_sections == 2 and index == 2:
        return f"另一条再看{title_sentence}"
    if total_sections and index == total_sections:
        return f"最后一条看{title_sentence}"
    return f"再看第{index}条，{title_sentence}"



def build_source_follow_sentence(source_labels: list[str], *, spoken: bool) -> str:
    if not source_labels:
        return ""
    joined = "、".join(source_labels[:3])
    if spoken:
        return f"{joined}都在跟" if len(source_labels) > 1 else f"{joined}在跟"
    return f"{joined}均有跟进" if len(source_labels) > 1 else f"{joined}在跟进"



def build_written_military_fallback_line(event_title: str) -> str:
    clean = polish_angle_text(event_title)
    if not clean:
        return "这一条先看动作本身，再看后续回应。"

    subject, target = news_demo._military_extract_roles(clean)
    attack_action = next((term for term in _collect_term_hits(clean, MILITARY_ATTACK_TERMS) if term in MILITARY_ATTACK_TERMS), "")
    if attack_action:
        if subject and target:
            return f"这一条重点看{subject}对{target}的{attack_action}动作和后续回应。"
        if subject:
            return f"这一条重点看{subject}这条线的{attack_action}动作和后续回应。"
        if target:
            return f"这一条重点看对{target}的{attack_action}动作和后续回应。"
        return f"这一条重点看{attack_action}动作和后续回应。"

    if "军事飞行" in clean or any(term in clean for term in ("军机", "战机", "飞行")):
        return "这一条重点看飞行动作有没有继续扩大，再看后续回应。"
    if any(term in clean for term in ("军事演习", "军演", "演习")):
        return "这一条重点看演习范围和动作变化，再看后续回应。"
    if "部署" in clean:
        return "这一条重点看部署动作有没有继续变化，再看后续回应。"
    return "这一条先看动作本身，再看后续回应。"



def build_written_section_intro(event: dict[str, Any], event_title: str, angle_core: str) -> str:
    card = event.get("event_card") or {}
    candidate_materials = [
        angle_core,
        dedupe_lead(event_title, card.get("what_happened_zh") or card.get("what_happened") or ""),
        dedupe_lead(event_title, card.get("summary_zh") or card.get("summary") or ""),
        dedupe_lead(event_title, event.get("summary_material_zh") or event.get("summary_material") or ""),
    ]
    for member in event.get("members") or []:
        summary = member.get("summary")
        if summary:
            candidate_materials.append(dedupe_lead(event_title, summary))

    for candidate in candidate_materials:
        clean = polish_angle_text(candidate)
        if not clean or is_similar_line(clean, event_title):
            continue
        if event.get("category") == "military" and is_off_axis_military_surface(clean, event_title):
            continue
        if event.get("category") == "military" and has_person_subject_military_attack_title(clean):
            continue
        allow_short_follow_line = (
            event.get("category") == "military"
            and _count_term_hits(event_title, MILITARY_ATTACK_TERMS) == 0
            and len(clean) <= 12
            and any(term in clean for term in {"继续", "推进", "扩大", "发酵", "升温", "遇阻", "承压", "反复"})
        )
        if is_fragmentary_line(clean) and not allow_short_follow_line:
            continue
        if is_low_signal_title(clean) and line_quality_score(clean) < 16 and not allow_short_follow_line:
            continue
        return as_cn_sentence(clean, 72)

    if event.get("category") == "military" and news_demo.has_strong_military_axis(event_title):
        fallback = build_written_military_fallback_line(event_title)
        if not is_similar_line(fallback, event_title):
            return fallback
        return "这一条先看动作本身，再看后续回应。"

    fallback = {
        "military": "这一条先看动作本身，再看后续回应。",
        "geopolitics": "这一条先看各方动作，再看谈判有没有推进。",
        "politics": "这一条先看关键表态，再看后续怎么落地。",
    }.get(event.get("category"), "这一条先看眼前动作，再看后续表态。")
    return fallback if not is_similar_line(fallback, event_title) else as_cn_sentence(shorten(event_title, 28), 72)



def build_written_follow_line(event: dict[str, Any]) -> str:
    category = event.get("category")
    if category == "military":
        return "后续可以继续盯新增动作、目标变化和回应表态。"
    if category == "geopolitics":
        return "后续可以继续盯谈判安排、各方表态和是否出现新进展。"
    if category == "politics":
        return "后续可以继续盯投票走向、关键表态和实际落地动作。"
    return "后续可以继续盯这条线有没有新的动作和表态。"



def build_script_event_id(event: dict[str, Any], index: int) -> str:
    return str(event.get("event_id") or event.get("event_key") or f"event-{index}")



def build_section(event: dict[str, Any], index: int, mode: str = DEFAULT_OUTPUT_MODE, total_sections: int | None = None) -> dict[str, Any]:
    card = event.get("event_card") or {}
    sources = card.get("primary_sources") or []
    refs = [src.get("url") for src in sources if src.get("url")][:3]
    event_id = build_script_event_id(event, index)
    downstream_key = f"event-{index}"
    event_title, representative_title, angle = build_event_angle(event)
    source_labels = collect_source_labels(event)
    source_summary = f"；核心来源包括{'、'.join(source_labels)}" if source_labels else ""

    if mode == "written":
        written_surface_title = build_written_surface_title(event)
        written_angle_core = dedupe_lead(written_surface_title, angle) or angle
        section_title = f"{index}. {shorten(written_surface_title, 30)}"
        intro = build_written_section_intro(event, written_surface_title, written_angle_core)
        source_follow = build_source_follow_sentence(source_labels, spoken=False)
        hook = as_cn_sentence(shorten(written_surface_title, 30), 72)
        angle_line = intro if clean_text(intro) else hook
        support_line = f"聚合{event['member_count']}条相近报道；热度{event['heat_score']}，相关性{event['relevance_score']}。"
        if source_follow:
            support_line = f"{source_follow}；热度{event['heat_score']}，相关性{event['relevance_score']}。"
        follow_line = build_written_follow_line(event)
        facts = [
            hook,
            angle_line,
            support_line,
            follow_line,
        ]
        compact_representative = shorten(representative_title, 40)
        if compact_representative and not is_similar_line(compact_representative, written_surface_title):
            facts.append(f"代表性表述偏向“{compact_representative}”。")
        body = f"先抛一句：{hook}"
        if not is_similar_line(angle_line, hook):
            body += f"再补一句：{angle_line}"
        body += f"然后带信息：{support_line}最后留个关注点：{follow_line}"
        return {
            "event_id": event_id,
            "downstream_key": downstream_key,
            "section_title": section_title,
            "intro": hook,
            "hook": hook,
            "angle_line": angle_line,
            "support_line": support_line,
            "follow_line": follow_line,
            "body": body,
            "key_points": facts,
            "references": refs,
        }

    video_segment = build_spoken_video_segment(event, index, total_sections=total_sections)
    section_title = f"第{index}条｜{shorten(event_title, 34)}"
    key_points = [
        angle,
        f"分类：{category_label(event['category'])}；热度 {event['heat_score']}；相关性 {event['relevance_score']}",
        f"聚合了 {event['member_count']} 条相近报道，涉及 {event['source_count']} 个来源{source_summary}",
        f"代表性标题：{shorten(representative_title, 60)}",
    ]
    return {
        "event_id": event_id,
        "downstream_key": video_segment["segment_id"],
        "section_title": section_title,
        "angle": angle,
        "key_points": key_points,
        "narration": video_segment["narration"],
        "references": refs,
        "video_segment": video_segment,
    }



def build_spoken_closing(events: list[dict[str, Any]]) -> str:
    if not events:
        return "后续如果出现新的高热度事件，我们再继续补这一版口播稿。"
    return f"这轮先讲到这里，共梳理了{len(events)}条重点事件。后面如果还有明显新进展，就直接接着补下一版。"



def build_written_closing(events: list[dict[str, Any]]) -> str:
    if not events:
        return "后续若出现新的高热度事件，再继续补这一版小红书草稿。"
    return f"这版先压到{len(events)}条。发小红书时可以继续顺着“标题—一句话结论—补细节—留关注点”的节奏扩写；后续若有明显新进展，再直接续到这版里。"



def build_source_note(events: list[dict[str, Any]], mode: str = DEFAULT_OUTPUT_MODE) -> str:
    unique_sources: list[str] = []
    seen = set()
    for event in events:
        for source in event.get("sources") or []:
            source = clean_source_label(source)
            if source and source not in seen:
                unique_sources.append(source)
                seen.add(source)
        card = event.get("event_card") or {}
        for source in card.get("primary_sources") or []:
            label = clean_source_label(source.get("source"))
            if label and label not in seen:
                unique_sources.append(label)
                seen.add(label)
    prefix = "口播来源说明：" if mode == "spoken" else "来源说明："
    if not unique_sources:
        return prefix + "当前内容基于 RSS 聚合事件卡片整理生成。"
    return prefix + "本轮内容参考了 " + "、".join(unique_sources[:8]) + " 等来源。"



def build_spoken_script_package(selected: list[dict[str, Any]], topics: tuple[str, ...]) -> dict[str, Any]:
    references: list[str] = []
    seen = set()
    main_sections = []
    total_sections = len(selected)
    for idx, event in enumerate(selected, start=1):
        section = build_section(event, idx, mode="spoken", total_sections=total_sections)
        main_sections.append(section)
        for ref in section["references"]:
            if ref not in seen:
                references.append(ref)
                seen.add(ref)

    script_title = build_spoken_title(selected, topics)
    hook = build_spoken_hook(selected)
    opening = build_spoken_opening(selected, topics)
    closing = build_spoken_closing(selected)
    source_note = build_source_note(selected, mode="spoken")
    video_script = build_video_script_outline(
        script_title,
        hook,
        opening,
        [section["video_segment"] for section in main_sections],
        closing,
        source_note,
        topics,
    )

    return {
        "mode": "spoken",
        "script_title": script_title,
        "hook": hook,
        "opening": opening,
        "main_sections": main_sections,
        "closing": closing,
        "source_note": source_note,
        "video_script": video_script,
        "references": references,
        "meta": {
            "generated_from": "event/event_card",
            "section_count": len(main_sections),
            "topics": list(topics),
            "language": "zh-CN",
            "mode": "spoken",
            "target_platforms": ["bilibili", "youtube"],
            "video_script_schema": VIDEO_SCRIPT_SCHEMA_VERSION,
            "downstream_handoff_schema": DOWNSTREAM_HANDOFF_SCHEMA_VERSION,
        },
    }



def build_written_script_package(selected: list[dict[str, Any]], topics: tuple[str, ...]) -> dict[str, Any]:
    references: list[str] = []
    seen = set()
    sections = []
    for idx, event in enumerate(selected, start=1):
        section = build_section(event, idx, mode="written")
        sections.append(section)
        for ref in section["references"]:
            if ref not in seen:
                references.append(ref)
                seen.add(ref)

    return {
        "mode": "written",
        "title": build_written_title(selected, topics),
        "title_options": build_written_title_options(selected, topics),
        "intro": build_written_intro(selected, topics),
        "opening_template": build_written_opening_template(selected, topics),
        "interaction_prompt": build_written_interaction_prompt(selected),
        "hashtags": build_written_hashtags(selected, topics),
        "body_sections": sections,
        "closing": build_written_closing(selected),
        "source_note": build_source_note(selected, mode="written"),
        "references": references,
        "meta": {
            "generated_from": "event/event_card",
            "section_count": len(sections),
            "topics": list(topics),
            "language": "zh-CN",
            "mode": "written",
            "target_platforms": ["xiaohongshu"],
            "written_draft_schema": WRITTEN_DRAFT_SCHEMA_VERSION,
            "downstream_handoff_schema": DOWNSTREAM_HANDOFF_SCHEMA_VERSION,
        },
    }



def build_written_handoff_package(script: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": WRITTEN_DRAFT_SCHEMA_VERSION,
        "title": script["title"],
        "title_options": script["title_options"],
        "intro": script["intro"],
        "opening_template": script["opening_template"],
        "interaction_prompt": script["interaction_prompt"],
        "hashtags": script["hashtags"],
        "body_sections": script["body_sections"],
        "closing": script["closing"],
        "source_note": script["source_note"],
        "references": script["references"],
        "meta": {
            "language": script["meta"]["language"],
            "topics": script["meta"]["topics"],
            "section_count": script["meta"]["section_count"],
            "target_platforms": script["meta"]["target_platforms"],
        },
    }



def build_downstream_event_bridge(
    selected: list[dict[str, Any]],
    spoken_script: dict[str, Any],
    written_script: dict[str, Any],
) -> list[dict[str, Any]]:
    main_sections = spoken_script.get("main_sections") or []
    body_sections = written_script.get("body_sections") or []
    story_segments = spoken_script.get("video_script", {}).get("story_segments") or []
    event_bridge: list[dict[str, Any]] = []

    for idx, event in enumerate(selected, start=1):
        event_id = build_script_event_id(event, idx)
        spoken_section = main_sections[idx - 1] if idx - 1 < len(main_sections) else {}
        written_section = body_sections[idx - 1] if idx - 1 < len(body_sections) else {}
        story_segment = story_segments[idx - 1] if idx - 1 < len(story_segments) else {}
        event_bridge.append({
            "event_id": event_id,
            "event_key": str(event.get("event_key") or event_id),
            "spoken_section": {
                "index": idx - 1,
                "event_id": spoken_section.get("event_id") or event_id,
                "downstream_key": spoken_section.get("downstream_key") or f"event-{idx}",
                "section_title": spoken_section.get("section_title", ""),
            },
            "written_section": {
                "index": idx - 1,
                "event_id": written_section.get("event_id") or event_id,
                "downstream_key": written_section.get("downstream_key") or f"event-{idx}",
                "section_title": written_section.get("section_title", ""),
            },
            "video_segment": {
                "index": idx - 1,
                "event_id": story_segment.get("event_id") or event_id,
                "segment_id": story_segment.get("segment_id") or f"event-{idx}",
                "headline": story_segment.get("headline", ""),
            },
        })
    return event_bridge



def build_downstream_handoff(
    selected: list[dict[str, Any]],
    topics: tuple[str, ...],
    *,
    primary_mode: str,
    spoken_script: dict[str, Any],
    written_script: dict[str, Any],
) -> dict[str, Any]:
    references: list[str] = []
    seen = set()
    for ref in [*(spoken_script.get("references") or []), *(written_script.get("references") or [])]:
        if ref and ref not in seen:
            references.append(ref)
            seen.add(ref)

    return {
        "schema_version": DOWNSTREAM_HANDOFF_SCHEMA_VERSION,
        "primary_mode": primary_mode,
        "branch_order": ["xiaohongshu_written_draft", "video_script"],
        "shared_context": {
            "language": "zh-CN",
            "topics": list(topics),
            "event_count": len(selected),
            "event_ids": [build_script_event_id(event, idx) for idx, event in enumerate(selected, start=1)],
            "references": references,
        },
        "branches": {
            "xiaohongshu_written_draft": {
                "mode": "written",
                "package_schema_version": WRITTEN_DRAFT_SCHEMA_VERSION,
                "target_platforms": written_script["meta"]["target_platforms"],
                "package": build_written_handoff_package(written_script),
            },
            "video_script": {
                "mode": "spoken",
                "package_schema_version": VIDEO_SCRIPT_SCHEMA_VERSION,
                "target_platforms": spoken_script["video_script"]["target_platforms"],
                "package": spoken_script["video_script"],
            },
        },
        "event_bridge": build_downstream_event_bridge(selected, spoken_script, written_script),
    }



def build_spoken_script(events: list[dict[str, Any]], topics: tuple[str, ...], script_limit: int = DEFAULT_SCRIPT_EVENT_LIMIT) -> dict[str, Any]:
    selected = pick_top_events(events, script_limit)
    spoken_script = build_spoken_script_package(selected, topics)
    written_script = build_written_script_package(selected, topics)
    spoken_script["downstream_handoff"] = build_downstream_handoff(
        selected,
        topics,
        primary_mode="spoken",
        spoken_script=spoken_script,
        written_script=written_script,
    )
    return spoken_script



def build_written_script(events: list[dict[str, Any]], topics: tuple[str, ...], script_limit: int = DEFAULT_SCRIPT_EVENT_LIMIT) -> dict[str, Any]:
    selected = pick_top_events(events, script_limit)
    spoken_script = build_spoken_script_package(selected, topics)
    written_script = build_written_script_package(selected, topics)
    written_script["downstream_handoff"] = build_downstream_handoff(
        selected,
        topics,
        primary_mode="written",
        spoken_script=spoken_script,
        written_script=written_script,
    )
    return written_script



def build_script(events: list[dict[str, Any]], topics: tuple[str, ...], script_limit: int = DEFAULT_SCRIPT_EVENT_LIMIT, mode: str = DEFAULT_OUTPUT_MODE) -> dict[str, Any]:
    if mode == "written":
        return build_written_script(events, topics, script_limit=script_limit)
    if mode == "spoken":
        return build_spoken_script(events, topics, script_limit=script_limit)
    raise ValueError(f"unsupported mode: {mode}")



def render_spoken_script_text(script: dict[str, Any]) -> str:
    lines = [
        f"口播标题：{script['script_title']}",
        f"开场钩子：{script['hook']}",
        f"开场导语：{script['opening']}",
        "主体段落：",
    ]
    for section in script["main_sections"]:
        lines.append(f"- {section['section_title']}")
        lines.append(f"  事件角度：{section['angle']}")
        lines.append(f"  口播稿：{section['narration']}")
        lines.append("  关键信息：")
        for point in section["key_points"]:
            lines.append(f"    - {point}")
        if section["references"]:
            lines.append("  参考链接：")
            for ref in section["references"]:
                lines.append(f"    - {ref}")
    lines.append(f"结尾：{script['closing']}")
    lines.append(f"来源备注：{script['source_note']}")
    if script.get("references"):
        lines.append("全局参考链接：")
        for ref in script["references"]:
            lines.append(f"- {ref}")
    return "\n".join(lines)



def render_written_script_text(script: dict[str, Any]) -> str:
    lines = [
        f"推荐标题：{script['title']}",
        "小红书标题候选：",
    ]
    for option in script.get("title_options") or []:
        lines.append(f"- {option}")
    lines.extend([
        f"草稿说明：{script['intro']}",
        f"开头模板：{script['opening_template']}",
        f"互动收口：{script['interaction_prompt']}",
        f"推荐话题：{' '.join(script.get('hashtags') or [])}",
        "正文草稿：",
    ])
    for section in script["body_sections"]:
        lines.append(f"- {section['section_title']}")
        lines.append(f"  起笔句：{section['hook']}")
        lines.append(f"  补充句：{section['angle_line']}")
        lines.append(f"  信息句：{section['support_line']}")
        lines.append(f"  收尾句：{section['follow_line']}")
        lines.append(f"  可直接扩写：{section['body']}")
        if section["references"]:
            lines.append("  参考链接：")
            for ref in section["references"]:
                lines.append(f"    - {ref}")
    lines.append(f"收束：{script['closing']}")
    lines.append(script["source_note"])
    if script.get("references"):
        lines.append("全局参考链接：")
        for ref in script["references"]:
            lines.append(f"- {ref}")
    return "\n".join(lines)



def render_script_text(script: dict[str, Any]) -> str:
    if script.get("mode") == "written":
        return render_written_script_text(script)
    return render_spoken_script_text(script)


ARTIFACT_BUNDLE_SCHEMA_VERSION = "news-script-artifacts/v1"


def _write_json_file(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content + ("" if content.endswith("\n") else "\n"), encoding="utf-8")


def write_script_artifacts(output_dir: str | Path, script: dict[str, Any], rendered_text: str) -> dict[str, Any]:
    output_root = Path(output_dir)
    handoff = script.get("downstream_handoff") or {}
    branches = handoff.get("branches") or {}
    event_bridge = handoff.get("event_bridge") or []

    files = {
        "payload_json": output_root / "payload.json",
        "payload_text": output_root / "payload.txt",
        "downstream_handoff_json": output_root / "downstream_handoff.json",
        "event_bridge_json": output_root / "event_bridge.json",
        "written_branch_json": output_root / "branches" / "xiaohongshu_written_draft.json",
        "video_branch_json": output_root / "branches" / "video_script.json",
        "manifest_json": output_root / "manifest.json",
    }

    _write_json_file(files["payload_json"], script)
    _write_text_file(files["payload_text"], rendered_text)
    _write_json_file(files["downstream_handoff_json"], handoff)
    _write_json_file(files["event_bridge_json"], event_bridge)
    _write_json_file(files["written_branch_json"], branches.get("xiaohongshu_written_draft", {}).get("package") or {})
    _write_json_file(files["video_branch_json"], branches.get("video_script", {}).get("package") or {})

    manifest = {
        "schema_version": ARTIFACT_BUNDLE_SCHEMA_VERSION,
        "primary_mode": script.get("mode"),
        "topics": list((script.get("meta") or {}).get("topics") or []),
        "section_count": (script.get("meta") or {}).get("section_count"),
        "downstream_handoff_schema": handoff.get("schema_version"),
        "branch_order": list(handoff.get("branch_order") or []),
        "files": {key: str(path.relative_to(output_root)) for key, path in files.items() if key != "manifest_json"},
    }
    _write_json_file(files["manifest_json"], manifest)
    manifest["files"]["manifest_json"] = str(files["manifest_json"].relative_to(output_root))
    return manifest



def main() -> int:
    parser = argparse.ArgumentParser(description="Build a minimal news script demo from event/event_card output.")
    parser.add_argument("--limit", type=int, default=10, help="How many events to collect upstream before script selection")
    parser.add_argument("--script-limit", type=int, default=DEFAULT_SCRIPT_EVENT_LIMIT, help="How many events to keep in the script structure")
    parser.add_argument("--mode", default=DEFAULT_OUTPUT_MODE, choices=list(OUTPUT_MODES), help="spoken for Bilibili/YouTube narration, written for Xiaohongshu/news copy")
    parser.add_argument("--json", action="store_true", help="Output script as JSON")
    parser.add_argument("--fetch-top-content", type=int, default=0)
    parser.add_argument("--min-rel", type=int, default=news_demo.DEFAULT_MIN_RELEVANCE_SCORE)
    parser.add_argument("--min-heat", type=int, default=news_demo.DEFAULT_MIN_HEAT_SCORE)
    parser.add_argument("--translation-mode", default=news_demo.DEFAULT_TRANSLATION_MODE, choices=["local", "remote", "hybrid"])
    parser.add_argument("--translation-remote-limit", type=int, default=news_demo.DEFAULT_TRANSLATION_REMOTE_LIMIT)
    parser.add_argument("--translation-budget-ms", type=int, default=news_demo.DEFAULT_TRANSLATION_BUDGET_MS)
    parser.add_argument("--translation-remote-timeout", type=float, default=news_demo.DEFAULT_TRANSLATION_REMOTE_TIMEOUT)
    parser.add_argument("--topics", default=",".join(news_demo.DEFAULT_TOPICS))
    parser.add_argument("--output-dir", help="Optional directory for writing payload, handoff, and branch artifacts")
    args = parser.parse_args()

    try:
        topics = news_demo.parse_topics_arg(args.topics)
        news_demo.configure_translation(
            mode=args.translation_mode,
            remote_timeout=args.translation_remote_timeout,
            remote_limit=args.translation_remote_limit,
            budget_ms=args.translation_budget_ms,
        )
    except ValueError as exc:
        parser.error(str(exc))

    selection_pool_limit = max(max(1, args.limit), args.script_limit * 8)
    events = news_demo.collect(
        fetch_top_content=args.fetch_top_content,
        min_relevance=args.min_rel,
        min_heat=args.min_heat,
        topics=topics,
    )[:selection_pool_limit]

    script = build_script(events, topics, script_limit=max(1, args.script_limit), mode=args.mode)
    rendered_text = render_script_text(script)

    if args.output_dir:
        write_script_artifacts(args.output_dir, script, rendered_text)

    if args.json:
        json.dump(script, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print(rendered_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
