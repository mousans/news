#!/usr/bin/env python3
"""Minimal demo: collect hot news focused on configurable topics.

Current scoring intentionally stays demo-level and explainable:
- stage 1: gate by relevance + baseline heat
- stage 2: rank only admitted candidates with a separate ranking score
- heat_score: recentness + repeated appearance + cross-source coverage
- relevance_score: keyword rules scoped to the active topics
- event-level dedup: cluster near-duplicate stories so top N are events, not raw news items
- add an event-card layer for downstream writing/video workflows
- only Python stdlib
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36 news-demo/0.5"
TIMEOUT = 15
MAX_BODY_CHARS = 1200
TRANSLATION_CACHE_PATH = Path(os.environ.get("NEWS_DEMO_TRANSLATION_CACHE", Path(__file__).with_name(".news_demo_translation_cache.json")))
DEFAULT_TRANSLATION_MODE = os.environ.get("NEWS_DEMO_TRANSLATION_MODE", "local").strip().lower() or "local"
DEFAULT_TRANSLATION_REMOTE_TIMEOUT = float(os.environ.get("NEWS_DEMO_TRANSLATION_REMOTE_TIMEOUT", "2.5"))
DEFAULT_TRANSLATION_REMOTE_LIMIT = int(os.environ.get("NEWS_DEMO_TRANSLATION_REMOTE_LIMIT", "0"))
DEFAULT_TRANSLATION_BUDGET_MS = int(os.environ.get("NEWS_DEMO_TRANSLATION_BUDGET_MS", "0"))
TRANSLATION_RULESET_VERSION = "v4-military-low-signal"
_TRANSLATION_SETTINGS: dict[str, Any] = {
    "mode": DEFAULT_TRANSLATION_MODE,
    "remote_timeout": DEFAULT_TRANSLATION_REMOTE_TIMEOUT,
    "remote_limit": DEFAULT_TRANSLATION_REMOTE_LIMIT,
    "budget_ms": DEFAULT_TRANSLATION_BUDGET_MS,
    "remote_calls": 0,
    "budget_started_at": None,
    "cache_path": TRANSLATION_CACHE_PATH,
}
_TRANSLATION_CACHE: dict[str, str] | None = None
_TRANSLATION_CACHE_DIR_READY = False

# Stage-1 admission gate: require clear topicality first, then basic heat.
DEFAULT_MIN_RELEVANCE_SCORE = 26
DEFAULT_MIN_HEAT_SCORE = 8

SUPPORTED_TOPICS = ("military", "geopolitics", "politics")
DEFAULT_TOPICS = ("military", "geopolitics")

FEEDS = {
    "military": [
        "https://news.google.com/rss/search?q=military+OR+defense+when:1d&hl=en-US&gl=US&ceid=US:en",
        "https://news.google.com/rss/search?q=missile+OR+navy+OR+air+force+when:1d&hl=en-US&gl=US&ceid=US:en",
    ],
    "politics": [
        "https://news.google.com/rss/search?q=politics+OR+government+when:1d&hl=en-US&gl=US&ceid=US:en",
        "https://news.google.com/rss/search?q=election+OR+parliament+OR+diplomacy+when:1d&hl=en-US&gl=US&ceid=US:en",
        "https://rss.nytimes.com/services/xml/rss/nyt/Politics.xml",
        "http://feeds.bbci.co.uk/news/politics/rss.xml",
    ],
    "geopolitics": [
        "https://news.google.com/rss/search?q=geopolitics+OR+sanctions+OR+summit+when:1d&hl=en-US&gl=US&ceid=US:en",
        "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
        "http://feeds.bbci.co.uk/news/world/rss.xml",
    ],
}

CATEGORY_KEYWORDS = {
    "military": {
        "military", "defense", "missile", "navy", "air force", "army", "drone",
        "strike", "troops", "warship", "submarine", "artillery", "exercise",
    },
    "politics": {
        "politics", "government", "election", "parliament", "congress", "senate",
        "minister", "president", "cabinet", "policy", "vote", "diplomacy",
    },
    "geopolitics": {
        "sanctions", "summit", "alliance", "border", "geopolitics", "ceasefire",
        "tensions", "treaty", "nato", "un", "taiwan", "ukraine", "china", "russia",
    },
}

EVENT_TERMS = {
    "strikes", "strike", "approves", "approved", "passes", "passed", "announces",
    "announced", "says", "said", "warns", "warned", "deploys", "deployed",
    "launches", "launched", "meets", "met", "agrees", "agreed", "imposes",
    "imposed", "holds", "held", "orders", "ordered", "wins", "won", "vetoes",
    "vetoed", "attacks", "attacked", "fires", "fired", "arrests", "arrested",
    "kills", "killed", "backs", "backed", "rejects", "rejected",
}

BAD_TITLE_PATTERNS = [
    r"\blive updates?\b",
    r"\blive results?\b",
    r"\belection results?\b",
    r"\bwhat we know\b",
    r"\bexplainer\b",
    r"\banalysis\b",
    r"\bopinion\b",
    r"\beditorial\b",
    r"\bletter\b",
    r"\bnewsletter\b",
    r"\bpodcast\b",
    r"\bphotos?\b",
    r"\bvideo\b",
    r"\bbriefing\b",
    r"\bhow to watch\b",
    r"\bminute by minute\b",
    r"\bcolumn:?\b",
    r"\blatest polls?\b",
]

LOW_SIGNAL_SOURCE_DOMAINS = {
    "facebook.com", "www.facebook.com", "x.com", "twitter.com", "www.youtube.com", "youtube.com",
}

LOW_SIGNAL_SOURCE_NAMES = {
    "facebook.com", "x.com", "twitter.com", "youtube.com", "instagram.com", "tiktok.com",
}

SECTION_URL_HINTS = [
    "/topic/", "/topics/", "/section/", "/sections/", "/category/", "/categories/",
    "/tag/", "/tags/", "/live/", "/opinion/", "/analysis/",
]

STOP_WORDS = {
    "the", "a", "an", "to", "of", "and", "in", "on", "for", "with", "from", "after",
    "before", "amid", "over", "into", "at", "by", "as", "is", "are", "was", "were",
    "be", "been", "being", "that", "this", "it", "its", "their", "his", "her", "our",
    "says", "said", "say", "latest", "new", "news", "update", "updates", "over", "under",
}

GENERIC_EVENT_WORDS = {
    "official", "officials", "report", "reports", "breaking", "live", "world", "politics",
    "military", "government", "minister", "president", "state", "states",
}

SIGNATURE_PRIORITY_TERMS = {
    "us", "uk", "china", "russia", "ukraine", "taiwan", "israel", "iran", "gaza", "nato",
    "un", "congress", "senate", "parliament", "election", "tariff", "sanctions", "summit",
    "missile", "drone", "navy", "air", "force", "army", "strike", "ceasefire", "border",
} | EVENT_TERMS

SOURCE_SUFFIX_RE = re.compile(r"\s*[-–—|]\s*(?:Reuters|AP(?: News)?|BBC(?: News)?|Yahoo(?: News)?|CNN|CNBC|Bloomberg|Fox News|The Guardian|New York Times|NYT|Google News)\s*$", re.I)
ASCII_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'’.-]*")
CN_SOURCE_NAMES = {
    "reuters": "路透社",
    "ap news": "美联社",
    "ap": "美联社",
    "bbc": "英国广播公司",
    "bbc news": "英国广播公司",
    "yahoo news": "雅虎新闻",
    "google news": "谷歌新闻",
    "cnn": "美国有线电视新闻网",
    "cnbc": "美国消费者新闻与商业频道",
    "bloomberg": "彭博社",
    "the guardian": "《卫报》",
    "new york times": "《纽约时报》",
    "nyt": "《纽约时报》",
}

CN_PHRASE_RULES: list[tuple[str, str]] = [
    (r"\bDonald Trump\b", "特朗普"),
    (r"\bTrump\b", "特朗普"),
    (r"\bXi Jinping\b", "习近平"),
    (r"\bTrump-Xi summit\b", "特朗普-习近平峰会"),
    (r"\bUS-China summit\b", "美中峰会"),
    (r"\bUS-China trade talks\b", "美中贸易谈判"),
    (r"\btrade talks\b", "贸易谈判"),
    (r"\bmilitary drills around Taiwan\b", "台海周边军事演习"),
    (r"\bmilitary drills near Taiwan\b", "对台军事演习"),
    (r"\bmilitary exercises around Taiwan\b", "台海周边军事演习"),
    (r"\bmilitary exercises near Taiwan\b", "对台军事演习"),
    (r"\bdrills around Taiwan\b", "台海周边军演"),
    (r"\bdrills near Taiwan\b", "对台军演"),
    (r"\bexercises around Taiwan\b", "台海周边军事演习"),
    (r"\bexercises near Taiwan\b", "对台军事演习"),
    (r"\bmilitary flights around Taiwan\b", "对台军事飞行"),
    (r"\bmilitary flights near Taiwan\b", "对台军事飞行"),
    (r"\bmilitary flights\b", "军事飞行"),
    (r"\bTaiwan Strait\b", "台海"),
    (r"\bmilitary aircraft\b", "军机"),
    (r"\bwarplanes?\b", "战机"),
    (r"\bfighter jets?\b", "战机"),
    (r"\baerial standoff\b", "空中对峙"),
    (r"\bStrait of Hormuz\b", "霍尔木兹海峡"),
    (r"\bHormuz\b", "霍尔木兹海峡"),
    (r"\bnaval standoff\b", "海上对峙"),
    (r"\bstandoff\b", "对峙"),
    (r"\bwarships?\b", "军舰"),
    (r"\bdestroyers?\b", "驱逐舰"),
    (r"\btracks?\b", "追踪"),
    (r"\broute\b", "航线"),
    (r"\bwarns?\b", "警告"),
    (r"\bnear\b", "靠近"),
    (r"\bdeepens?\b", "升级"),
    (r"\bescalat(?:e|es|ed|ing)\b", "升级"),
    (r"\bnew wave of strikes\b", "新一轮打击"),
    (r"\bnew wave of attacks\b", "新一轮打击"),
    (r"\blaunch(?:ing|es|ed)?\b", "发动"),
    (r"\bstrikes\b", "打击"),
    (r"\bstrike\b", "打击"),
    (r"\battacks\b", "打击"),
    (r"\battack\b", "打击"),
    (r"\bcontin(?:ue|ues|ued|uing)\b", "持续"),
    (r"\bacross Iran\b", "对伊朗"),
    (r"\bagainst Iran\b", "对伊朗"),
    (r"\baround Taiwan\b", "台海周边"),
    (r"\bcross(?:es|ed|ing)? the median line\b", "穿越中线"),
    (r"\bcross(?:es|ed|ing)? median line\b", "穿越中线"),
    (r"\bmedian line\b", "中线"),
    (r"\bsanctions against Russia\b", "对俄制裁"),
    (r"\bagainst Russia\b", "对俄"),
    (r"\bHungarian election\b", "匈牙利选举"),
    (r"\bpaving the way for\b", "为……铺路"),
    (r"\bat risk\b", "面临风险"),
    (r"\bcould delay\b", "可能推迟"),
    (r"\bdelayed?\b", "推迟"),
    (r"\bresumes?\b", "恢复"),
    (r"\brestarts?\b", "恢复"),
    (r"\bopens?\b", "开启"),
    (r"\bUS\b", "美国"),
    (r"\bU\.S\.\b", "美国"),
    (r"\bUK\b", "英国"),
    (r"\bEU\b", "欧盟"),
    (r"\bChina\b", "中国"),
    (r"\bTaiwan\b", "台湾"),
    (r"\bIsrael\b", "以色列"),
    (r"\bRussia\b", "俄罗斯"),
    (r"\bUkraine\b", "乌克兰"),
    (r"\bNATO\b", "北约"),
    (r"\bUN\b", "联合国"),
    (r"\bParis\b", "巴黎"),
    (r"\bReuters\b", "路透社"),
    (r"\bAP News\b", "美联社"),
    (r"\bAP\b", "美联社"),
    (r"\bBBC\b", "英国广播公司"),
    (r"\bYahoo News\b", "雅虎新闻"),
    (r"\bmissile package\b", "导弹方案"),
    (r"\bmissile\b", "导弹"),
    (r"\bpackage approval\b", "批准方案"),
    (r"\bapproves?\b", "批准"),
    (r"\bapproved\b", "已批准"),
    (r"\bwins?\b", "获得"),
    (r"\bsecures?\b", "获得"),
    (r"\blaunches?\b", "发动"),
    (r"\bstrike\b", "打击"),
    (r"\bafter\b", "在……之后"),
    (r"\bamid\b", "在……背景下"),
    (r"\bpressure\b", "压力"),
    (r"\bsummit\b", "峰会"),
    (r"\bborder\b", "边境"),
    (r"\bwarning\b", "警告"),
    (r"\bofficials said\b", "官员表示"),
    (r"\bParliament\b", "议会"),
    (r"\belection\b", "选举"),
    (r"\bvote\b", "投票"),
    (r"\bcabinet\b", "内阁"),
    (r"\bgovernment\b", "政府"),
    (r"\bdispute\b", "分歧"),
    (r"\bwidens?\b", "扩大"),
    (r"\bsplit\b", "分裂"),
    (r"\bnew\b", "新一轮"),
]

TITLE_SEGMENT_SPLIT_RE = re.compile(r"\s+(?:[-–—])\s+|\s*(?:\|\||[|｜])\s*")
TITLE_DATE_RE = re.compile(r"(?:^|\b)(?:20\d{2}[-/.年]\d{1,2}(?:[-/.月]\d{1,2}日?)?|\d{1,2}[-/.]\d{1,2}(?:[-/.]\d{2,4})?|\d{1,2}:\d{2}(?:\s*[ap]m)?)(?:$|\b)", re.I)
TITLE_AMOUNT_FRAGMENT_RE = re.compile(r"^(?:about|around|nearly|almost|more than|over|under|up to)?\s*(?:us\$|[$€£¥])?\s*\d[\d,]*(?:\.\d+)?\s*(?:%|percent|pct|billion|million|trillion|bn|mn|m|k|thousand|people|dead|killed|injured|votes?|seats?|troops?|miles?|km)?$", re.I)
TITLE_SOURCE_LEFTOVER_RE = re.compile(r"^(?:by|from)?\s*(?:[a-z0-9-]+\.)+[a-z]{2,}(?:\/[a-z0-9._/-]+)?$", re.I)
KNOWN_TITLE_NOISE_SEGMENTS = {
    "reuters", "ap", "ap news", "bbc", "bbc news", "google news", "yahoo news", "cnn", "cnbc", "bloomberg",
    "fox news", "the guardian", "new york times", "nyt", "live", "live updates", "analysis", "opinion", "newsletter",
}
GENERIC_EVENT_TITLE_FALLBACKS = {
    "related event new development",
    "world news",
    "world update",
    "world briefing",
    "global news",
    "global update",
    "international news",
    "international update",
    "politics update",
    "politics briefing",
    "geopolitics update",
    "geopolitics briefing",
    "military update",
    "military briefing",
    "defense update",
    "defense briefing",
    "breaking news",
    "latest developments",
}
GENERIC_EVENT_TITLE_PATTERNS = (
    re.compile(r"^(?:world|global|international) (?:news|update|updates|roundup|overview|briefing|brief|developments?)$", re.I),
    re.compile(r"^(?:politics|geopolitics|military|defense) (?:news|update|updates|roundup|overview|briefing|brief|developments?|situation)$", re.I),
    re.compile(r"^(?:related|latest) (?:event|news|story) (?:update|updates|developments?)$", re.I),
)
SUMMARY_TITLE_SPLIT_RE = re.compile(r"[.;!?]+|,\s+(?=(?:after|amid|as|while|following|with|before|over|despite)\b)", re.I)
SUMMARY_LEADING_NOISE_RE = re.compile(r"^(?:officials?|analysts?|reporters?)\s+(?:say|said|warn|warned|report|reported)\s+", re.I)
CN_TITLE_ACTION_TERMS = {
    "制裁", "选举", "投票", "峰会", "谈判", "会谈", "磋商", "协议", "冲突", "停火", "打击", "批准", "施压", "争议",
    "风险", "铺路", "开启", "开始", "重启", "恢复", "推迟", "警告", "部署", "援助", "交锋", "进展", "局势", "前景",
    "演习", "军演",
}
CN_TITLE_GENERIC_PREFIXES = {"美国", "中国", "俄罗斯", "乌克兰", "欧盟", "英国", "法国", "德国", "日本", "韩国"}
CN_TITLE_LOCATION_TERMS = {"巴黎", "北京", "伦敦", "布鲁塞尔", "日内瓦", "华盛顿", "莫斯科", "东京", "首尔"}
CN_TITLE_EVENT_NOUNS = (
    "贸易谈判", "贸易会谈", "会谈", "谈判", "磋商", "峰会", "选举", "投票", "制裁", "冲突", "局势", "打击", "部署", "援助", "飞行",
    "军事演习", "军演", "演习",
)
CN_TITLE_ENTITY_TERMS = (
    "特朗普", "习近平", "拜登", "普京", "北约", "美中", "中美", "美国", "中国", "欧盟", "俄罗斯", "乌克兰", "以色列", "伊朗", "台湾",
    "巴黎", "北京", "伦敦", "布鲁塞尔", "日内瓦", "华盛顿", "莫斯科", "东京", "首尔",
)
CN_TITLE_STACKED_GUARD_TERMS = {"聚焦", "铺路", "面临", "争议", "前景", "风险", "开启", "开始", "重启", "恢复", "推进", "相关", "议题", "进展"}
CN_TITLE_TOPIC_REWRITE_RULES: tuple[tuple[tuple[tuple[str, ...], ...], str], ...] = (
    ((("美中",), ("中美",), ("美国", "中国")), "美中议题"),
    ((("俄罗斯", "乌克兰"),), "俄乌议题"),
    ((("以色列", "伊朗"),), "以伊议题"),
    ((("中国", "台湾"),), "台海议题"),
)
CN_TITLE_SPLIT_RE = re.compile(r"[，、/｜|]+")
CN_TITLE_PUNCT_STRIP = " ，。；;:：'‘’“”()（）[]【】-"
CN_TITLE_TRADE_EVENT_RE = re.compile(r"(?P<prefix>[\u4e00-\u9fff]{0,8}?)(?P<topic>贸易谈判|贸易会谈|会谈|谈判|磋商)(?P<verb>开启|开始|重启|恢复)(?P<location>巴黎|北京|伦敦|布鲁塞尔|日内瓦|华盛顿|莫斯科|东京|首尔)")
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
CN_GENERIC_EVENT_TITLE_FALLBACKS = {
    "相关事件出现新进展", "热点更新", "今日热点更新", "国际新闻", "国际热点", "世界新闻", "世界热点", "新闻更新",
    "军事事件跟进", "地缘政治事件跟进", "政治事件跟进", "军事更新", "地缘政治更新", "政治更新",
}
CN_GENERIC_SEMANTIC_TERMS = {
    "更多", "快讯", "直播", "新闻", "报道", "最新", "热点", "更新", "简报", "焦点", "事件", "进展", "国际新闻", "世界新闻",
} | CN_GENERIC_EVENT_TITLE_FALLBACKS
CN_SEMANTIC_PRIORITY_TERMS = set(CN_TITLE_ACTION_TERMS) | set(CN_TITLE_EVENT_NOUNS) | set(CN_TITLE_ENTITY_TERMS) | {
    "台海", "台海周边", "军事飞行", "对台军事飞行", "导弹方案", "霍尔木兹海峡", "对俄制裁", "习特会", "经贸会谈",
}
SEMANTIC_PRIORITY_TERMS = SIGNATURE_PRIORITY_TERMS | CN_SEMANTIC_PRIORITY_TERMS
MILITARY_CN_ACTION_TERMS = (
    "打击", "袭击", "空袭", "攻击", "反击", "行动", "军事飞行", "导弹", "无人机", "部署", "交火",
)
MILITARY_CN_QUALIFIER_TERMS = ("新一轮", "持续", "继续", "再度", "再次", "升级")
MILITARY_CN_ENTITY_TERMS = CN_TITLE_ENTITY_TERMS + (
    "伊朗", "黎巴嫩", "叙利亚", "伊拉克", "霍尔木兹海峡", "海峡", "台海", "台海周边",
)
MILITARY_CN_LOCATION_TERMS = ("霍尔木兹海峡", "海峡", "台海周边", "台海")
MILITARY_PERSON_TERMS = {"特朗普", "习近平", "普京", "拜登"}
MILITARY_ATTACK_ACTION_TERMS = {"打击", "袭击", "空袭", "攻击", "反击", "行动"}
MILITARY_CN_LOW_SIGNAL_TERMS = (
    "海上对峙", "空中对峙", "对峙", "军舰", "驱逐舰", "舰艇", "军机", "战机", "追踪", "靠近", "逼近", "穿越中线",
    "军事演习", "军演", "演习",
)
MILITARY_CN_LOW_SIGNAL_PREFER_TERMS = ("海上对峙", "空中对峙", "军舰", "驱逐舰", "军机", "战机", "军事演习", "军演")
MILITARY_CN_AIR_LOW_SIGNAL_TERMS = ("军机", "战机")
MILITARY_CN_AIR_ACTIVITY_TERMS = ("追踪", "靠近", "逼近", "穿越中线", "空中对峙", "对峙")
MILITARY_CN_AIR_LOCATION_TERMS = ("台海周边", "台海", "台湾", "中线", "对台")
MILITARY_CN_EXERCISE_LOW_SIGNAL_TERMS = ("军事演习", "军演", "演习")
MILITARY_EN_ROLE_PATTERNS = (
    (re.compile(r"\bisraeli\b|\bisrael\b", re.I), "以色列"),
    (re.compile(r"\biranian\b|\biran\b", re.I), "伊朗"),
    (re.compile(r"(?<![A-Za-z])(?:U\.?S\.?A?|American)(?![A-Za-z])|(?<![A-Za-z])u\.s\.(?![A-Za-z])"), "美国"),
    (re.compile(r"\bchina\b|\bchinese\b", re.I), "中国"),
    (re.compile(r"\btaiwan\b", re.I), "台湾"),
)
MILITARY_EN_TARGETED_PREP_RE = re.compile(r"\b(?:across|against|over|on|at|into)\s+(iran|israel|taiwan)\b", re.I)
MILITARY_EN_ACTION_HINT_RE = re.compile(r"\b(?:strike|attack|missile|drone|launch|fire|retaliat)\w*\b", re.I)
MILITARY_EN_CONTINUE_HINT_RE = re.compile(r"\b(?:continue|continues|continued|continuing|resume|resumes|resumed|resuming|over the weekend|for (?:a )?(?:second|third|fourth) day|again)\b", re.I)
MILITARY_EN_NEW_WAVE_HINT_RE = re.compile(r"\bnew wave of\b", re.I)
MILITARY_EN_LAUNCH_HINT_RE = re.compile(r"\b(?:launch|launches|launched|launching|fire|fires|fired|retaliate|retaliates|retaliated|retaliating)\b", re.I)
MILITARY_AXIS_ACTION_TERMS_EN = (
    "strike", "strikes", "attack", "attacks", "airstrike", "airstrikes", "missile", "missiles",
    "drone", "drones", "troops", "warship", "destroyer", "submarine", "artillery", "military flight",
    "military flights", "drill", "drills", "exercise", "exercises", "sortie", "sorties", "deploy",
    "deployed", "deployment", "launch", "launches", "launched", "launching", "fire", "fires", "fired",
    "intercept", "intercepts", "intercepted", "raid", "raids", "shelling", "barrage",
)
MILITARY_AXIS_FORCE_TERMS_EN = (
    "military", "army", "navy", "air force", "air forces", "defense", "defence", "troops", "force", "forces",
    "fighter jet", "fighter jets", "warplane", "warplanes",
)
MILITARY_AXIS_HARDWARE_TERMS_EN = (
    "missile", "missiles", "drone", "drones", "warship", "destroyer", "submarine", "artillery", "troops",
    "fighter", "fighter jet", "fighter jets", "warplane", "warplanes",
)
MILITARY_AXIS_POLICY_TERMS_EN = (
    "approve", "approves", "approved", "approval", "package", "sale", "sales", "aid", "deploy", "deployment",
)
MILITARY_AXIS_ACTION_TERMS_CN = tuple(dict.fromkeys(MILITARY_CN_ACTION_TERMS + ("军演", "演习", "军机", "战机", "导弹方案")))
MILITARY_AXIS_FORCE_TERMS_CN = (
    "军方", "军队", "海军", "空军", "陆军", "防务部门", "导弹方案", "军事飞行", "军演", "演习",
)
MILITARY_MIXED_AXIS_PAIR_LABELS = {
    tuple(sorted(("俄罗斯", "乌克兰"))): "俄乌",
    tuple(sorted(("以色列", "伊朗"))): "以伊",
    tuple(sorted(("中国", "台湾"))): "台海",
    tuple(sorted(("美国", "伊朗"))): "美伊",
    tuple(sorted(("美国", "中国"))): "美中",
}
MILITARY_MIXED_AXIS_SUFFIX_UPGRADE = "军事局势升级"
MILITARY_MIXED_AXIS_SUFFIX_STABLE = "军事局势持续紧张"
MILITARY_AXIS_TARGETED_RE = re.compile(
    r"\b(?:launch(?:es|ed|ing)?|fire(?:s|d)?|strike(?:s|d)?|attack(?:s|ed)?|deploy(?:s|ed|ment)?|conduct(?:s|ed)?|continue(?:s|d)?|resume(?:s|d)?)\b.{0,48}\b(?:against|across|over|near|around|into|at|on|toward|towards|along)\b",
    re.I,
)
MILITARY_AXIS_HARDWARE_POLICY_RE = re.compile(
    r"(?:\b(?:missile|drone|warship|destroyer|submarine|artillery|troops?|fighter(?: jet)?s?|warplanes?)\b.{0,40}\b(?:approve(?:s|d)?|approval|package|sale|sales|aid|deploy(?:s|ed|ment)?)\b|\b(?:approve(?:s|d)?|approval|package|sale|sales|aid|deploy(?:s|ed|ment)?)\b.{0,40}\b(?:missile|drone|warship|destroyer|submarine|artillery|troops?|fighter(?: jet)?s?|warplanes?)\b)",
    re.I,
)
GEOPOLITICS_DIPLOMACY_TERMS = (
    "sanctions", "sanction", "summit", "alliance", "ceasefire", "treaty", "diplomacy", "diplomatic",
    "talk", "talks", "negotiation", "negotiations", "trade", "tariff", "tariffs",
)


def _normalized_ascii_token(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _is_allowed_surface_char(ch: str) -> bool:
    if not ch:
        return False
    if ch.isascii() or ch.isspace():
        return True
    if CJK_CHAR_RE.search(ch):
        return True
    cat = unicodedata.category(ch)
    return cat.startswith(("P", "N"))


def contains_foreign_surface_noise(text: str | None) -> bool:
    for ch in text or "":
        if _is_allowed_surface_char(ch):
            continue
        cat = unicodedata.category(ch)
        if cat.startswith(("L", "M", "S")):
            return True
    return False


def strip_foreign_surface_noise(text: str | None) -> str:
    if not text:
        return ""
    kept: list[str] = []
    for ch in text:
        if _is_allowed_surface_char(ch):
            kept.append(ch)
            continue
        if unicodedata.category(ch).startswith("Z"):
            kept.append(" ")
    out = "".join(kept)
    out = re.sub(r"[•▪◆◇★☆◎●◉■□]+", " ", out)
    out = re.sub(r"\s+", " ", out)
    return out.strip()


def source_match_tokens(source: str | None) -> set[str]:
    raw = html.unescape(source or "").strip()
    if not raw:
        return set()
    variants = {raw.lower(), raw.lower().replace("www.", "")}
    host = variants.copy()
    for value in host:
        if "." in value:
            variants.add(value.split(".")[0])
    return {_normalized_ascii_token(value) for value in variants if _normalized_ascii_token(value)}


def looks_like_title_noise_segment(segment: str, source: str | None = None) -> bool:
    stripped = strip_foreign_surface_noise(segment).strip(" -–—|｜:：,，/[]()")
    if not stripped:
        return True
    normalized = _normalized_ascii_token(stripped)
    low = stripped.lower()
    if TITLE_DATE_RE.fullmatch(stripped) or re.fullmatch(r"[\d\s:./年月日-]+", stripped):
        return True
    if TITLE_AMOUNT_FRAGMENT_RE.fullmatch(low):
        return True
    if TITLE_SOURCE_LEFTOVER_RE.fullmatch(low):
        return True
    if normalized and normalized in KNOWN_TITLE_NOISE_SEGMENTS:
        return True
    if normalized and source and normalized in source_match_tokens(source):
        return True
    if "." in stripped and len(normalized.split()) <= 4 and len(stripped) <= 32:
        return True
    return False


def clean_title_candidate(text: str | None, source: str | None = None) -> str:
    out = strip_foreign_surface_noise(html.unescape(text or "").strip())
    if not out:
        return ""
    out = SOURCE_SUFFIX_RE.sub("", out).strip()
    parts = [strip_foreign_surface_noise(part.strip(" -–—|｜:：,，/[]()\"'“”‘’")) for part in TITLE_SEGMENT_SPLIT_RE.split(out)]
    kept = [part for part in parts if part and not looks_like_title_noise_segment(part, source=source)]
    if kept:
        out = " - ".join(kept[:3])
    out = TITLE_DATE_RE.sub(" ", out)
    out = re.sub(r"[\"'“”‘’]+", "", out)
    out = strip_foreign_surface_noise(out)
    out = re.sub(r"\s+", " ", out)
    out = re.sub(r"(?:\s*[-–—|｜:：]\s*){2,}", " - ", out)
    out = out.strip(" -–—|｜:：,，/[]()")
    return out


def looks_like_low_quality_title_candidate(text: str | None, source: str | None = None, summary: str = "") -> bool:
    raw_text = text or ""
    clean = clean_title_candidate(raw_text, source=source)
    if not clean:
        return True
    low = clean.lower()
    tokens = tokenize_title(clean)
    semantic_units = semantic_units_for_text(clean, source=source)
    priority_hits = [token for token in semantic_units if token in SEMANTIC_PRIORITY_TERMS]
    has_event_term = candidate_has_event_signal(clean)
    if TITLE_AMOUNT_FRAGMENT_RE.fullmatch(low):
        return True
    if TITLE_SOURCE_LEFTOVER_RE.fullmatch(low):
        return True
    if low in KNOWN_TITLE_NOISE_SEGMENTS:
        return True
    if looks_like_bad_title(clean):
        return True
    if source and _normalized_ascii_token(clean) in source_match_tokens(source):
        return True
    if contains_foreign_surface_noise(raw_text) and not contains_cjk(clean):
        return True
    if contains_cjk(clean):
        if clean in CN_GENERIC_SEMANTIC_TERMS:
            return True
        if len(clean) <= 3 and not has_event_term:
            return True
        if len(clean) <= 5 and len(priority_hits) <= 1 and not has_event_term:
            return True
        if len(semantic_units) <= 1 and len(clean) <= 10 and not has_event_term:
            return True
        return False
    if len(tokens) <= 2 and not has_event_term and len(priority_hits) <= 1:
        return True
    if len(tokens) <= 3 and not has_event_term and not priority_hits:
        return True
    return False


def raw_title_quality_score(title: str | None, summary: str = "", source: str | None = None) -> int:
    raw_title = title or ""
    clean = clean_title_candidate(raw_title, source=source)
    if not clean:
        return -1000
    low = clean.lower()
    tokens = tokenize_title(clean)
    semantic_units = semantic_units_for_text(clean, source=source)
    priority_tokens = [token for token in semantic_units if token in SEMANTIC_PRIORITY_TERMS]
    has_event_term = candidate_has_event_signal(clean)
    contains_cn = contains_cjk(clean)

    base_len = len(clean) * 2 if contains_cn else len(clean)
    token_weight = 5 if contains_cn else 4
    score = min(42, base_len) + min(24, max(len(tokens), len(semantic_units)) * token_weight)
    score += min(20, len(priority_tokens) * 5)
    if has_event_term:
        score += 16
    if re.search(r"\b(trump|xi|china|us|eu|russia|ukraine|taiwan|israel|iran|nato|election|sanctions?|summit|talks?|trade|missile|military|flight|strike)\b", low):
        score += 10
    if contains_cn and any(term in clean for term in CN_TITLE_ENTITY_TERMS):
        score += 10
    if looks_like_bad_title(clean):
        score -= 26
    if contains_foreign_surface_noise(raw_title):
        score -= 22
    if TITLE_DATE_RE.search(raw_title):
        score -= 16
    if contains_cn:
        if len(clean) <= 5:
            score -= 18
        elif len(clean) <= 8 and len(priority_tokens) <= 1 and not has_event_term:
            score -= 10
    else:
        if len(tokens) <= 2:
            score -= 18
        if len(clean) <= 8:
            score -= 18
    if looks_like_low_quality_title_candidate(clean, source=source, summary=summary):
        score -= 54
    if low in GENERIC_EVENT_TITLE_FALLBACKS or clean in CN_GENERIC_EVENT_TITLE_FALLBACKS or clean in CN_GENERIC_SEMANTIC_TERMS:
        score -= 58
    return score


def is_generic_event_title_candidate(text: str | None, source: str | None = None) -> bool:
    clean = clean_title_candidate(text, source=source)
    if not clean:
        return True
    low = clean.lower()
    if low in GENERIC_EVENT_TITLE_FALLBACKS or clean in CN_GENERIC_EVENT_TITLE_FALLBACKS or clean in CN_GENERIC_SEMANTIC_TERMS:
        return True
    if any(pattern.fullmatch(low) for pattern in GENERIC_EVENT_TITLE_PATTERNS):
        return True
    if looks_like_bad_title(clean):
        return True
    tokens = tokenize_title(clean)
    semantic_units = semantic_units_for_text(clean, source=source)
    priority_hits = [token for token in semantic_units if token in SEMANTIC_PRIORITY_TERMS]
    has_event_term = candidate_has_event_signal(clean)
    if contains_cjk(clean):
        if len(clean) <= 4 and not priority_hits and not has_event_term:
            return True
        if len(semantic_units) <= 1 and raw_title_quality_score(clean, clean, source) < 28 and not priority_hits:
            return True
        return False
    if len(tokens) <= 2 and not priority_hits and not has_event_term:
        return True
    if len(tokens) <= 3 and raw_title_quality_score(clean, clean, source) < 26 and not priority_hits:
        return True
    return False


def trim_title_words(text: str, max_words: int = 14) -> str:
    words = text.split()
    if len(words) <= max_words:
        return " ".join(words).strip()
    return " ".join(words[:max_words]).rstrip(" ,;:.-")


def _strip_summary_candidate_noise_edges(text: str, source: str | None = None) -> str:
    clauses = [clause.strip(" -–—|,.:;") for clause in re.split(r"[.;!?]+", text or "") if clause.strip(" -–—|,.:;")]
    while len(clauses) > 1 and looks_like_low_quality_title_candidate(clauses[0], source=source):
        clauses.pop(0)
    while len(clauses) > 1 and looks_like_low_quality_title_candidate(clauses[-1], source=source):
        clauses.pop()
    return ". ".join(clauses).strip(" -–—|,.:;")


def extract_summary_title_candidates(summary: str | None, source: str | None = None) -> list[str]:
    clean_summary = clean_html(summary or "")
    if not clean_summary:
        return []

    raw_candidates = [clean_summary[:220]]
    raw_candidates.extend(fragment.strip() for fragment in SUMMARY_TITLE_SPLIT_RE.split(clean_summary[:260]) if fragment.strip())

    out: list[str] = []
    seen: set[str] = set()
    for raw_candidate in raw_candidates:
        fragment = SUMMARY_LEADING_NOISE_RE.sub("", raw_candidate).strip(" -–—|,.:;")
        fragment = _strip_summary_candidate_noise_edges(fragment, source=source)
        candidate = clean_title_candidate(trim_title_words(fragment, max_words=14), source=source)
        if not candidate or looks_like_low_quality_title_candidate(candidate, source=source, summary=clean_summary):
            continue
        normalized = candidate.lower()
        if normalized in seen:
            continue
        seen.add(normalized)

        words = candidate.split()
        signature_tokens = semantic_units_for_text(candidate, source=source)
        has_event_term = candidate_has_event_signal(candidate)
        priority_hits = [token for token in signature_tokens if token in SEMANTIC_PRIORITY_TERMS]
        if contains_cjk(candidate):
            if len(candidate) <= 4 and not has_event_term and not priority_hits:
                continue
            if len(signature_tokens) <= 1 and not (has_event_term or len(priority_hits) >= 2):
                continue
        else:
            if len(words) < 4 and not has_event_term and not priority_hits:
                continue
            if len(words) < 6 and not (has_event_term or len(priority_hits) >= 2):
                continue
        out.append(candidate)
    return out


def cluster_semantic_consensus_counts(cluster_items: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in cluster_items:
        for unit in dict.fromkeys(item_semantic_units(item)):
            counts[unit] = counts.get(unit, 0) + 1
    return counts


def candidate_item_coherence_score(candidate: str, item: dict[str, Any], candidate_kind: str = "title") -> int:
    source = item.get("source") or item.get("source_domain")
    candidate_units = semantic_units_for_text(candidate, source=source)
    if not candidate_units:
        return -12

    title_units = semantic_units_for_text(item.get("title"), source=source)
    summary_units = summary_semantic_units(item.get("summary") or "", source=source)
    score = 0
    title_overlap = semantic_overlap(candidate_units, title_units)
    summary_overlap = semantic_overlap(candidate_units, summary_units)
    score += int(round(title_overlap * 18))
    score += int(round(summary_overlap * 20))

    if candidate_kind == "title":
        if summary_units and summary_overlap >= 0.32:
            score += 4
    else:
        score += 2 if summary_overlap >= 0.30 else -4
        if title_units and title_overlap >= 0.25:
            score += 3
        elif title_units and not looks_like_low_quality_title_candidate(item.get("title"), source=source, summary=item.get("summary") or "") and title_overlap < 0.15:
            score -= 6

    if contains_cjk(candidate) and (contains_cjk(item.get("title")) or contains_cjk(item.get("summary"))):
        score += 2
    if candidate_has_event_signal(candidate):
        score += 4
    return max(-12, min(18, score))


def candidate_cluster_support_score(candidate: str, cluster_items: list[dict[str, Any]], source: str | None = None) -> int:
    candidate_units = semantic_units_for_text(candidate, source=source)
    if not candidate_units:
        return 0

    consensus = cluster_semantic_consensus_counts(cluster_items)
    support_hits = 0
    priority_hits = 0
    candidate_set = set(candidate_units)
    for item in cluster_items:
        item_units = item_semantic_units(item)
        shared = candidate_set & set(item_units)
        priority_hits += len(shared & SEMANTIC_PRIORITY_TERMS)
        if semantic_overlap(candidate_units, item_units) >= 0.34 or (len(shared & SEMANTIC_PRIORITY_TERMS) >= 1 and len(shared) >= 2):
            support_hits += 1

    consensus_score = 0
    for unit in candidate_units:
        repeats = max(0, consensus.get(unit, 0) - 1)
        if repeats <= 0:
            continue
        consensus_score += repeats * (3 if unit in SEMANTIC_PRIORITY_TERMS else 2)

    score = max(0, support_hits - 1) * 4
    score += min(8, consensus_score)
    score += min(6, priority_hits)
    return min(24, score)


def choose_representative_item(members: list[dict[str, Any]]) -> dict[str, Any]:
    best_item = members[0]
    best_score = -10**9
    for idx, item in enumerate(members):
        source = item.get("source") or item.get("source_domain")
        summary = item.get("summary") or ""
        title_clean = clean_title_candidate(item.get("title"), source=source)
        title_is_low_quality = looks_like_low_quality_title_candidate(item.get("title"), source=source, summary=summary)
        title_support = candidate_cluster_support_score(title_clean, members, source=source) if title_clean else 0
        score = item.get("rank_score", 0) + raw_title_quality_score(item.get("title"), summary, source)
        score += min(12, item.get("event_signal", 0) * 3)
        if title_clean and not title_is_low_quality:
            score += min(12, title_support)
            score += candidate_item_coherence_score(title_clean, item, "title")
            if len(members) >= 3 and title_support < 3:
                score -= 8
        if title_is_low_quality:
            score -= 34

        summary_candidates = extract_summary_title_candidates(summary, source=source)
        if is_generic_event_title_candidate(item.get("title"), source=source) or title_is_low_quality:
            score -= 20
            if summary_candidates:
                best_summary = max(
                    raw_title_quality_score(candidate, summary, source)
                    + candidate_cluster_support_score(candidate, members, source=source)
                    + candidate_item_coherence_score(candidate, item, "summary")
                    for candidate in summary_candidates
                )
                score += min(18, best_summary // 5)
        elif summary_candidates:
            best_summary = max(
                raw_title_quality_score(candidate, summary, source)
                + candidate_cluster_support_score(candidate, members, source=source)
                + candidate_item_coherence_score(candidate, item, "summary")
                for candidate in summary_candidates
            )
            score += min(8, best_summary // 12)

        score -= idx
        if item.get("admitted"):
            score += 8
        if score > best_score:
            best_item = item
            best_score = score
    return best_item


def _normalize_translation_mode(mode: str | None) -> str:
    normalized = (mode or "local").strip().lower()
    if normalized not in {"local", "remote", "hybrid"}:
        raise ValueError(f"unsupported translation mode: {mode}")
    return normalized


def _ensure_translation_cache_loaded() -> dict[str, str]:
    global _TRANSLATION_CACHE, _TRANSLATION_CACHE_DIR_READY
    if _TRANSLATION_CACHE is None:
        cache_path = Path(_TRANSLATION_SETTINGS["cache_path"])
        try:
            if cache_path.exists():
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
                _TRANSLATION_CACHE = payload if isinstance(payload, dict) else {}
            else:
                _TRANSLATION_CACHE = {}
        except Exception:
            _TRANSLATION_CACHE = {}
    if not _TRANSLATION_CACHE_DIR_READY:
        try:
            Path(_TRANSLATION_SETTINGS["cache_path"]).parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        _TRANSLATION_CACHE_DIR_READY = True
    return _TRANSLATION_CACHE


def _save_translation_cache() -> None:
    cache = _ensure_translation_cache_loaded()
    cache_path = Path(_TRANSLATION_SETTINGS["cache_path"])
    tmp_path = cache_path.with_suffix(cache_path.suffix + ".tmp")
    try:
        tmp_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        tmp_path.replace(cache_path)
    except Exception:
        pass


def configure_translation(
    mode: str | None = None,
    remote_timeout: float | None = None,
    remote_limit: int | None = None,
    budget_ms: int | None = None,
    cache_path: str | None = None,
) -> None:
    global _TRANSLATION_CACHE, _TRANSLATION_CACHE_DIR_READY
    _TRANSLATION_SETTINGS["mode"] = _normalize_translation_mode(mode or _TRANSLATION_SETTINGS["mode"])
    if remote_timeout is not None:
        _TRANSLATION_SETTINGS["remote_timeout"] = max(0.2, float(remote_timeout))
    if remote_limit is not None:
        _TRANSLATION_SETTINGS["remote_limit"] = max(0, int(remote_limit))
    if budget_ms is not None:
        _TRANSLATION_SETTINGS["budget_ms"] = max(0, int(budget_ms))
    if cache_path is not None:
        _TRANSLATION_SETTINGS["cache_path"] = Path(cache_path)
        _TRANSLATION_CACHE = None
        _TRANSLATION_CACHE_DIR_READY = False
    _TRANSLATION_SETTINGS["remote_calls"] = 0
    _TRANSLATION_SETTINGS["budget_started_at"] = None
    translate_text_base.cache_clear()


def _translation_cache_key(text: str, fallback: str) -> str:
    return f"{TRANSLATION_RULESET_VERSION}\n{text}\n<<fallback>>\n{fallback}"


def _translation_budget_allows_remote() -> bool:
    if _TRANSLATION_SETTINGS["mode"] == "local":
        return False
    limit = int(_TRANSLATION_SETTINGS["remote_limit"] if _TRANSLATION_SETTINGS["remote_limit"] is not None else 0)
    if limit <= 0:
        return False
    if _TRANSLATION_SETTINGS["remote_calls"] >= limit:
        return False
    budget_ms = int(_TRANSLATION_SETTINGS["budget_ms"] or 0)
    now = time.monotonic()
    started = _TRANSLATION_SETTINGS.get("budget_started_at")
    if started is None:
        _TRANSLATION_SETTINGS["budget_started_at"] = now
        return True
    if budget_ms > 0 and (now - started) * 1000 >= budget_ms:
        return False
    return True


def chineseize_source_name(source: str | None) -> str:
    if not source:
        return "未知来源"
    clean = SOURCE_SUFFIX_RE.sub("", source).strip()
    mapped = CN_SOURCE_NAMES.get(clean.lower(), clean)
    mapped = mapped.strip(" -–—|，。；;:：& ")
    if not mapped:
        return "未知来源"
    if re.search(r"[A-Za-z]", mapped):
        host = mapped.lower().replace("www.", "")
        if "google" in host:
            return "谷歌新闻"
        if "." in host:
            host = host.split(".")[0]
        host = re.sub(r"[^a-z0-9]+", " ", host).strip()
        if host and host not in {"news", "media", "source"}:
            return host.upper() if len(host) <= 4 else host.title()
        return "未知来源"
    return mapped


def _normalize_translated_text(text: str | None, fallback: str = "相关事件出现新进展") -> str:
    if not text:
        return fallback
    out = strip_foreign_surface_noise(html.unescape(text).strip())
    out = SOURCE_SUFFIX_RE.sub("", out).strip(" -–—|，。；;:：")
    out = TITLE_DATE_RE.sub(" ", out)
    out = re.sub(r"\s+", " ", out)
    for pattern, repl in CN_PHRASE_RULES:
        out = re.sub(pattern, repl, out, flags=re.I)
    out = out.replace(" - ", "，").replace(" | ", "，")
    out = out.replace(" after ", " 在……之后 ").replace(" amid ", " 在……背景下 ")
    out = ASCII_WORD_RE.sub("", out)
    out = re.sub(r"\s+", "", out)
    out = re.sub(r"[,:;]+", "，", out)
    out = re.sub(r"[.!?]+", "。", out)
    out = re.sub(r"[|｜/]+", "，", out)
    out = re.sub(r"[-–—]{2,}", "，", out)
    out = re.sub(r"，+", "，", out)
    out = re.sub(r"。+", "。", out)
    out = re.sub(r"^[，。；;:：'‘’“”()（）\[\]【】-]+", "", out)
    out = re.sub(r"[，。；;:：'‘’“”()（）\[\]【】-]+$", "", out)
    return out or fallback


def _normalize_cn_title_surface(text: str | None) -> str:
    if not text:
        return ""
    out = strip_foreign_surface_noise(html.unescape(text).strip())
    out = SOURCE_SUFFIX_RE.sub("", out).strip(CN_TITLE_PUNCT_STRIP)
    out = TITLE_DATE_RE.sub(" ", out)
    out = re.sub(r"\s+", "", out)
    out = out.replace(" - ", "，").replace(" | ", "，")
    out = re.sub(r"[,:;；]+", "，", out)
    out = re.sub(r"[|｜/]+", "，", out)
    out = re.sub(r"[-–—]+", "，", out)
    out = re.sub(r"，+", "，", out)
    out = re.sub(r"。+", "。", out)
    return out.strip(CN_TITLE_PUNCT_STRIP)


def _compress_cn_actor_pairs(text: str) -> str:
    out = text
    out = re.sub(r"(?:美国与中国|中国与美国|美国和中国|中国和美国|美国中国|中国美国|美国，中国|中国，美国|中美)(?=(?:贸易谈判|贸易会谈|会谈|谈判|磋商|峰会)|.*(?:贸易谈判|贸易会谈|会谈|谈判|磋商|峰会))", "美中", out)
    out = re.sub(r"美中，+", "美中", out)
    out = re.sub(r"特朗普(?:与|和|-)习近平峰会", "特朗普-习近平峰会", out)
    out = re.sub(r"习近平(?:与|和|-)特朗普峰会", "特朗普-习近平峰会", out)
    return out


def _contains_cn_title_action(fragment: str) -> bool:
    return any(term in fragment for term in CN_TITLE_ACTION_TERMS)


def _find_cn_terms_in_order(text: str, terms: tuple[str, ...] | set[str]) -> list[str]:
    hits: list[tuple[int, int, str]] = []
    for term in terms:
        idx = text.find(term)
        if idx >= 0:
            hits.append((idx, -len(term), term))
    hits.sort()

    ordered: list[str] = []
    for _idx, _neg_len, term in hits:
        if term not in ordered:
            ordered.append(term)
    return ordered


def contains_cjk(text: str | None) -> bool:
    return bool(CJK_CHAR_RE.search(text or ""))


def candidate_has_event_signal(text: str | None) -> bool:
    clean = clean_title_candidate(text) or clean_html(text or "")
    if not clean:
        return False
    low = clean.lower()
    if any(term in low for term in EVENT_TERMS):
        return True
    return any(term in clean for term in CN_TITLE_ACTION_TERMS) or any(term in clean for term in CN_TITLE_EVENT_NOUNS)


def semantic_cn_surface(text: str | None, source: str | None = None) -> str:
    raw = clean_title_candidate(text, source=source) or clean_html(text or "")
    if not raw:
        return ""
    if contains_cjk(raw):
        return polish_cn_title(raw, fallback="") or _normalize_cn_title_surface(raw)
    translated = _normalize_translated_text(raw, fallback="")
    return polish_cn_title(translated, fallback=translated)


def extract_cn_semantic_units(text: str | None) -> list[str]:
    surface = semantic_cn_surface(text)
    if not contains_cjk(surface):
        return []

    ordered: list[str] = []

    def _push(unit: str) -> None:
        if not unit or unit in ordered or unit in CN_GENERIC_SEMANTIC_TERMS:
            return
        ordered.append(unit)

    for term in _find_cn_terms_in_order(surface, CN_SEMANTIC_PRIORITY_TERMS):
        _push(term)
        if len(ordered) >= 8:
            return ordered[:8]

    fragments = [frag.strip(CN_TITLE_PUNCT_STRIP) for frag in re.split(r"[，。；;:：、/｜|\s]+", surface) if frag.strip(CN_TITLE_PUNCT_STRIP)]
    for fragment in fragments:
        if len(fragment) < 2 or len(fragment) > 18:
            continue
        if fragment in CN_GENERIC_SEMANTIC_TERMS:
            continue
        if fragment.endswith(("新闻", "快讯", "直播")) and len(fragment) <= 6:
            continue
        _push(fragment)
        if len(ordered) >= 8:
            break
    return ordered[:8]


def semantic_units_for_text(text: str | None, source: str | None = None) -> list[str]:
    clean = clean_title_candidate(text, source=source) or clean_html(text or "")
    if not clean:
        return []

    ordered: list[str] = []
    for token in event_signature_tokens(clean, clean):
        if token not in ordered:
            ordered.append(token)
    for unit in extract_cn_semantic_units(clean if contains_cjk(clean) else semantic_cn_surface(clean, source=source)):
        if unit not in ordered:
            ordered.append(unit)
    return ordered[:10]


def summary_semantic_units(summary: str | None, source: str | None = None) -> list[str]:
    clean_summary = clean_html(summary or "")
    if not clean_summary:
        return []

    ordered: list[str] = []
    for candidate in extract_summary_title_candidates(clean_summary, source=source):
        for unit in semantic_units_for_text(candidate, source=source):
            if unit not in ordered:
                ordered.append(unit)
        if len(ordered) >= 10:
            return ordered[:10]

    for token in event_signature_tokens(clean_summary, clean_summary):
        if token not in ordered:
            ordered.append(token)
    for unit in extract_cn_semantic_units(clean_summary if contains_cjk(clean_summary) else semantic_cn_surface(clean_summary, source=source)):
        if unit not in ordered:
            ordered.append(unit)
    return ordered[:10]


def item_semantic_units(item: dict[str, Any]) -> list[str]:
    cached = item.get("semantic_units")
    if cached:
        return cached

    source = item.get("source") or item.get("source_domain")
    ordered: list[str] = []
    for unit in semantic_units_for_text(item.get("title"), source=source):
        if unit not in ordered:
            ordered.append(unit)
    for unit in summary_semantic_units(item.get("summary") or "", source=source):
        if unit not in ordered:
            ordered.append(unit)
    item["semantic_units"] = ordered[:10]
    return item["semantic_units"]


def _military_pick_role_surface(fragment: str | None, allow_location: bool = False) -> str:
    surface = _normalize_cn_title_surface(fragment)
    if not surface:
        return ""

    for term in _find_cn_terms_in_order(surface, MILITARY_CN_ENTITY_TERMS):
        if term in MILITARY_PERSON_TERMS:
            continue
        if not allow_location and term in MILITARY_CN_LOCATION_TERMS:
            continue
        return term

    if allow_location:
        for term in _find_cn_terms_in_order(surface, MILITARY_CN_LOCATION_TERMS):
            if term:
                return term

    if re.fullmatch(r"[\u4e00-\u9fff]{2,8}", surface) and surface not in MILITARY_PERSON_TERMS and surface not in MILITARY_CN_QUALIFIER_TERMS and surface not in MILITARY_ATTACK_ACTION_TERMS:
        return surface
    return ""



def _military_target_components(fragment: str | None) -> tuple[str, list[str], list[str]]:
    surface = _normalize_cn_title_surface(fragment)
    if not surface:
        return "", [], []

    entities: list[str] = []
    for term in _find_cn_terms_in_order(surface, MILITARY_CN_ENTITY_TERMS):
        if term in MILITARY_PERSON_TERMS or term in entities:
            continue
        entities.append(term)

    target = ""
    extra_entities: list[str] = []
    locations: list[str] = []
    for term in entities:
        if term in MILITARY_CN_LOCATION_TERMS:
            if term not in locations:
                locations.append(term)
            continue
        if not target:
            target = term
            continue
        if term not in extra_entities:
            extra_entities.append(term)
    return target, extra_entities, locations



def _military_attack_components(candidate: str | None) -> dict[str, Any]:
    clean = _normalize_cn_title_surface(candidate)
    if not clean:
        return {}

    attack_union = "|".join(map(re.escape, MILITARY_ATTACK_ACTION_TERMS))
    qualifier_union = "|".join(map(re.escape, MILITARY_CN_QUALIFIER_TERMS))
    patterns = (
        re.compile(
            rf"^(?P<subject_raw>[\u4e00-\u9fff]{{2,16}}?)对(?P<target_raw>[\u4e00-\u9fff]{{2,24}}?)(?:发动)?(?P<qualifier>{qualifier_union})?(?P<action>{attack_union})(?:持续|继续)?$"
        ),
        re.compile(
            rf"^(?P<prefix_raw>[\u4e00-\u9fff]{{0,20}}?)(?P<action>{attack_union})(?:持续|继续)?对(?P<target_raw>[\u4e00-\u9fff]{{2,24}})$"
        ),
    )

    for pattern in patterns:
        match = pattern.match(clean)
        if not match:
            continue
        subject = _military_pick_role_surface(match.groupdict().get("subject_raw") or match.groupdict().get("prefix_raw") or "")
        target, extra_entities, locations = _military_target_components(match.group("target_raw"))
        return {
            "subject": subject,
            "target": target,
            "action": match.group("action"),
            "qualifier": match.groupdict().get("qualifier") or "",
            "extra_entities": extra_entities,
            "locations": locations,
        }
    return {}



def _assemble_military_attack_phrase(subject: str = "", target: str = "", action: str = "", qualifier: str = "") -> str:
    if action not in MILITARY_ATTACK_ACTION_TERMS:
        return ""

    if subject and target:
        if qualifier == "持续":
            phrase = f"{subject}对{target}持续{action}"
        elif qualifier:
            phrase = f"{subject}对{target}发动{qualifier}{action}"
        else:
            phrase = f"{subject}对{target}{action}"
        return polish_cn_title(phrase, fallback=phrase)

    if subject:
        if qualifier == "持续":
            phrase = f"{subject}持续{action}"
        elif qualifier:
            phrase = f"{subject}发动{qualifier}{action}"
        else:
            phrase = f"{subject}{action}"
        return polish_cn_title(phrase, fallback=phrase)

    if target:
        if qualifier == "持续":
            phrase = f"对{target}持续{action}"
        elif qualifier:
            phrase = f"对{target}发动{qualifier}{action}"
        else:
            phrase = f"对{target}{action}"
        return polish_cn_title(phrase, fallback=phrase)
    return ""



def _normalize_fragmentary_military_attack_surface(text: str | None) -> str:
    clean = _normalize_cn_title_surface(text)
    if not clean:
        return ""
    if _find_cn_terms_in_order(clean, MILITARY_CN_ENTITY_TERMS):
        return ""

    collapsed = re.sub(r"^\d{1,3}(?=[\u4e00-\u9fff])", "", clean)
    collapsed = re.sub(r"[，。；;:：、]+", "", collapsed)
    if not collapsed or any(marker in collapsed for marker in ("对", "向", "发动")):
        return ""

    attack_terms = sorted(MILITARY_ATTACK_ACTION_TERMS, key=len, reverse=True)
    action = next((term for term in attack_terms if term in collapsed), "")
    if not action:
        return ""

    action_idx = collapsed.find(action)
    prefix = collapsed[:action_idx]
    suffix = collapsed[action_idx + len(action):]
    if not prefix:
        return ""
    while suffix.startswith(action):
        suffix = suffix[len(action):]
    if suffix and suffix not in {"持续", "继续"}:
        return ""

    qualifiers: list[str] = []
    rest = prefix
    ordered_qualifiers = sorted(MILITARY_CN_QUALIFIER_TERMS, key=len, reverse=True)
    while rest:
        matched = next((term for term in ordered_qualifiers if rest.startswith(term)), "")
        if not matched:
            return ""
        qualifiers.append(matched)
        rest = rest[len(matched):]

    if not qualifiers:
        return ""
    preferred_qualifier = "新一轮" if "新一轮" in qualifiers else qualifiers[0]
    return f"{preferred_qualifier}{action}"



def _is_fragmentary_military_attack_surface(text: str | None) -> bool:
    canonical = _normalize_fragmentary_military_attack_surface(text)
    if not canonical:
        return False
    clean = _normalize_cn_title_surface(text)
    action_hits = _find_cn_terms_in_order(canonical, MILITARY_ATTACK_ACTION_TERMS)
    if not any(term in MILITARY_ATTACK_ACTION_TERMS for term in action_hits):
        return False
    return not _find_cn_terms_in_order(clean, MILITARY_CN_ENTITY_TERMS)



def _sanitize_military_cn_candidate(text: str | None) -> str:
    clean = polish_cn_title(text, fallback="")
    if not clean:
        return ""

    attack_union = "|".join(map(re.escape, MILITARY_ATTACK_ACTION_TERMS))
    qualifier_union = "|".join(map(re.escape, MILITARY_CN_QUALIFIER_TERMS))
    reporting_union = "称|表示|宣布|宣称|证实|披露"
    previous = ""
    while clean and clean != previous:
        previous = clean
        clean = re.sub(r"(?<=[\u4e00-\u9fff])\d{1,3}(?=$|[^\u4e00-\u9fff])", "", clean)
        clean = re.sub(
            rf"^([\u4e00-\u9fff]{{2,8}})(?:{reporting_union})(?=对[\u4e00-\u9fff]{{2,8}}(?:发动)?(?:{qualifier_union})?(?:{attack_union})(?:持续|继续)?)",
            r"\1",
            clean,
        )
        clean = re.sub(
            rf"^([\u4e00-\u9fff]{{2,8}})(?:{reporting_union})(?=(?:发动)?(?:{qualifier_union})?(?:{attack_union})对[\u4e00-\u9fff]{{2,8}})",
            r"\1",
            clean,
        )
        clean = re.sub(
            rf"^([\u4e00-\u9fff]{{2,8}})(?:{reporting_union})(?=(?:发动)?(?:{qualifier_union})?(?:{attack_union})(?:持续|继续)?)",
            r"\1",
            clean,
        )
        fragmentary_surface = _normalize_fragmentary_military_attack_surface(clean)
        if fragmentary_surface:
            clean = fragmentary_surface
        attack_parts = _military_attack_components(clean)
        if attack_parts and attack_parts.get("subject") and (attack_parts.get("locations") or attack_parts.get("extra_entities")):
            canonical = _assemble_military_attack_phrase(
                subject=attack_parts.get("subject") or "",
                target=attack_parts.get("target") or "",
                action=attack_parts.get("action") or "",
                qualifier=attack_parts.get("qualifier") or "",
            )
            if canonical:
                clean = canonical
        clean = polish_cn_title(clean, fallback="")
    return clean


def _is_numeric_fragmentary_military_surface(text: str | None) -> bool:
    clean = _normalize_cn_title_surface(text)
    if not clean:
        return False
    if re.search(r"\d", clean) and _is_fragmentary_military_attack_surface(clean):
        return True
    if not re.search(r"\d", clean):
        return False

    attack_union = "|".join(map(re.escape, MILITARY_ATTACK_ACTION_TERMS))
    entity_union = "|".join(map(re.escape, MILITARY_CN_ENTITY_TERMS))
    if re.fullmatch(rf"\d{{1,3}}(?:{attack_union})[，。]?(?:{entity_union})", clean):
        return True
    if re.fullmatch(rf"\d{{1,3}}(?:{entity_union}){{1,3}}(?:{attack_union})", clean):
        return True

    action_hits = _find_cn_terms_in_order(clean, MILITARY_CN_ACTION_TERMS)
    entity_hits = _find_cn_terms_in_order(clean, MILITARY_CN_ENTITY_TERMS)
    attack_parts = _military_attack_components(clean)
    fragments = [fragment for fragment in re.split(r"[，。；;:：、]+", clean) if fragment]

    if attack_parts.get("subject") and attack_parts.get("target"):
        return False
    if any(term in MILITARY_ATTACK_ACTION_TERMS for term in action_hits) and len(clean) <= 12:
        if len(entity_hits) >= 2 and "对" not in clean and "向" not in clean:
            return True
        if entity_hits and len(fragments) <= 3 and (clean[0].isdigit() or any(ch.isdigit() for ch in fragments[0])):
            return True
        if len(clean) <= 8:
            return True
    return False



def _is_dirty_military_cn_candidate(text: str | None) -> bool:
    clean = _sanitize_military_cn_candidate(text)
    if not clean:
        return True
    if clean in CN_GENERIC_SEMANTIC_TERMS or clean in CN_GENERIC_EVENT_TITLE_FALLBACKS:
        return True
    if looks_like_low_quality_title_candidate(clean, summary=clean):
        return True
    if _is_fragmentary_military_attack_surface(clean):
        return True
    if _is_numeric_fragmentary_military_surface(clean):
        return True

    attack_union = "|".join(map(re.escape, MILITARY_ATTACK_ACTION_TERMS))
    qualifier_union = "|".join(map(re.escape, MILITARY_CN_QUALIFIER_TERMS))
    attack_fragment_patterns = (
        rf"^(?:{qualifier_union})?(?:{attack_union})(?:持续|继续)?$",
        rf"^对[\u4e00-\u9fff]{{2,8}}$",
        rf"^(?:对[\u4e00-\u9fff]{{2,8}})?(?:{qualifier_union})?(?:{attack_union})(?:持续|继续)?$",
        rf"^(?:{attack_union})(?:持续|继续)?对[\u4e00-\u9fff]{{2,8}}$",
    )
    if any(re.fullmatch(pattern, clean) for pattern in attack_fragment_patterns):
        return True

    action_hits = _find_cn_terms_in_order(clean, MILITARY_CN_ACTION_TERMS)
    entity_hits = _find_cn_terms_in_order(clean, MILITARY_CN_ENTITY_TERMS)
    attack_parts = _military_attack_components(clean)
    if any(term in MILITARY_ATTACK_ACTION_TERMS for term in action_hits):
        if not entity_hits and len(clean) <= 8:
            return True
        if "在……之后" in clean and not attack_parts:
            return True
        if any(term in clean for term in MILITARY_CN_LOCATION_TERMS) and not attack_parts:
            return True
        if len(entity_hits) == 1 and len(clean) <= 6 and not attack_parts and "对" not in clean and "向" not in clean and "发动" not in clean and not _find_cn_terms_in_order(clean, MILITARY_CN_QUALIFIER_TERMS):
            return True
    return False


def _military_extract_roles(candidate: str) -> tuple[str, str]:
    clean = _sanitize_military_cn_candidate(candidate)
    if not clean:
        return "", ""

    attack_parts = _military_attack_components(clean)
    if attack_parts:
        return attack_parts.get("subject") or "", attack_parts.get("target") or ""

    attack_union = "|".join(map(re.escape, MILITARY_ATTACK_ACTION_TERMS))
    action_union = "|".join(map(re.escape, MILITARY_CN_ACTION_TERMS))
    qualifier_union = "|".join(map(re.escape, MILITARY_CN_QUALIFIER_TERMS))

    launched_subject = re.match(r"^发动(?P<subject>[\u4e00-\u9fff]{2,8})$", clean)
    if launched_subject:
        subject = _military_pick_role_surface(launched_subject.group("subject"))
        if subject:
            return subject, ""

    subject_only = re.match(
        rf"^(?P<subject>[\u4e00-\u9fff]{{2,12}}?)(?:发动)?(?:{qualifier_union})?(?:{action_union})(?:持续|继续)?$",
        clean,
    )
    if subject_only:
        subject = _military_pick_role_surface(subject_only.group("subject"))
        raw_subject = subject_only.group("subject")
        if subject:
            return subject, ""
        if raw_subject not in MILITARY_CN_QUALIFIER_TERMS and raw_subject not in MILITARY_ATTACK_ACTION_TERMS:
            return raw_subject, ""

    target_only = re.match(
        rf"^(?:{attack_union})(?:持续|继续)?对(?P<target>[\u4e00-\u9fff]{{2,12}}?)$",
        clean,
    )
    if target_only:
        return "", target_only.group("target")

    prefixed_target = re.match(
        rf"^对(?P<target>[\u4e00-\u9fff]{{2,12}}?)(?:{attack_union})(?:持续|继续)?$",
        clean,
    )
    if prefixed_target:
        return "", prefixed_target.group("target")

    if "军事飞行" in clean:
        subject = clean.split("军事飞行", 1)[0].rstrip("对")
        return subject, ""
    return "", ""


def _military_attack_specificity_score(candidate: str | None) -> int:
    clean = _sanitize_military_cn_candidate(candidate)
    if not clean:
        return 0
    attack_parts = _military_attack_components(clean)
    if not attack_parts:
        return 0
    score = 0
    if attack_parts.get("subject"):
        score += 2
    if attack_parts.get("target"):
        score += 3
    qualifier = attack_parts.get("qualifier") or ""
    if qualifier == "新一轮":
        score += 4
    elif qualifier in {"升级", "再度", "再次"}:
        score += 2
    elif qualifier in {"持续", "继续"}:
        score += 1
    if "发动" in clean:
        score += 3
    return score


def should_prefer_military_rescue_title(current: str | None, rescue: str | None) -> bool:
    rescue_clean = _sanitize_military_cn_candidate(rescue)
    if not rescue_clean or _is_dirty_military_cn_candidate(rescue_clean):
        return False

    current_surface = polish_cn_title(current, fallback="")
    current_clean = _sanitize_military_cn_candidate(current_surface)
    if not current_surface or not current_clean:
        return True
    if current_surface != current_clean and current_clean == rescue_clean:
        return True
    if _is_dirty_military_cn_candidate(current_surface):
        return True

    rescue_quality = raw_title_quality_score(rescue_clean, rescue_clean)
    current_quality = raw_title_quality_score(current_surface, current_surface)
    current_low_hits = _find_cn_terms_in_order(current_clean, MILITARY_CN_LOW_SIGNAL_TERMS)
    rescue_is_consensus_phrase = any(term in rescue_clean for term in ("海上对峙", "空中对峙", "军机活动", "军事演习", "军演"))
    current_is_oneoff_probe = any(term in current_low_hits for term in ("追踪", "靠近", "逼近", "穿越中线"))
    if rescue_is_consensus_phrase and current_is_oneoff_probe and rescue_quality >= current_quality - 2:
        return True

    rescue_subject, rescue_target = _military_extract_roles(rescue_clean)
    current_subject, current_target = _military_extract_roles(current_clean)
    rescue_action_hits = _find_cn_terms_in_order(rescue_clean, MILITARY_ATTACK_ACTION_TERMS)
    current_action_hits = _find_cn_terms_in_order(current_clean, MILITARY_ATTACK_ACTION_TERMS)
    rescue_action = next((term for term in rescue_action_hits if term in MILITARY_ATTACK_ACTION_TERMS), "")
    current_action = next((term for term in current_action_hits if term in MILITARY_ATTACK_ACTION_TERMS), "")
    rescue_specificity = _military_attack_specificity_score(rescue_clean)
    current_specificity = _military_attack_specificity_score(current_clean)
    if (
        rescue_subject
        and rescue_target
        and rescue_subject == current_subject
        and rescue_target == current_target
        and rescue_action
        and rescue_action == current_action
        and rescue_specificity >= current_specificity + 3
        and rescue_quality >= current_quality - 3
    ):
        return True
    if _is_mixed_axis_military_title(rescue_clean):
        if current_subject and not current_target and current_action in MILITARY_ATTACK_ACTION_TERMS and rescue_quality >= 20:
            return True
        if current_subject and current_target and current_action in MILITARY_ATTACK_ACTION_TERMS and rescue_quality >= current_quality + 6:
            return True
    if rescue_subject and rescue_target:
        if current_target == rescue_target and current_subject and current_subject != rescue_subject and rescue_quality >= current_quality - 3:
            return True
        if current_target == rescue_target and not current_subject and rescue_quality >= current_quality - 4:
            return True
        if current_subject == rescue_target and not current_target and rescue_quality >= current_quality - 4:
            return True
        if current_subject == rescue_subject and not current_target and current_action == rescue_action and rescue_quality >= current_quality - 2:
            return True

    return rescue_quality >= current_quality + 8


def _military_en_role_hits(text: str) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    for pattern, label in MILITARY_EN_ROLE_PATTERNS:
        for match in pattern.finditer(text or ""):
            hits.append((match.start(), label))
    hits.sort()
    return hits



def _military_en_nearest_actor_before(text: str, anchor: int) -> str:
    candidates = [(idx, label) for idx, label in _military_en_role_hits(text) if idx <= anchor]
    if not candidates:
        return ""
    return max(candidates, key=lambda item: item[0])[1]



def _military_en_role_label(text: str | None) -> str:
    raw = text or ""
    for pattern, label in MILITARY_EN_ROLE_PATTERNS:
        if pattern.search(raw):
            return label
    return ""



def _military_en_material_cn_candidates(material: str | None) -> list[str]:
    raw = clean_title_candidate(material) or clean_html(material or "")
    if not raw or contains_cjk(raw):
        return []

    text = re.sub(r"\s+", " ", raw).strip()
    if not text or not MILITARY_EN_ACTION_HINT_RE.search(text):
        return []

    qualifier = "新一轮" if MILITARY_EN_NEW_WAVE_HINT_RE.search(text) else ("持续" if MILITARY_EN_CONTINUE_HINT_RE.search(text) else "")
    launch_like = bool(MILITARY_EN_LAUNCH_HINT_RE.search(text))
    out: list[str] = []
    seen: set[str] = set()

    for target_match in MILITARY_EN_TARGETED_PREP_RE.finditer(text):
        target = _military_en_role_label(target_match.group(1))
        if not target:
            continue
        subject = _military_en_nearest_actor_before(text, target_match.start())
        if subject == target:
            subject = ""
        if subject and target:
            if launch_like and qualifier != "持续":
                candidate = polish_cn_title(f"{subject}对{target}发动{qualifier}打击" if qualifier else f"{subject}对{target}发动打击", fallback="")
            else:
                candidate = _assemble_military_attack_phrase(subject=subject, target=target, action="打击", qualifier=qualifier)
        elif target and qualifier == "持续":
            candidate = _assemble_military_attack_phrase(target=target, action="打击", qualifier="持续")
        else:
            candidate = ""
        clean = _sanitize_military_cn_candidate(candidate)
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out



def _military_material_cn_candidates(materials: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for material in materials:
        raw = clean_title_candidate(material) or clean_html(material or "")
        if not raw:
            continue
        english_candidates = _military_en_material_cn_candidates(raw)
        english_role_pairs = {
            _military_extract_roles(candidate)
            for candidate in english_candidates
            if all(_military_extract_roles(candidate))
        }
        cn_surfaces: list[str] = []
        if contains_cjk(raw):
            split_fragments = [fragment.strip(" ，。；;:：") for fragment in re.split(r"[，、。；;]+", raw) if fragment.strip(" ，。；;:：")]
            if len(split_fragments) >= 2:
                cn_surfaces.extend(split_fragments)
            else:
                cn_surfaces.append(raw)
        else:
            cn_surfaces.extend([
                chineseize_text(raw, fallback=""),
                chineseize_title(raw, fallback=""),
            ])
        candidates = [(candidate, "english") for candidate in english_candidates] + [
            (polish_cn_title(surface, fallback=""), "translated")
            for surface in cn_surfaces
            if surface
        ]
        for candidate, origin in candidates:
            clean = _sanitize_military_cn_candidate(candidate)
            if not clean or clean in seen:
                continue
            if clean in CN_GENERIC_SEMANTIC_TERMS or clean in CN_GENERIC_EVENT_TITLE_FALLBACKS:
                continue
            roles = _military_extract_roles(clean)
            if origin != "english" and english_role_pairs and roles[1]:
                if roles[0] and any(pair[1] == roles[1] and pair[0] and pair[0] != roles[0] for pair in english_role_pairs):
                    continue
                if not roles[0] and any(pair[1] == roles[1] and pair[0] for pair in english_role_pairs):
                    continue
            seen.add(clean)
            out.append(clean)
    return out



def _military_consensus_counts(candidates: list[str], terms: tuple[str, ...] | set[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for candidate in candidates:
        for term in dict.fromkeys(_find_cn_terms_in_order(candidate, terms)):
            counts[term] = counts.get(term, 0) + 1
    return counts


def _military_attack_pair_counts(candidates: list[str]) -> dict[tuple[str, str, str], int]:
    counts: dict[tuple[str, str, str], int] = {}
    for candidate in candidates:
        attack_parts = _military_attack_components(candidate)
        subject = attack_parts.get("subject") or ""
        target = attack_parts.get("target") or ""
        action = attack_parts.get("action") or ""
        if not (subject and target and action):
            continue
        key = (subject, target, action)
        counts[key] = counts.get(key, 0) + 1
    return counts



def _military_has_subject_action_only_candidate(candidates: list[str], subject: str, action: str) -> bool:
    if not subject or action not in MILITARY_ATTACK_ACTION_TERMS:
        return False
    for candidate in candidates:
        candidate_subject, candidate_target = _military_extract_roles(candidate)
        if candidate_subject != subject or candidate_target:
            continue
        action_hits = _find_cn_terms_in_order(candidate, MILITARY_ATTACK_ACTION_TERMS)
        if action in action_hits:
            return True
    return False



def _military_attack_actor_hint(candidate: str) -> str:
    attack_parts = _military_attack_components(candidate)
    subject = attack_parts.get("subject") or ""
    if subject and subject not in MILITARY_PERSON_TERMS and subject not in MILITARY_CN_LOCATION_TERMS:
        return subject

    subject_hint, target_hint = _military_extract_roles(candidate)
    if subject_hint and not target_hint and subject_hint not in MILITARY_PERSON_TERMS and subject_hint not in MILITARY_CN_LOCATION_TERMS:
        return subject_hint

    action_hits = _find_cn_terms_in_order(candidate, MILITARY_ATTACK_ACTION_TERMS)
    if not any(term in MILITARY_ATTACK_ACTION_TERMS for term in action_hits):
        return ""

    for term in _find_cn_terms_in_order(candidate, MILITARY_CN_ENTITY_TERMS):
        if term in MILITARY_PERSON_TERMS or term in MILITARY_CN_LOCATION_TERMS:
            continue
        return term
    return ""



def _military_mixed_axis_label(actors: list[str]) -> str:
    unique = [actor for actor in actors if actor]
    if len(unique) < 2:
        return ""
    key = tuple(sorted(unique[:2]))
    label = MILITARY_MIXED_AXIS_PAIR_LABELS.get(key, "")
    if label:
        return label
    return "与".join(unique[:2])



def _military_best_location_axis_label(entity_counts: dict[str, int]) -> str:
    repeated_locations = [
        term for term in MILITARY_CN_LOCATION_TERMS
        if entity_counts.get(term, 0) >= 2
    ]
    if not repeated_locations:
        return ""
    ranked = sorted(
        repeated_locations,
        key=lambda term: (entity_counts.get(term, 0), len(term), term != "海峡"),
        reverse=True,
    )
    return ranked[0]



def _is_mixed_axis_military_title(text: str | None) -> bool:
    clean = _sanitize_military_cn_candidate(text)
    if not clean or "军事局势" not in clean:
        return False
    if any(label in clean for label in MILITARY_MIXED_AXIS_PAIR_LABELS.values()):
        return True
    if any(term in clean for term in MILITARY_CN_LOCATION_TERMS):
        return True
    entity_hits = [
        term for term in _find_cn_terms_in_order(clean, MILITARY_CN_ENTITY_TERMS)
        if term not in MILITARY_PERSON_TERMS and term not in MILITARY_CN_LOCATION_TERMS
    ]
    return len(dict.fromkeys(entity_hits)) >= 2



def _recover_mixed_attack_axis_cn_title(
    candidates: list[str],
    entity_counts: dict[str, int],
    action_counts: dict[str, int],
    qualifier_counts: dict[str, int],
    support_candidates: list[str] | None = None,
) -> str:
    support_candidates = support_candidates or candidates
    attack_candidates = [
        candidate for candidate in candidates
        if any(term in MILITARY_ATTACK_ACTION_TERMS for term in _find_cn_terms_in_order(candidate, MILITARY_ATTACK_ACTION_TERMS))
    ]
    if len(attack_candidates) < 3:
        return ""

    total_votes = 0
    repeated_attack_action = max((action_counts.get(term, 0) for term in MILITARY_ATTACK_ACTION_TERMS), default=0)
    actor_counts: dict[str, int] = {}
    actor_order: list[str] = []
    for candidate in attack_candidates:
        actor = _military_attack_actor_hint(candidate)
        if not actor:
            continue
        if actor not in actor_order:
            actor_order.append(actor)
        actor_counts[actor] = actor_counts.get(actor, 0) + 1
        total_votes += 1

    suffix = MILITARY_MIXED_AXIS_SUFFIX_UPGRADE
    if qualifier_counts.get("持续", 0) >= 1 or qualifier_counts.get("继续", 0) >= 1 or total_votes >= 4:
        suffix = MILITARY_MIXED_AXIS_SUFFIX_STABLE

    if len(actor_counts) >= 2 and repeated_attack_action >= 2:
        ranked = sorted(
            actor_counts.items(),
            key=lambda item: (item[1], entity_counts.get(item[0], 0), -actor_order.index(item[0])),
            reverse=True,
        )
        top_actor, top_count = ranked[0]
        second_actor, second_count = ranked[1]
        if top_count >= 2 and second_count >= 2 and not (top_count >= second_count + 2 and top_count * 2 > total_votes + 1):
            label = _military_mixed_axis_label([top_actor, second_actor])
            if label:
                phrase = f"{label}{suffix}"
                return polish_cn_title(phrase, fallback=phrase)

    location_label = _military_best_location_axis_label(entity_counts)
    repeated_non_location_entities = [
        term for term in MILITARY_CN_ENTITY_TERMS
        if term not in MILITARY_PERSON_TERMS
        and term not in MILITARY_CN_LOCATION_TERMS
        and entity_counts.get(term, 0) >= 2
    ]
    if not location_label or len(repeated_non_location_entities) < 2 or repeated_attack_action < 2:
        return ""

    repeated_entity_set = set(repeated_non_location_entities)
    supporting_lines = 0
    for candidate in support_candidates:
        entity_hits = {
            term for term in _find_cn_terms_in_order(candidate, MILITARY_CN_ENTITY_TERMS)
            if term in repeated_entity_set
        }
        if location_label in candidate and entity_hits:
            supporting_lines += 1
        elif len(entity_hits) >= 2:
            supporting_lines += 1

    if supporting_lines < 2:
        return ""

    location_suffix = suffix
    if (
        location_suffix != MILITARY_MIXED_AXIS_SUFFIX_STABLE
        and (supporting_lines >= 3 or len(repeated_non_location_entities) >= 3 or entity_counts.get(location_label, 0) >= 3)
    ):
        location_suffix = MILITARY_MIXED_AXIS_SUFFIX_STABLE

    phrase = f"{location_label}{location_suffix}"
    return polish_cn_title(phrase, fallback=phrase)



def _military_consensus_attack_target(
    candidates: list[str],
    subject: str,
    action: str,
    preferred_target: str = "",
) -> str:
    if not subject or action not in MILITARY_ATTACK_ACTION_TERMS:
        return ""

    target_scores: dict[str, int] = {}
    target_supports: dict[str, int] = {}
    subject_bound_supports: dict[str, int] = {}

    for candidate in candidates:
        attack_parts = _military_attack_components(candidate)
        action_hits = _find_cn_terms_in_order(candidate, MILITARY_ATTACK_ACTION_TERMS)
        candidate_action = attack_parts.get("action") or next((term for term in action_hits if term in MILITARY_ATTACK_ACTION_TERMS), "")
        if candidate_action != action:
            continue

        candidate_subject = attack_parts.get("subject") or _military_extract_roles(candidate)[0]
        candidate_target = attack_parts.get("target") or _military_extract_roles(candidate)[1]
        if not candidate_target or candidate_target in MILITARY_PERSON_TERMS or candidate_target in MILITARY_CN_LOCATION_TERMS:
            continue
        if candidate_subject and candidate_subject != subject:
            continue

        weight = 3 if candidate_subject == subject else 2
        target_scores[candidate_target] = target_scores.get(candidate_target, 0) + weight
        target_supports[candidate_target] = target_supports.get(candidate_target, 0) + 1
        if candidate_subject == subject:
            subject_bound_supports[candidate_target] = subject_bound_supports.get(candidate_target, 0) + 1

    if not target_scores:
        return ""

    ranked = sorted(
        target_scores.items(),
        key=lambda item: (
            item[1],
            target_supports.get(item[0], 0),
            subject_bound_supports.get(item[0], 0),
            item[0] == preferred_target,
        ),
        reverse=True,
    )
    best_target, best_score = ranked[0]
    best_support = target_supports.get(best_target, 0)
    best_subject_support = subject_bound_supports.get(best_target, 0)
    runner_score = ranked[1][1] if len(ranked) >= 2 else 0
    runner_support = target_supports.get(ranked[1][0], 0) if len(ranked) >= 2 else 0

    if best_support < 2:
        return ""
    if best_score < 4:
        return ""
    if runner_score and best_score < runner_score + 2 and best_support <= runner_support:
        return ""
    if best_subject_support == 0 and best_score < 4:
        return ""
    return best_target



def _military_candidate_score(
    candidate: str,
    entity_counts: dict[str, int],
    action_counts: dict[str, int],
    attack_pair_counts: dict[tuple[str, str, str], int] | None = None,
) -> int:
    score = raw_title_quality_score(candidate, candidate)
    action_hits = _find_cn_terms_in_order(candidate, MILITARY_CN_ACTION_TERMS)
    entity_hits = _find_cn_terms_in_order(candidate, MILITARY_CN_ENTITY_TERMS)
    qualifier_hits = _find_cn_terms_in_order(candidate, MILITARY_CN_QUALIFIER_TERMS)
    score += len(action_hits) * 16
    score += len(entity_hits) * 8
    score += len(qualifier_hits) * 4
    score += sum(max(0, action_counts.get(term, 0) - 1) * 6 for term in action_hits)
    score += sum(max(0, entity_counts.get(term, 0) - 1) * 4 for term in entity_hits)
    attack_parts = _military_attack_components(candidate)
    if any(term in MILITARY_ATTACK_ACTION_TERMS for term in action_hits):
        score += 8
    if len(entity_hits) >= 2:
        score += 6
    if attack_pair_counts and attack_parts.get("subject") and attack_parts.get("target") and attack_parts.get("action"):
        repeats = max(0, attack_pair_counts.get((attack_parts["subject"], attack_parts["target"], attack_parts["action"]), 0) - 1)
        score += repeats * 14
    return score


def _military_low_signal_candidate_score(candidate: str, entity_counts: dict[str, int], low_signal_counts: dict[str, int]) -> int:
    score = raw_title_quality_score(candidate, candidate)
    low_hits = _find_cn_terms_in_order(candidate, MILITARY_CN_LOW_SIGNAL_TERMS)
    entity_hits = _find_cn_terms_in_order(candidate, MILITARY_CN_ENTITY_TERMS)
    score += len(low_hits) * 12
    score += sum(max(0, low_signal_counts.get(term, 0) - 1) * 8 for term in low_hits)
    score += sum(max(0, entity_counts.get(term, 0) - 1) * 6 for term in entity_hits)
    if any(term in low_hits for term in MILITARY_CN_LOW_SIGNAL_PREFER_TERMS):
        score += 10
    if any(term in candidate for term in MILITARY_CN_LOCATION_TERMS):
        score += 8
    if candidate.endswith("升级") or "持续" in candidate or "继续" in candidate:
        score += 6
    return score


def _military_candidates_with_terms(candidates: list[str], terms: tuple[str, ...] | set[str]) -> list[str]:
    return [candidate for candidate in candidates if _find_cn_terms_in_order(candidate, terms)]



def _military_best_air_location_label(candidates: list[str]) -> str:
    if any("台海周边" in candidate for candidate in candidates):
        return "台海周边"
    if any("台海" in candidate for candidate in candidates):
        return "台海"
    if any("对台" in candidate for candidate in candidates):
        return "台海周边"
    if any("台湾" in candidate or "中线" in candidate for candidate in candidates):
        return "台海周边"
    return ""



def _recover_low_signal_military_cn_title(candidates: list[str], entity_counts: dict[str, int], fallback: str = "") -> str:
    low_signal_counts = _military_consensus_counts(candidates, MILITARY_CN_LOW_SIGNAL_TERMS)
    low_signal_candidates = [
        candidate for candidate in candidates
        if _find_cn_terms_in_order(candidate, MILITARY_CN_LOW_SIGNAL_TERMS)
        and not _is_dirty_military_cn_candidate(candidate)
        and not looks_like_low_quality_title_candidate(candidate, summary=candidate)
    ]
    if not low_signal_candidates:
        return fallback

    repeated_location = any(entity_counts.get(term, 0) >= 2 for term in MILITARY_CN_LOCATION_TERMS)
    repeated_low_signal = any(low_signal_counts.get(term, 0) >= 2 for term in MILITARY_CN_LOW_SIGNAL_TERMS)

    air_candidates = _military_candidates_with_terms(low_signal_candidates, MILITARY_CN_AIR_LOW_SIGNAL_TERMS)
    air_activity_candidates = _military_candidates_with_terms(low_signal_candidates, MILITARY_CN_AIR_ACTIVITY_TERMS)
    air_location_candidates = [
        candidate for candidate in low_signal_candidates
        if any(term in candidate for term in MILITARY_CN_AIR_LOCATION_TERMS)
    ]
    repeated_air_hardware = len(air_candidates) >= 2
    repeated_air_activity = len(air_activity_candidates) >= 2
    repeated_air_location = len(air_location_candidates) >= 2

    if not repeated_location and not repeated_low_signal and not (repeated_air_hardware and repeated_air_location):
        return fallback

    naval_standoff_candidates = [
        candidate for candidate in low_signal_candidates
        if any(term in candidate for term in ("海上对峙",))
        and any(entity_counts.get(term, 0) >= 2 for term in _find_cn_terms_in_order(candidate, MILITARY_CN_LOCATION_TERMS))
    ]
    if naval_standoff_candidates:
        best_naval = max(
            naval_standoff_candidates,
            key=lambda candidate: _military_low_signal_candidate_score(candidate, entity_counts, low_signal_counts),
        )
        best_locations = [term for term in _find_cn_terms_in_order(best_naval, MILITARY_CN_LOCATION_TERMS) if entity_counts.get(term, 0) >= 2]
        if best_locations:
            qualifier = "升级" if "升级" in best_naval else ("持续" if "持续" in best_naval or "继续" in best_naval else "")
            phrase = f"{best_locations[0]}海上对峙{qualifier}"
            return polish_cn_title(phrase, fallback=phrase)

    if repeated_air_hardware and repeated_air_location and repeated_air_activity:
        air_location_label = _military_best_air_location_label(air_location_candidates)
        air_standoff_candidates = [
            candidate for candidate in low_signal_candidates
            if "空中对峙" in candidate or ("对峙" in candidate and any(term in candidate for term in MILITARY_CN_AIR_LOCATION_TERMS))
        ]
        if air_location_label and air_standoff_candidates:
            best_air = max(
                air_standoff_candidates,
                key=lambda candidate: _military_low_signal_candidate_score(candidate, entity_counts, low_signal_counts),
            )
            qualifier = "升级" if "升级" in best_air else ("持续" if "持续" in best_air or "继续" in best_air else "")
            phrase = f"{air_location_label}空中对峙{qualifier}"
            return polish_cn_title(phrase, fallback=phrase)
        repeated_china_actor = sum(1 for candidate in air_candidates if "中国" in candidate) >= 2
        if repeated_china_actor:
            phrase = "中国对台军机活动持续"
            return polish_cn_title(phrase, fallback=phrase)
        if air_location_label:
            phrase = f"{air_location_label}军机活动持续"
            return polish_cn_title(phrase, fallback=phrase)

    exercise_candidates = _military_candidates_with_terms(low_signal_candidates, MILITARY_CN_EXERCISE_LOW_SIGNAL_TERMS)
    taiwan_exercise_candidates = [
        candidate for candidate in exercise_candidates
        if any(term in candidate for term in MILITARY_CN_AIR_LOCATION_TERMS)
    ]
    repeated_exercise_signal = len(exercise_candidates) >= 2 or any(
        low_signal_counts.get(term, 0) >= 2 for term in MILITARY_CN_EXERCISE_LOW_SIGNAL_TERMS
    )
    repeated_taiwan_exercise_location = len(taiwan_exercise_candidates) >= 2
    repeated_china_exercise_actor = sum(1 for candidate in taiwan_exercise_candidates if "中国" in candidate) >= 2
    if repeated_exercise_signal and repeated_taiwan_exercise_location:
        best_exercise = max(
            taiwan_exercise_candidates,
            key=lambda candidate: _military_low_signal_candidate_score(candidate, entity_counts, low_signal_counts),
        ) if taiwan_exercise_candidates else ""
        qualifier = "升级" if "升级" in best_exercise else ("持续" if "持续" in best_exercise or "继续" in best_exercise else "")
        if repeated_china_exercise_actor:
            phrase = "中国对台军事演习" + qualifier
            return polish_cn_title(phrase, fallback=phrase)
        if len(taiwan_exercise_candidates) >= 3:
            exercise_location_label = _military_best_air_location_label(taiwan_exercise_candidates)
            if exercise_location_label:
                phrase = f"{exercise_location_label}军事演习{qualifier}"
                return polish_cn_title(phrase, fallback=phrase)

    location_label = _military_best_location_axis_label(entity_counts)
    location_low_signal_candidates = [candidate for candidate in low_signal_candidates if location_label and location_label in candidate]
    repeated_location_low_signal = len(location_low_signal_candidates) >= 3
    repeated_hardware_probe = sum(
        1 for candidate in location_low_signal_candidates
        if any(term in candidate for term in ("军舰", "驱逐舰", "舰艇", "军机", "战机"))
    ) >= 2
    if location_label and repeated_location_low_signal and (repeated_low_signal or repeated_hardware_probe):
        phrase = f"{location_label}{MILITARY_MIXED_AXIS_SUFFIX_STABLE}"
        return polish_cn_title(phrase, fallback=phrase)

    best = max(
        low_signal_candidates,
        key=lambda candidate: _military_low_signal_candidate_score(candidate, entity_counts, low_signal_counts),
    )
    best_score = _military_low_signal_candidate_score(best, entity_counts, low_signal_counts)
    if best_score >= 42 and len(low_signal_candidates) >= 3 and (repeated_location or repeated_low_signal):
        return polish_cn_title(best, fallback=best)
    return fallback


def recover_military_cn_title(materials: list[str], fallback: str = "") -> str:
    candidates = _military_material_cn_candidates(materials)
    if not candidates:
        return fallback

    entity_counts = _military_consensus_counts(candidates, MILITARY_CN_ENTITY_TERMS)
    action_counts = _military_consensus_counts(candidates, MILITARY_CN_ACTION_TERMS)
    qualifier_counts = _military_consensus_counts(candidates, MILITARY_CN_QUALIFIER_TERMS)

    strong_candidates = [
        candidate for candidate in candidates
        if _find_cn_terms_in_order(candidate, MILITARY_CN_ACTION_TERMS)
        and not _is_dirty_military_cn_candidate(candidate)
        and not looks_like_low_quality_title_candidate(candidate, summary=candidate)
    ]
    attack_led_candidates = [candidate for candidate in strong_candidates if _military_attack_components(candidate).get("subject")]
    if attack_led_candidates:
        strong_candidates = attack_led_candidates
    attack_pair_counts = _military_attack_pair_counts(strong_candidates or candidates)
    if strong_candidates:
        best = max(strong_candidates, key=lambda candidate: _military_candidate_score(candidate, entity_counts, action_counts, attack_pair_counts))
        best_score = _military_candidate_score(best, entity_counts, action_counts, attack_pair_counts)
        mixed_axis_title = _recover_mixed_attack_axis_cn_title(
            strong_candidates or candidates,
            entity_counts,
            action_counts,
            qualifier_counts,
            support_candidates=candidates,
        )
        attack_parts = _military_attack_components(best)
        if attack_parts:
            subject = attack_parts.get("subject") or ""
            target = attack_parts.get("target") or ""
            action = attack_parts.get("action") or ""
            qualifier = attack_parts.get("qualifier") or ""
            if subject:
                consensus_target = _military_consensus_attack_target(
                    strong_candidates or candidates,
                    subject=subject,
                    action=action,
                    preferred_target=target,
                )
                if not consensus_target:
                    consensus_target = _military_consensus_attack_target(
                        candidates,
                        subject=subject,
                        action=action,
                        preferred_target=target,
                    )
                confident_target = target if target and (
                    attack_pair_counts.get((subject, target, action), 0) >= 2
                    or consensus_target == target
                ) else ""
                if not confident_target and not target and consensus_target:
                    confident_target = consensus_target
                canonical_best = _assemble_military_attack_phrase(
                    subject=subject,
                    target=confident_target,
                    action=action,
                    qualifier=qualifier,
                )
                if canonical_best and confident_target and (attack_parts.get("locations") or attack_parts.get("extra_entities")):
                    return canonical_best
                if canonical_best and confident_target:
                    return canonical_best
                if mixed_axis_title and not confident_target:
                    return mixed_axis_title
                subject_action_supported = _military_has_subject_action_only_candidate(strong_candidates or candidates, subject, action)
                if target and not confident_target:
                    canonical_best = _assemble_military_attack_phrase(
                        subject=subject,
                        target="",
                        action=action,
                        qualifier=qualifier,
                    )
                if canonical_best and not confident_target and subject and not subject_action_supported:
                    canonical_best = ""
                if canonical_best and raw_title_quality_score(canonical_best, canonical_best) >= raw_title_quality_score(best, best) - 6 and best_score >= 40:
                    return canonical_best
        elif mixed_axis_title and _military_extract_roles(best)[0] and not _military_extract_roles(best)[1]:
            return mixed_axis_title
        elif best_score >= 40:
            return polish_cn_title(best, fallback=fallback or best)

    low_signal_title = _recover_low_signal_military_cn_title(candidates, entity_counts, fallback="")
    if low_signal_title:
        return low_signal_title

    ordered_entities: list[str] = []
    ordered_subjects: list[str] = []
    ordered_targets: list[str] = []
    subject_votes: dict[str, int] = {}
    target_votes: dict[str, int] = {}
    entity_only_subject_votes: dict[str, int] = {}
    for candidate in candidates:
        candidate_score = max(1, _military_candidate_score(candidate, entity_counts, action_counts, attack_pair_counts))
        action_hits = _find_cn_terms_in_order(candidate, MILITARY_CN_ACTION_TERMS)
        subject_hint, target_hint = _military_extract_roles(candidate)
        if subject_hint and subject_hint not in MILITARY_PERSON_TERMS and subject_hint not in ordered_subjects:
            ordered_subjects.append(subject_hint)
        if target_hint and target_hint not in MILITARY_PERSON_TERMS and target_hint not in ordered_targets:
            ordered_targets.append(target_hint)
        attack_parts = _military_attack_components(candidate)
        if attack_parts:
            subject_vote = attack_parts.get("subject") or ""
            target_vote = attack_parts.get("target") or ""
            if subject_vote and subject_vote not in MILITARY_PERSON_TERMS:
                subject_votes[subject_vote] = subject_votes.get(subject_vote, 0) + candidate_score + 6
            if target_vote and target_vote not in MILITARY_PERSON_TERMS:
                target_votes[target_vote] = target_votes.get(target_vote, 0) + candidate_score + 8
        elif not action_hits:
            entity_hint = _military_pick_role_surface(candidate)
            if (
                entity_hint
                and entity_hint not in MILITARY_PERSON_TERMS
                and entity_hint not in MILITARY_CN_LOCATION_TERMS
                and (entity_counts.get(entity_hint, 0) >= 2 or entity_hint in subject_votes or entity_hint in ordered_subjects)
            ):
                entity_only_subject_votes[entity_hint] = entity_only_subject_votes.get(entity_hint, 0) + max(6, min(18, candidate_score + 12))
        for term in _find_cn_terms_in_order(candidate, MILITARY_CN_ENTITY_TERMS):
            if term in MILITARY_PERSON_TERMS or term in MILITARY_CN_LOCATION_TERMS or term in ordered_entities:
                continue
            ordered_entities.append(term)

    action = ""
    for term in MILITARY_CN_ACTION_TERMS:
        if action_counts.get(term, 0) >= 1:
            action = term
            break
    if not action:
        return fallback

    qualifier = ""
    if qualifier_counts.get("新一轮", 0) >= 1:
        qualifier = "新一轮"
    elif qualifier_counts.get("持续", 0) >= 1 or qualifier_counts.get("继续", 0) >= 1:
        qualifier = "持续"

    target = max(target_votes, key=target_votes.get) if target_votes else (ordered_targets[0] if ordered_targets else "")

    combined_subject_votes = dict(subject_votes)
    for term, score in entity_only_subject_votes.items():
        combined_subject_votes[term] = combined_subject_votes.get(term, 0) + score

    if combined_subject_votes:
        subject = max((term for term in combined_subject_votes if term != target), key=lambda term: combined_subject_votes[term], default="")
    else:
        subject = next((term for term in ordered_subjects if term != target), "")
    if not subject:
        subject = next((term for term in ordered_entities if term != target), "")

    if subject and action in MILITARY_ATTACK_ACTION_TERMS:
        consensus_target = _military_consensus_attack_target(candidates, subject=subject, action=action, preferred_target=target)
        target = consensus_target or ""

    if action == "军事飞行":
        if any(term in candidate for candidate in candidates for term in ("台海周边", "台海", "台湾")):
            phrase = "台海周边军事飞行持续" if qualifier == "持续" else "台海周边军事飞行"
            return polish_cn_title(phrase, fallback=phrase)
        if not subject and ordered_entities:
            subject = ordered_entities[0]
        if subject:
            phrase = f"{subject}军事飞行" + ("持续" if qualifier == "持续" else "")
            return polish_cn_title(phrase, fallback=phrase)

    if not subject and action in MILITARY_ATTACK_ACTION_TERMS and len(ordered_entities) >= 2:
        subject = ordered_entities[0]
        if not target:
            target = next((term for term in ordered_entities[1:] if term != subject), "")
    if target == subject:
        target = ""

    if action in MILITARY_ATTACK_ACTION_TERMS:
        subject_action_supported = _military_has_subject_action_only_candidate(candidates, subject, action)
        if subject and not target and not subject_action_supported:
            return fallback
        canonical = _assemble_military_attack_phrase(subject=subject, target=target, action=action, qualifier=qualifier)
        if canonical and (subject or target):
            return canonical
        return fallback

    if not subject and ordered_entities:
        subject = ordered_entities[0]
    if subject:
        phrase = f"{subject}{qualifier}{action}" if qualifier and qualifier != "持续" else f"{subject}{action}" + ("持续" if qualifier == "持续" else "")
        return polish_cn_title(phrase, fallback=phrase)

    return fallback


def semantic_overlap(units_a: list[str], units_b: list[str]) -> float:
    set_a = set(units_a)
    set_b = set(units_b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / max(len(set_a), len(set_b))


def _detect_cn_title_event_noun(text: str) -> str:
    ordered = _find_cn_terms_in_order(text, CN_TITLE_EVENT_NOUNS)
    return ordered[0] if ordered else ""


def _detect_cn_title_topic_label(text: str) -> str:
    for term_groups, label in CN_TITLE_TOPIC_REWRITE_RULES:
        if any(all(term in text for term in group) for group in term_groups):
            return label
    return ""


def is_actor_stacked_cn_title(text: str | None) -> bool:
    clean = _compress_cn_actor_pairs(_normalize_cn_title_surface(text))
    if not clean:
        return False
    event_noun = _detect_cn_title_event_noun(clean)
    if not event_noun:
        return False
    entity_hits = _find_cn_terms_in_order(clean, CN_TITLE_ENTITY_TERMS)
    if len(entity_hits) < 3:
        return False
    if any(term in clean for term in CN_TITLE_STACKED_GUARD_TERMS):
        return False
    dense_chars = sum(len(term) for term in entity_hits) + len(event_noun)
    return len(clean) <= 14 or dense_chars >= max(8, int(len(clean) * 0.75))


def _rewrite_actor_stacked_cn_title(text: str) -> str:
    out = _compress_cn_actor_pairs(text)
    if not is_actor_stacked_cn_title(out):
        return out

    event_noun = _detect_cn_title_event_noun(out)
    entity_hits = _find_cn_terms_in_order(out, CN_TITLE_ENTITY_TERMS)
    topic_label = _detect_cn_title_topic_label(out)
    topic_terms = {"美中", "中美", "美国", "中国", "俄罗斯", "乌克兰", "以色列", "伊朗", "台湾"}
    location_terms = [term for term in entity_hits if term in CN_TITLE_LOCATION_TERMS]
    lead_terms = [term for term in entity_hits if term not in topic_terms and term not in location_terms]
    location = location_terms[0] if location_terms else ""
    base = ""

    if event_noun == "峰会":
        if "北约" in entity_hits:
            base = "北约峰会"
            if "特朗普" in entity_hits and out.find("特朗普") < out.find("北约"):
                base = "特朗普北约峰会"
        elif "美中" in out or "中美" in out or ("美国" in out and "中国" in out):
            base = "美中峰会"
        elif lead_terms:
            base = "".join(lead_terms[:2]) + event_noun
    elif event_noun in {"贸易谈判", "贸易会谈", "会谈", "谈判", "磋商"}:
        if "美中" in out or "中美" in out or ("美国" in out and "中国" in out):
            base = f"{location}美中{event_noun}" if location else f"美中{event_noun}"
        else:
            base_terms = ([location] if location else []) + lead_terms[:2]
            base = "".join(base_terms) + event_noun if base_terms else event_noun
    elif lead_terms:
        base = "".join(lead_terms[:2]) + event_noun

    if base:
        if topic_label and topic_label not in base and event_noun in {"峰会", "贸易谈判", "贸易会谈", "会谈", "谈判", "磋商"}:
            return f"{base}聚焦{topic_label}"
        return base
    return out


def _dedupe_cn_title_fragments(fragments: list[str]) -> list[str]:
    kept: list[str] = []
    for fragment in fragments:
        frag = fragment.strip(CN_TITLE_PUNCT_STRIP)
        if not frag:
            continue
        if any(frag == prev or (len(frag) <= 4 and frag in prev) for prev in kept):
            continue
        kept = [prev for prev in kept if not (len(prev) <= 4 and prev in frag)]
        kept.append(frag)
    return kept


def _rewrite_cn_title_patterns(text: str) -> str:
    out = _compress_cn_actor_pairs(text)
    out = re.sub(r"^(美国|中国|欧盟|英国|法国|德国)(特朗普|拜登|泽连斯基|普京|北约)", r"\2", out)
    if "对俄制裁" in out and "匈牙利选举" in out:
        sanction = "欧盟对俄制裁" if "欧盟" in out else "对俄制裁"
        return f"匈牙利选举中的{sanction}争议"
    out = re.sub(r"为[.…·]{0,4}铺路(?:特朗普)?，?峰会", "为峰会铺路", out)
    out = re.sub(r"为[.…·]{0,4}铺路习近平，?峰会", "为峰会铺路", out)
    out = re.sub(r"为[.…·]{0,4}铺路", "为后续议程铺路", out)
    out = re.sub(r"([\u4e00-\u9fff]{4,24})在……之后$", lambda m: m.group(1) if _contains_cn_title_action(m.group(1)) else m.group(0), out)
    out = re.sub(r"^([\u4e00-\u9fff]{2,8})(?:称|表示|宣布|宣称|证实|披露)(?=对[\u4e00-\u9fff]{2,8}(?:发动)?(?:新一轮|持续|继续|再度|再次|升级)?(?:打击|袭击|空袭|攻击|反击|行动)(?:持续|继续)?)", r"\1", out)
    out = re.sub(r"^([\u4e00-\u9fff]{2,8})(?:称|表示|宣布|宣称|证实|披露)(?=(?:发动)?(?:新一轮|持续|继续|再度|再次|升级)?(?:打击|袭击|空袭|攻击|反击|行动)(?:持续|继续)?)", r"\1", out)

    def _swap_trade_location(match: re.Match[str]) -> str:
        prefix = (match.group("prefix") or "").strip()
        topic = match.group("topic")
        location = match.group("location")
        return f"{location}{_compress_cn_actor_pairs(prefix)}{topic}开启"

    out = CN_TITLE_TRADE_EVENT_RE.sub(_swap_trade_location, out)
    out = re.sub(r"(巴黎|北京|伦敦|布鲁塞尔|日内瓦|华盛顿|莫斯科|东京|首尔)([\u4e00-\u9fff]{0,8}?)(贸易谈判|贸易会谈|会谈|谈判|磋商)开启，?为(峰会|后续议程)铺路", r"\1\2\3为\4铺路", out)
    out = re.sub(r"([\u4e00-\u9fff]{2,18})(贸易谈判|贸易会谈|会谈|谈判|磋商)开启，?为(峰会|后续议程)铺路", r"\1\2为\3铺路", out)
    out = re.sub(r"(美中|中国|美国)?(巴黎|北京|伦敦|布鲁塞尔|日内瓦|华盛顿|莫斯科|东京|首尔)(贸易谈判|贸易会谈|会谈|谈判|磋商)(?:特朗普|习近平)?，?峰会", r"\2\1\3聚焦峰会", out)
    out = re.sub(r"(美中|中国|美国)?(贸易谈判|贸易会谈|会谈|谈判|磋商)(巴黎|北京|伦敦|布鲁塞尔|日内瓦|华盛顿|莫斯科|东京|首尔)(?:特朗普|习近平)?，?峰会", r"\3\1\2聚焦峰会", out)
    def _rewrite_military_targeted_strike(match: re.Match[str]) -> str:
        subject = match.group(1)
        qualifier = match.group(2) or ""
        action = match.group(3)
        target = (match.group(4) or "").lstrip("对向")
        return f"{subject}对{target}发动{qualifier}{action}" if target else f"{subject}发动{qualifier}{action}"

    out = re.sub(r"^([\u4e00-\u9fff]{2,8})发动(新一轮)?(打击|袭击|空袭|攻击|反击|行动)(对?[\u4e00-\u9fff]{2,8})$", _rewrite_military_targeted_strike, out)
    out = re.sub(r"^([\u4e00-\u9fff]{2,8})(新一轮)?(打击|袭击|空袭|攻击|反击|行动)对([\u4e00-\u9fff]{2,8})$", _rewrite_military_targeted_strike, out)
    out = re.sub(r"^(台湾|台海)(军事飞行)(持续)?$", lambda m: f"台海周边{m.group(2)}" + (m.group(3) or ""), out)
    return out


def _collapse_cn_title_fragments(fragments: list[str]) -> str:
    if not fragments:
        return ""
    if len(fragments) == 1:
        return fragments[0]
    action_count = sum(1 for fragment in fragments if _contains_cn_title_action(fragment))
    if len(fragments) >= 3 and _contains_cn_title_action(fragments[-1]):
        prefix = fragments[:-1]
        if len(prefix) >= 2 and prefix[0] in CN_TITLE_GENERIC_PREFIXES and len(prefix[1]) >= 4:
            prefix = prefix[1:]
        if prefix and all(len(fragment) <= 8 for fragment in prefix):
            return "".join(prefix) + fragments[-1]
    if action_count <= 1 and all(len(fragment) <= 8 for fragment in fragments):
        return "".join(fragments)
    if len(fragments) == 2:
        left, right = fragments
        if _contains_cn_title_action(left) and not _contains_cn_title_action(right):
            return right + left
        if not _contains_cn_title_action(left) and _contains_cn_title_action(right) and len(left) <= 8:
            return left + right
    return "，".join(fragments)


def polish_cn_title(text: str | None, fallback: str = "相关事件出现新进展") -> str:
    out = _normalize_cn_title_surface(text)
    if not out:
        return fallback
    out = _rewrite_cn_title_patterns(out)
    fragments = [fragment.strip(CN_TITLE_PUNCT_STRIP) for fragment in CN_TITLE_SPLIT_RE.split(out) if fragment.strip(CN_TITLE_PUNCT_STRIP)]
    fragments = _dedupe_cn_title_fragments(fragments)
    out = _collapse_cn_title_fragments(fragments)
    out = _rewrite_cn_title_patterns(out)
    out = _rewrite_actor_stacked_cn_title(out)
    out = _compress_cn_actor_pairs(out)
    out = re.sub(r"，+", "，", out)
    out = re.sub(r"。+", "。", out)
    out = out.strip(CN_TITLE_PUNCT_STRIP)
    return out or fallback


@lru_cache(maxsize=512)
def translate_text_base(text: str | None, fallback: str = "相关事件出现新进展") -> str:
    if not text:
        return fallback
    raw = html.unescape(text).strip()
    if not raw:
        return fallback
    if re.search(r"[\u4e00-\u9fff]", raw):
        return raw

    query = SOURCE_SUFFIX_RE.sub("", raw).strip()
    if not query:
        return fallback

    cache = _ensure_translation_cache_loaded()
    cache_key = _translation_cache_key(query, fallback)
    cached = cache.get(cache_key)
    if cached:
        return cached

    translated = ""
    if _translation_budget_allows_remote():
        url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode({"q": query[:280], "langpair": "en|zh-CN"})
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=float(_TRANSLATION_SETTINGS["remote_timeout"])) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            _TRANSLATION_SETTINGS["remote_calls"] += 1
            translated = ((payload.get("responseData") or {}).get("translatedText") or "").strip()
        except Exception:
            translated = ""

    if not re.search(r"[\u4e00-\u9fff]", translated):
        translated = _normalize_translated_text(query or raw, fallback=fallback)

    cache[cache_key] = translated
    _save_translation_cache()
    return translated


def chineseize_text(text: str | None, fallback: str = "相关事件出现新进展") -> str:
    base = translate_text_base(text, fallback=fallback)
    return _normalize_translated_text(base, fallback=fallback)


def chineseize_title(text: str | None, source: str | None = None, fallback: str = "相关事件出现新进展") -> str:
    clean = clean_title_candidate(text, source=source)
    if not clean:
        return fallback
    base = translate_text_base(clean, fallback=fallback)
    normalized = _normalize_translated_text(base, fallback=fallback)
    return polish_cn_title(normalized, fallback=fallback)


def parse_topics_arg(raw: str | None) -> tuple[str, ...]:
    if raw is None:
        return DEFAULT_TOPICS

    topics = []
    seen = set()
    for part in raw.split(","):
        topic = part.strip().lower()
        if not topic:
            continue
        if topic not in SUPPORTED_TOPICS:
            raise ValueError(
                f"unsupported topic: {topic}. supported topics: {', '.join(SUPPORTED_TOPICS)}"
            )
        if topic not in seen:
            seen.add(topic)
            topics.append(topic)
    if not topics:
        raise ValueError("--topics must include at least one supported topic")
    return tuple(topics)


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_pub_date(text: str | None) -> int | None:
    if not text:
        return None
    try:
        return int(parsedate_to_datetime(text).timestamp())
    except Exception:
        return None


def clean_html(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<script.*?</script>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def item_link(item: ET.Element) -> str:
    for tag in ["link", "{http://www.w3.org/2005/Atom}link"]:
        node = item.find(tag)
        if node is None:
            continue
        href = node.attrib.get("href") if node.attrib else None
        if href:
            return href.strip()
        if node.text:
            return node.text.strip()
    return ""


def item_source(item: ET.Element, link: str) -> str:
    source = (item.findtext("source") or "").strip()
    if source:
        return source
    host = domain(link)
    if host == "news.google.com":
        return "Google News"
    return host


def domain(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return ""


def title_norm(title: str) -> str:
    title = re.split(r"\s[-–—|:]\s", title, maxsplit=1)[0]
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", title.lower())).strip()


def normalize_token(token: str) -> str:
    t = token.lower()
    if len(t) > 5 and t.endswith("ing"):
        t = t[:-3]
    elif len(t) > 4 and t.endswith("ed"):
        t = t[:-2]
    elif len(t) > 4 and t.endswith("es"):
        t = t[:-2]
    elif len(t) > 3 and t.endswith("s"):
        t = t[:-1]
    return t


NORMALIZED_SIGNATURE_PRIORITY_TERMS = {normalize_token(term) for term in SIGNATURE_PRIORITY_TERMS} | set(SIGNATURE_PRIORITY_TERMS)
EVENT_AXIS_TOKEN_TERMS = NORMALIZED_SIGNATURE_PRIORITY_TERMS | {normalize_token(term) for term in EVENT_TERMS} | {
    "trade", "talk", "summit", "tariff", "sanction", "ceasefire", "border", "election", "vote", "missile",
    "package", "approv", "approval", "warning", "warn", "deploy", "deployment", "flight", "drone", "navy",
    "strike", "attack", "talks", "visit", "protest", "speech", "deal", "accord", "plan", "package", "standoff",
    "negotiation", "resume", "restart", "halt", "delay",
}
EVENT_AXIS_EXCLUDED_UNITS = {
    "us", "uk", "eu", "china", "russia", "ukraine", "taiwan", "israel", "iran", "gaza", "nato", "un",
    "trump", "xi", "biden", "putin", "pari", "paris", "beijing", "london", "brussels", "geneva", "washington",
    "moscow", "tokyo", "seoul",
} | set(CN_TITLE_ENTITY_TERMS) | set(CN_TITLE_LOCATION_TERMS)
WEAK_SHARED_AXIS_TERMS = {"summit", "峰会", "election", "选举", "vote", "投票", "politics", "军事", "政治"}
MIN_CLUSTER_MEMBERSHIP_SCORE = 18
EVENT_TOP_DIVERSITY_DUPLICATE_THRESHOLD = 36
EVENT_TOP_DIVERSITY_DUPLICATE_PENALTY = 40
EVENT_DUPLICATE_GENERIC_UNITS = {
    "新一轮", "持续", "继续", "再次", "再度", "升级", "周末", "最新", "更多", "相关进展", "进展", "第三天", "第二天",
    "new", "wave", "continue", "continued", "continues", "continuing", "third", "second", "fourth",
    "day", "weekend", "latest", "again", "response", "retaliation", "retaliatory", "more",
    "israel", "israeli", "iran", "attack", "strik", "acros", "launch",
}


def tokenize_title(title: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", title.lower())
    return [normalize_token(t) for t in tokens if len(t) >= 2 and t not in STOP_WORDS]


def title_signature(title: str) -> str:
    tokens = tokenize_title(title)
    if not tokens:
        return title_norm(title)
    head = tokens[:8]
    uniq = []
    seen = set()
    for token in head:
        if token not in seen:
            uniq.append(token)
            seen.add(token)
    return "|".join(uniq)


def event_signature_tokens(title: str, summary: str = "") -> list[str]:
    title_tokens = tokenize_title(title_norm(title))
    summary_tokens = tokenize_title(summary)
    priority = [t for t in title_tokens if t in NORMALIZED_SIGNATURE_PRIORITY_TERMS]
    salient = [t for t in title_tokens if t not in GENERIC_EVENT_WORDS]
    support = [t for t in summary_tokens if t in NORMALIZED_SIGNATURE_PRIORITY_TERMS and t not in priority]

    ordered: list[str] = []
    for group, _limit in ((priority, 3), (salient, 4), (support, 2)):
        for token in group:
            if token not in ordered:
                ordered.append(token)
            if len(ordered) >= 9:
                break
        if len(ordered) >= 7:
            break
    return ordered[:7]


def signature_overlap(tokens_a: list[str], tokens_b: list[str]) -> float:
    set_a = set(tokens_a)
    set_b = set(tokens_b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / max(len(set_a), len(set_b))


def item_title_semantic_units(item: dict[str, Any]) -> list[str]:
    cached = item.get("title_semantic_units")
    if cached is not None:
        return cached
    source = item.get("source") or item.get("source_domain")
    item["title_semantic_units"] = semantic_units_for_text(item.get("title"), source=source)
    return item["title_semantic_units"]


def item_summary_semantic_units(item: dict[str, Any]) -> list[str]:
    cached = item.get("summary_semantic_units")
    if cached is not None:
        return cached
    source = item.get("source") or item.get("source_domain")
    item["summary_semantic_units"] = summary_semantic_units(item.get("summary") or "", source=source)
    return item["summary_semantic_units"]


def title_summary_coherence_score(item: dict[str, Any]) -> float:
    title_units = item_title_semantic_units(item)
    summary_units = item_summary_semantic_units(item)
    if not title_units or not summary_units:
        return 0.0
    return semantic_overlap(title_units, summary_units)


def event_axis_units_for_item(item: dict[str, Any]) -> list[str]:
    cached = item.get("event_axis_units")
    if cached is not None:
        return cached

    ordered: list[str] = []

    def _push(unit: str) -> None:
        if not unit or unit in ordered or unit in EVENT_AXIS_EXCLUDED_UNITS or unit in CN_GENERIC_SEMANTIC_TERMS:
            return
        ordered.append(unit)

    tokens = item.get("event_signature_tokens") or event_signature_tokens(item.get("title") or "", item.get("summary") or "")
    token_set = set(tokens)
    for token in tokens:
        if token in EVENT_AXIS_TOKEN_TERMS and token not in EVENT_AXIS_EXCLUDED_UNITS:
            _push(token)

    if {"trade", "talk"} <= token_set or {"trade", "summit"} <= token_set:
        _push("贸易谈判")
    if "summit" in token_set:
        _push("峰会")
    if "flight" in token_set and ("taiwan" in token_set or "china" in token_set):
        _push("军事飞行")
    if "sanction" in token_set and ("russia" in token_set or "eu" in token_set):
        _push("对俄制裁")
    if "missile" in token_set and "taiwan" in token_set:
        _push("导弹方案")

    for unit in item_title_semantic_units(item) + item_summary_semantic_units(item):
        if unit in EVENT_AXIS_EXCLUDED_UNITS or unit in CN_GENERIC_SEMANTIC_TERMS:
            continue
        if unit in CN_TITLE_ACTION_TERMS or unit in CN_TITLE_EVENT_NOUNS or unit in CN_SEMANTIC_PRIORITY_TERMS or unit in EVENT_AXIS_TOKEN_TERMS or candidate_has_event_signal(unit):
            _push(unit)
        if len(ordered) >= 10:
            break

    item["event_axis_units"] = ordered[:10]
    return item["event_axis_units"]


def cluster_coherence_units_for_item(item: dict[str, Any]) -> list[str]:
    cached = item.get("cluster_coherence_units")
    if cached is not None:
        return cached

    ordered: list[str] = []
    for unit in event_axis_units_for_item(item) + item_semantic_units(item):
        if unit in ordered or unit in EVENT_AXIS_EXCLUDED_UNITS or unit in CN_GENERIC_SEMANTIC_TERMS:
            continue
        if unit in EVENT_AXIS_TOKEN_TERMS or unit in SEMANTIC_PRIORITY_TERMS or candidate_has_event_signal(unit):
            ordered.append(unit)
        if len(ordered) >= 10:
            break

    item["cluster_coherence_units"] = ordered[:10]
    return item["cluster_coherence_units"]


def cluster_signature_counts(cluster_items: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in cluster_items:
        for token in dict.fromkeys(item.get("event_signature_tokens") or []):
            counts[token] = counts.get(token, 0) + 1
    return counts


def cluster_event_axis_consensus_counts(cluster_items: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in cluster_items:
        for unit in dict.fromkeys(event_axis_units_for_item(item)):
            counts[unit] = counts.get(unit, 0) + 1
    return counts


def cluster_coherence_semantic_counts(cluster_items: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in cluster_items:
        for unit in dict.fromkeys(cluster_coherence_units_for_item(item)):
            counts[unit] = counts.get(unit, 0) + 1
    return counts


def cluster_pair_match_score(item: dict[str, Any], other: dict[str, Any]) -> int:
    item_tokens = item.get("event_signature_tokens") or []
    other_tokens = other.get("event_signature_tokens") or []
    item_semantic = cluster_coherence_units_for_item(item)
    other_semantic = cluster_coherence_units_for_item(other)
    item_axis = event_axis_units_for_item(item)
    other_axis = event_axis_units_for_item(other)

    sig_overlap = signature_overlap(item_tokens, other_tokens)
    semantic_score = semantic_overlap(item_semantic, other_semantic)
    axis_overlap = semantic_overlap(item_axis, other_axis)
    shared_axis = set(item_axis) & set(other_axis)
    shared_priority = (set(item_semantic) & set(other_semantic)) & (SEMANTIC_PRIORITY_TERMS | set(CN_TITLE_ACTION_TERMS) | set(CN_TITLE_EVENT_NOUNS))
    shared_priority_tokens = (set(item_tokens) & set(other_tokens)) & NORMALIZED_SIGNATURE_PRIORITY_TERMS

    score = int(round(sig_overlap * 12 + semantic_score * 20 + axis_overlap * 32))
    score += min(10, len(shared_axis) * 4)
    score += min(8, len(shared_priority) * 3)
    score += min(6, len(shared_priority_tokens) * 2)
    if sig_overlap >= 0.75:
        score += 10
    if axis_overlap >= 0.50:
        score += 8
    elif axis_overlap >= 0.34:
        score += 4
    elif item_axis and other_axis:
        score -= 10
    if len(shared_axis) == 1 and next(iter(shared_axis)) in WEAK_SHARED_AXIS_TERMS and axis_overlap < 0.34:
        score -= 6
    if shared_axis and shared_axis <= WEAK_SHARED_AXIS_TERMS:
        item_distinct_axis = set(item_axis) - shared_axis
        other_distinct_axis = set(other_axis) - shared_axis
        if len(item_distinct_axis) >= 2 and len(other_distinct_axis) >= 2:
            score -= 12
    coherence = title_summary_coherence_score(item)
    if coherence >= 0.30:
        score += 2
    elif item_summary_semantic_units(item) and coherence < 0.12:
        score -= 2
    return score


def cluster_membership_score(item: dict[str, Any], cluster_items: list[dict[str, Any]]) -> int:
    if not cluster_items:
        return -10**9

    best_pair = max(cluster_pair_match_score(item, other) for other in cluster_items)
    signature_counts = cluster_signature_counts(cluster_items)
    semantic_counts = cluster_coherence_semantic_counts(cluster_items)
    axis_counts = cluster_event_axis_consensus_counts(cluster_items)
    item_tokens = list(dict.fromkeys(item.get("event_signature_tokens") or []))
    item_semantic = list(dict.fromkeys(cluster_coherence_units_for_item(item)))
    item_axis = list(dict.fromkeys(event_axis_units_for_item(item)))

    signature_consensus = 0
    for token in item_tokens:
        repeats = max(0, signature_counts.get(token, 0) - 1)
        if repeats <= 0:
            continue
        signature_consensus += min(2, repeats) * (3 if token in NORMALIZED_SIGNATURE_PRIORITY_TERMS else 2)

    semantic_consensus = 0
    for unit in item_semantic:
        repeats = max(0, semantic_counts.get(unit, 0) - 1)
        if repeats <= 0:
            continue
        semantic_consensus += min(2, repeats) * (4 if unit in SEMANTIC_PRIORITY_TERMS else 2)

    axis_consensus = 0
    for unit in item_axis:
        repeats = max(0, axis_counts.get(unit, 0) - 1)
        if repeats <= 0:
            continue
        axis_consensus += min(2, repeats) * (5 if unit in CN_TITLE_ACTION_TERMS or unit in CN_TITLE_EVENT_NOUNS or unit in EVENT_AXIS_TOKEN_TERMS else 3)

    score = best_pair + min(10, signature_consensus) + min(14, semantic_consensus) + min(18, axis_consensus)
    if len(cluster_items) >= 2:
        stable_axis = {unit for unit, count in axis_counts.items() if count >= 2}
        shared_stable_axis = set(item_axis) & stable_axis
        if stable_axis and not shared_stable_axis:
            score -= 14
        elif len(shared_stable_axis) >= 2:
            score += 6

        stable_semantic = {unit for unit, count in semantic_counts.items() if count >= 2 and unit in SEMANTIC_PRIORITY_TERMS}
        shared_stable_semantic = set(item_semantic) & stable_semantic
        if stable_semantic and not shared_stable_semantic:
            score -= 8
        elif len(shared_stable_semantic) >= 2:
            score += 4

    return score


def cluster_match(tokens_a: list[str], tokens_b: list[str]) -> bool:
    overlap = signature_overlap(tokens_a, tokens_b)
    if overlap >= 0.75:
        return True
    priority_overlap = len((set(tokens_a) & set(tokens_b)) & NORMALIZED_SIGNATURE_PRIORITY_TERMS)
    common = len(set(tokens_a) & set(tokens_b))
    return priority_overlap >= 2 or (priority_overlap >= 1 and common >= 3)


def _count_phrase_hits(text: str, phrases: tuple[str, ...] | list[str] | set[str]) -> int:
    clean = (text or "").lower()
    return sum(1 for phrase in phrases if phrase and phrase in clean)


def military_axis_profile(title: str | None, summary: str = "") -> dict[str, int | bool]:
    title_text = clean_title_candidate(title) or clean_html(title or "")
    summary_text = clean_html(summary or "")
    title_low = title_text.lower()
    hay = f"{title_text} {summary_text}".lower().strip()

    title_action_hits_en = _count_phrase_hits(title_low, MILITARY_AXIS_ACTION_TERMS_EN)
    title_force_hits_en = _count_phrase_hits(title_low, MILITARY_AXIS_FORCE_TERMS_EN)
    title_hardware_hits_en = _count_phrase_hits(title_low, MILITARY_AXIS_HARDWARE_TERMS_EN)
    text_action_hits_en = _count_phrase_hits(hay, MILITARY_AXIS_ACTION_TERMS_EN)
    text_force_hits_en = _count_phrase_hits(hay, MILITARY_AXIS_FORCE_TERMS_EN)
    title_cn_surface = semantic_cn_surface(title_text)
    summary_cn_surface = semantic_cn_surface(summary_text)
    combined_cn_surface = "，".join(part for part in (title_cn_surface, summary_cn_surface) if part)
    title_action_hits_cn = len(_find_cn_terms_in_order(title_cn_surface, MILITARY_AXIS_ACTION_TERMS_CN))
    title_force_hits_cn = len(_find_cn_terms_in_order(title_cn_surface, MILITARY_AXIS_FORCE_TERMS_CN))
    title_entity_hits_cn = len(_find_cn_terms_in_order(title_cn_surface, MILITARY_CN_ENTITY_TERMS))
    text_action_hits_cn = len(_find_cn_terms_in_order(combined_cn_surface, MILITARY_AXIS_ACTION_TERMS_CN))
    text_force_hits_cn = len(_find_cn_terms_in_order(combined_cn_surface, MILITARY_AXIS_FORCE_TERMS_CN))

    title_targeted = bool(MILITARY_AXIS_TARGETED_RE.search(title_low))
    text_targeted = bool(MILITARY_AXIS_TARGETED_RE.search(hay))
    title_hardware_policy = bool(MILITARY_AXIS_HARDWARE_POLICY_RE.search(title_low))
    text_hardware_policy = bool(MILITARY_AXIS_HARDWARE_POLICY_RE.search(hay))
    title_flight_signal = "military flight" in title_low or "military flights" in title_low or "军事飞行" in title_cn_surface
    text_flight_signal = "military flight" in hay or "military flights" in hay or "军事飞行" in combined_cn_surface

    raw_boost = 0
    raw_boost += min(4, title_action_hits_en * 2 + title_action_hits_cn * 2)
    raw_boost += min(2, title_force_hits_en + title_force_hits_cn)
    raw_boost += min(2, title_hardware_hits_en)
    if title_targeted:
        raw_boost += 2
    if text_targeted:
        raw_boost += 1
    if title_hardware_policy:
        raw_boost += 3
    elif text_hardware_policy:
        raw_boost += 2
    if title_flight_signal:
        raw_boost += 3
    elif text_flight_signal:
        raw_boost += 2
    if title_entity_hits_cn and title_action_hits_cn:
        raw_boost += min(2, title_entity_hits_cn)
    if text_action_hits_en >= 2 and text_force_hits_en >= 1:
        raw_boost += 1
    if text_action_hits_cn >= 1 and (text_force_hits_cn >= 1 or len(_find_cn_terms_in_order(combined_cn_surface, MILITARY_CN_ENTITY_TERMS)) >= 1):
        raw_boost += 1

    strong = any((
        title_hardware_policy,
        title_flight_signal,
        title_targeted,
        title_action_hits_cn >= 1 and title_entity_hits_cn >= 1,
        title_action_hits_en >= 1 and (title_force_hits_en >= 1 or title_hardware_hits_en >= 1),
        text_hardware_policy and (text_action_hits_en >= 1 or text_action_hits_cn >= 1 or text_flight_signal),
        text_flight_signal,
        raw_boost >= 6,
    ))
    boost = min(7, raw_boost)
    return {
        "boost": boost,
        "strong": strong,
        "title_action_hits_en": title_action_hits_en,
        "title_action_hits_cn": title_action_hits_cn,
        "title_force_hits_en": title_force_hits_en,
        "title_force_hits_cn": title_force_hits_cn,
        "title_hardware_hits_en": title_hardware_hits_en,
        "title_entity_hits_cn": title_entity_hits_cn,
        "text_action_hits_en": text_action_hits_en,
        "text_action_hits_cn": text_action_hits_cn,
    }


def has_strong_military_axis(title: str | None, summary: str = "") -> bool:
    profile = military_axis_profile(title, summary)
    return bool(profile.get("strong") or int(profile.get("boost") or 0) >= 8)


def classify_score(title: str, summary: str, active_topics: tuple[str, ...]) -> dict[str, int]:
    hay = f"{title} {summary}".lower()
    title_low = title.lower()
    out: dict[str, int] = {}
    for category in active_topics:
        keywords = CATEGORY_KEYWORDS[category]
        out[category] = sum(2 if kw in title_low else 1 for kw in keywords if kw in hay)

    military_profile = military_axis_profile(title, summary)
    military_boost = int(military_profile.get("boost") or 0)
    if "military" in out and military_boost > 0:
        out["military"] += military_boost
        if military_profile.get("strong") and "geopolitics" in out:
            diplomacy_hits = _count_phrase_hits(hay, GEOPOLITICS_DIPLOMACY_TERMS)
            drift_penalty = max(2, min(6, military_boost // 2))
            if diplomacy_hits <= 1:
                drift_penalty += 1
            out["geopolitics"] = max(0, out["geopolitics"] - drift_penalty)
    return out


def looks_like_bad_title(title: str) -> bool:
    low = title.lower()
    return any(re.search(pat, low) for pat in BAD_TITLE_PATTERNS)


def looks_like_section_page(url: str) -> bool:
    low = (url or "").lower()
    return any(hint in low for hint in SECTION_URL_HINTS)


def event_signal(title: str, summary: str) -> int:
    text = f"{title} {summary}".lower()
    score = 0
    score += sum(1 for term in EVENT_TERMS if term in text)
    if re.search(r"\b\d+\b", title):
        score += 1
    if re.search(r"\b(us|uk|china|russia|iran|israel|taiwan|nato|un|congress|senate|parliament)\b", text):
        score += 1
    return score


def quality_penalty(title: str, url: str, summary: str, source: str) -> int:
    penalty = 0
    if looks_like_bad_title(title):
        penalty += 18
    if looks_like_section_page(url):
        penalty += 20
    low_summary = summary.lower()
    low_source = (source or "").lower()
    if len(title.split()) <= 4:
        penalty += 6
    if "newsletter" in low_summary or "sign up" in low_summary:
        penalty += 8
    if domain(url) in LOW_SIGNAL_SOURCE_DOMAINS or low_source in LOW_SIGNAL_SOURCE_NAMES:
        penalty += 16
    if len(title) > 180:
        penalty += 8
    return penalty


def relevance_score(item: dict[str, Any], active_topics: tuple[str, ...]) -> tuple[str, int, dict[str, int]]:
    c = item["classify"]
    top_category = max(active_topics, key=lambda topic: c.get(topic, 0))
    feed_match_bonus = 5 if item["feed_category"] == top_category else 0
    event_bonus = min(16, item["event_signal"] * 4)
    raw = c.get(top_category, 0) * 7 + feed_match_bonus + event_bonus
    penalty = min(14, item["quality_penalty"] // 3)
    score = max(0, raw - penalty)
    detail = {
        "keyword_component": c.get(top_category, 0) * 6,
        "feed_match_bonus": feed_match_bonus,
        "event_bonus": event_bonus,
        "quality_drag": penalty,
    }
    return top_category, score, detail


def heat_score(item: dict[str, Any], now: int, cluster_size: int, cluster_source_count: int, feed_repeat_count: int) -> tuple[int, dict[str, int | float]]:
    if item.get("published_ts"):
        age_h = max(0.0, (now - item["published_ts"]) / 3600)
        recency = max(0, int(18 - min(age_h, 18)))
    else:
        age_h = None
        recency = 5

    repeat_bonus = min(12, max(0, cluster_size - 1) * 4)
    source_bonus = min(9, max(0, cluster_source_count - 1) * 3)
    feed_bonus = min(4, max(0, feed_repeat_count - 1) * 1)
    score = recency + repeat_bonus + source_bonus + feed_bonus
    detail = {
        "recency": recency,
        "cluster_items": cluster_size,
        "cluster_sources": cluster_source_count,
        "feed_repeats": feed_repeat_count,
        "age_hours": round(age_h, 1) if age_h is not None else -1,
    }
    return score, detail


def extract_meta(html_text: str, names: list[str]) -> str:
    for name in names:
        patterns = [
            rf'<meta[^>]+property=["\']{re.escape(name)}["\'][^>]+content=["\'](.*?)["\']',
            rf'<meta[^>]+name=["\']{re.escape(name)}["\'][^>]+content=["\'](.*?)["\']',
            rf'<meta[^>]+content=["\'](.*?)["\'][^>]+property=["\']{re.escape(name)}["\']',
            rf'<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']{re.escape(name)}["\']',
        ]
        for pat in patterns:
            m = re.search(pat, html_text, flags=re.I | re.S)
            if m:
                return clean_html(m.group(1))
    return ""


def extract_article_text(html_text: str) -> str:
    for pat in [
        r"<article[^>]*>(.*?)</article>",
        r'<main[^>]*>(.*?)</main>',
    ]:
        m = re.search(pat, html_text, flags=re.I | re.S)
        if m:
            text = clean_html(m.group(1))
            if len(text) >= 200:
                return text[:MAX_BODY_CHARS]

    blocks = re.findall(r"<p[^>]*>(.*?)</p>", html_text, flags=re.I | re.S)
    merged = clean_html(" ".join(blocks))
    if len(merged) >= 200:
        return merged[:MAX_BODY_CHARS]
    return ""


def fetch_content_material(item: dict[str, Any]) -> dict[str, Any] | None:
    url = item.get("url") or ""
    if not url:
        return None

    result: dict[str, Any] = {
        "fetched_from": url,
        "content_status": "skipped",
    }

    rss_summary = (item.get("summary") or "").strip()
    if rss_summary and domain(url) != "news.google.com":
        result["rss_summary"] = rss_summary[:400]
        result["content_status"] = "rss_summary_only"
        if len(rss_summary) >= 160 and not looks_like_section_page(url):
            return result

    try:
        html_text = fetch(url)
    except Exception as exc:
        result["content_status"] = f"fetch_failed: {exc}"
        return result

    meta_desc = extract_meta(html_text, ["og:description", "description", "twitter:description"])
    meta_title = extract_meta(html_text, ["og:title", "twitter:title"])
    canonical = extract_meta(html_text, ["og:url"])
    body = extract_article_text(html_text)

    if domain(url) == "news.google.com":
        result["content_status"] = "google_aggregator_fallback"
    else:
        result["content_status"] = "ok" if (meta_desc or body) else "thin_page"

    if canonical and domain(canonical) != "news.google.com":
        result["resolved_url"] = canonical
    if meta_title:
        result["page_title"] = meta_title[:300]
    if meta_desc:
        result["page_description"] = meta_desc[:400]
    if body:
        result["article_text"] = body
    return result


def build_clusters(valid: list[dict[str, Any]]) -> tuple[dict[int, list[dict[str, Any]]], dict[int, set[str]], dict[int, int]]:
    clusters: dict[int, list[dict[str, Any]]] = {}
    cluster_sources: dict[int, set[str]] = {}
    cluster_feed_counts: dict[int, int] = {}
    next_id = 1

    for item in valid:
        matched_cluster_id = None
        best_score = -10**9
        for cluster_id, members in clusters.items():
            score = cluster_membership_score(item, members)
            if score > best_score:
                best_score = score
                matched_cluster_id = cluster_id

        if matched_cluster_id is None or best_score < MIN_CLUSTER_MEMBERSHIP_SCORE:
            matched_cluster_id = next_id
            next_id += 1
            clusters[matched_cluster_id] = []
            cluster_sources[matched_cluster_id] = set()
            cluster_feed_counts[matched_cluster_id] = 0

        item["cluster_id"] = f"c{matched_cluster_id:03d}"
        clusters[matched_cluster_id].append(item)
        cluster_sources[matched_cluster_id].add(item["source"] or item["source_domain"] or "unknown")
        cluster_feed_counts[matched_cluster_id] += 1

    return clusters, cluster_sources, cluster_feed_counts


def item_sort_key(x: dict[str, Any]) -> tuple[Any, ...]:
    return (x["admitted"], x["rank_score"], x["heat_score"], x["relevance_score"], x.get("published_ts") or 0)


def event_sort_key(event: dict[str, Any]) -> tuple[Any, ...]:
    return (event["admitted"], event["rank_score"], event["heat_score"], event["relevance_score"], event.get("latest_published_ts") or 0)


def _unique_preserve_order(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out



def _is_meaningful_duplicate_detail(unit: str, axis_core_units: list[str]) -> bool:
    if not unit or unit in axis_core_units or unit in EVENT_DUPLICATE_GENERIC_UNITS:
        return False
    if axis_core_units and sum(1 for core in axis_core_units if core and core in unit) >= 2:
        return False
    if contains_cjk(unit):
        if any(term and contains_cjk(term) and term in unit for term in EVENT_DUPLICATE_GENERIC_UNITS):
            return False
        return 2 <= len(unit) <= 8
    token_count = len(unit.split())
    if token_count > 2:
        return False
    return len(unit) <= 18



def _event_selection_signature_from_materials(
    category: str,
    materials: list[str],
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cleaned_materials = _unique_preserve_order([
        clean_title_candidate(material) or clean_html(material or "")
        for material in materials
        if (clean_title_candidate(material) or clean_html(material or ""))
    ])

    semantic_counts: dict[str, int] = {}
    title_tokens: list[str] = []

    def _bump(unit: str, weight: int = 1) -> None:
        if not unit or unit in EVENT_AXIS_EXCLUDED_UNITS or unit in CN_GENERIC_SEMANTIC_TERMS:
            return
        semantic_counts[unit] = semantic_counts.get(unit, 0) + weight

    for item in items or []:
        for unit in dict.fromkeys(event_axis_units_for_item(item)):
            _bump(unit, weight=3)
        for unit in dict.fromkeys(item_semantic_units(item)):
            _bump(unit, weight=2)
        for token in item.get("event_signature_tokens") or event_signature_tokens(item.get("title") or "", item.get("summary") or ""):
            if token and token not in title_tokens:
                title_tokens.append(token)

    for material in cleaned_materials:
        for unit in dict.fromkeys(semantic_units_for_text(material)):
            _bump(unit)
        for token in event_signature_tokens(material, material):
            if token and token not in title_tokens:
                title_tokens.append(token)

    military_rescue_title = ""
    axis_key = ""
    axis_core_units: list[str] = []
    if category == "military" and cleaned_materials:
        military_rescue_title = recover_military_cn_title(cleaned_materials, fallback="")
        attack_source_title = military_rescue_title
        attack_parts = _military_attack_components(attack_source_title)
        if not (attack_parts.get("subject") and attack_parts.get("action") and attack_parts.get("target")):
            attack_candidates = [
                candidate for candidate in _military_material_cn_candidates(cleaned_materials)
                if _military_attack_components(candidate).get("subject")
                and _military_attack_components(candidate).get("action")
                and _military_attack_components(candidate).get("target")
                and not _is_dirty_military_cn_candidate(candidate)
            ]
            if attack_candidates:
                attack_source_title = max(attack_candidates, key=lambda candidate: raw_title_quality_score(candidate, candidate))
                attack_parts = _military_attack_components(attack_source_title)
        subject = attack_parts.get("subject") or ""
        action = attack_parts.get("action") or ""
        target = attack_parts.get("target") or ""
        qualifier = attack_parts.get("qualifier") or ""
        if subject and action and target:
            axis_key = f"military_attack|{subject}|{action}|{target}"
            axis_core_units = [subject, action, target]
            for unit in axis_core_units + ([qualifier] if qualifier else []):
                _bump(unit, weight=4)
            for unit in dict.fromkeys(semantic_units_for_text(attack_source_title)):
                _bump(unit, weight=2)

    sorted_units = sorted(
        semantic_counts.items(),
        key=lambda item: (
            item[1],
            item[0] in axis_core_units,
            item[0] in SEMANTIC_PRIORITY_TERMS or item[0] in EVENT_AXIS_TOKEN_TERMS or item[0] in CN_TITLE_ACTION_TERMS,
            len(item[0]),
        ),
        reverse=True,
    )

    stable_units = _unique_preserve_order(
        axis_core_units
        + [
            unit for unit, count in sorted_units
            if count >= 2
            or unit in axis_core_units
            or unit in SEMANTIC_PRIORITY_TERMS
            or unit in EVENT_AXIS_TOKEN_TERMS
            or unit in CN_TITLE_ACTION_TERMS
            or candidate_has_event_signal(unit)
        ]
    )[:10]
    if not stable_units:
        stable_units = _unique_preserve_order(axis_core_units + [unit for unit, _count in sorted_units])[:8]

    meaningful_units = [
        unit for unit in stable_units
        if _is_meaningful_duplicate_detail(unit, axis_core_units)
    ]

    return {
        "axis_key": axis_key,
        "axis_core_units": axis_core_units,
        "stable_units": stable_units,
        "meaningful_units": meaningful_units[:6],
        "title_tokens": title_tokens[:10],
        "military_rescue_title": military_rescue_title,
    }



def build_event_selection_signature(
    category: str,
    raw_event_title: str = "",
    raw_summary_material: str = "",
    representative: dict[str, Any] | None = None,
    members: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    materials = [raw_event_title, raw_summary_material]
    if representative:
        materials.append(representative.get("title") or "")
        materials.append((representative.get("summary") or "")[:220])
    for item in members or []:
        materials.append(item.get("title") or "")
        materials.append((item.get("summary") or "")[:220])
    return _event_selection_signature_from_materials(category, materials, items=members or [])



def event_selection_signature_from_event(event: dict[str, Any]) -> dict[str, Any]:
    cached = event.get("_selection_signature")
    if cached is not None:
        return cached

    materials = [
        event.get("event_title_zh") or event.get("event_title") or "",
        event.get("representative_title_zh") or event.get("representative_title") or "",
        event.get("summary_material_zh") or event.get("summary_material") or "",
    ]
    card = event.get("event_card") or {}
    materials.extend([
        card.get("what_happened_zh") or card.get("what_happened") or "",
        card.get("summary_zh") or card.get("summary") or "",
    ])
    items = [
        {
            "title": member.get("title") or "",
            "summary": member.get("summary") or "",
            "source": member.get("source") or "",
            "source_domain": member.get("source") or "",
            "event_signature_tokens": event_signature_tokens(member.get("title") or "", member.get("summary") or ""),
        }
        for member in event.get("members") or []
    ]
    signature = _event_selection_signature_from_materials(event.get("category") or "", materials, items=items)
    event["_selection_signature"] = signature
    return signature



def event_duplicate_overlap_score(first: dict[str, Any], second: dict[str, Any]) -> int:
    first_sig = event_selection_signature_from_event(first)
    second_sig = event_selection_signature_from_event(second)
    axis_key = first_sig.get("axis_key")
    if not axis_key or axis_key != second_sig.get("axis_key"):
        return 0

    stable_overlap = semantic_overlap(first_sig.get("stable_units") or [], second_sig.get("stable_units") or [])
    title_overlap = signature_overlap(first_sig.get("title_tokens") or [], second_sig.get("title_tokens") or [])
    shared_meaningful = set(first_sig.get("meaningful_units") or []) & set(second_sig.get("meaningful_units") or [])
    first_meaningful = set(first_sig.get("meaningful_units") or [])
    second_meaningful = set(second_sig.get("meaningful_units") or [])

    score = int(round(24 + stable_overlap * 18 + title_overlap * 14))
    score += min(12, len(shared_meaningful) * 5)
    if not first_meaningful and not second_meaningful:
        score += 8
    if first_sig.get("military_rescue_title") and first_sig.get("military_rescue_title") == second_sig.get("military_rescue_title"):
        score += 6
    if first_meaningful and second_meaningful and not shared_meaningful:
        score -= 24
    return score



def diversify_event_order(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(events) <= 1:
        return list(events)

    baseline = list(events)
    baseline_positions = {id(event): idx for idx, event in enumerate(baseline)}
    remaining = list(events)
    ordered: list[dict[str, Any]] = []

    while remaining:
        best_idx = 0
        best_score = -10**9
        best_baseline = 10**9
        for idx, event in enumerate(remaining):
            baseline_pos = baseline_positions[id(event)]
            base_score = (
                event.get("rank_score", 0) * 4
                + event.get("heat_score", 0) * 2
                + event.get("relevance_score", 0)
                + min(8, max(0, event.get("member_count", 0) - 1) * 2)
                + min(6, max(0, event.get("source_count", 0) - 1) * 2)
                - baseline_pos
            )
            penalty = 0
            for previous in ordered[:3]:
                overlap_score = event_duplicate_overlap_score(event, previous)
                if overlap_score >= EVENT_TOP_DIVERSITY_DUPLICATE_THRESHOLD:
                    penalty += EVENT_TOP_DIVERSITY_DUPLICATE_PENALTY + min(18, overlap_score - EVENT_TOP_DIVERSITY_DUPLICATE_THRESHOLD)
            adjusted = base_score - penalty
            if adjusted > best_score or (adjusted == best_score and baseline_pos < best_baseline):
                best_idx = idx
                best_score = adjusted
                best_baseline = baseline_pos
        ordered.append(remaining.pop(best_idx))

    return ordered



def material_summary(material: dict[str, Any] | None) -> str:
    if not material:
        return ""
    for key in ("page_description", "article_text", "rss_summary"):
        value = (material.get(key) or "").strip()
        if value:
            return value[:280]
    return ""


def build_event_title(representative: dict[str, Any], cluster_items: list[dict[str, Any]]) -> str:
    default_text = clean_title_candidate(representative.get("title"), source=representative.get("source")) or representative["title"]
    best_text = default_text
    best_score = -10**9
    best_non_generic_text = ""
    best_non_generic_score = -10**9

    for idx, item in enumerate(cluster_items):
        source = item.get("source") or item.get("source_domain") or ""
        summary = (item.get("summary") or "").strip()
        candidate_specs: list[tuple[str, str]] = []

        title_clean = clean_title_candidate(item.get("title"), source=source)
        title_low_quality = looks_like_low_quality_title_candidate(title_clean, source=source, summary=summary)
        if title_clean and not title_low_quality:
            candidate_specs.append((title_clean, "title"))
        for summary_candidate in extract_summary_title_candidates(summary, source=source):
            candidate_specs.append((summary_candidate, "summary"))

        for candidate_text, candidate_kind in candidate_specs:
            support_score = candidate_cluster_support_score(candidate_text, cluster_items, source=source)
            coherence_score = candidate_item_coherence_score(candidate_text, item, candidate_kind)
            score = raw_title_quality_score(candidate_text, summary or candidate_text, source)
            score += min(12, item.get("event_signal", 0) * 3)
            score += min(10, max(0, item.get("rank_score", 0)) // 8)
            score += support_score
            score += coherence_score
            score += 4 if candidate_kind == "title" else 1
            if candidate_kind == "summary" and title_clean and not title_low_quality and coherence_score < 2:
                score -= 8
            if len(cluster_items) >= 3 and support_score < 3:
                score -= 6
            if is_generic_event_title_candidate(candidate_text, source=source):
                score -= 42
            score -= idx

            if score > best_score:
                best_text = candidate_text
                best_score = score
            if not is_generic_event_title_candidate(candidate_text, source=source) and score > best_non_generic_score:
                best_non_generic_text = candidate_text
                best_non_generic_score = score

    if best_non_generic_text and (best_non_generic_score >= 6 or is_generic_event_title_candidate(best_text, source=representative.get("source") or representative.get("source_domain"))):
        return best_non_generic_text
    return best_text


def build_event_card_keywords(event_title: str, summary_text: str, signature: dict[str, Any] | None = None) -> list[str]:
    ordered: list[str] = []

    def _push(unit: str | None) -> None:
        clean = (unit or "").strip()
        if not clean or clean in ordered or clean in CN_GENERIC_SEMANTIC_TERMS:
            return
        ordered.append(clean)

    signature = signature or {}
    for unit in signature.get("axis_core_units") or []:
        if contains_cjk(unit):
            _push(unit)

    for unit in semantic_units_for_text(event_title) + summary_semantic_units(summary_text):
        if contains_cjk(unit):
            _push(unit)

    for unit in signature.get("stable_units") or []:
        if contains_cjk(unit):
            _push(unit)

    return ordered[:8]



def build_event_card(event: dict[str, Any], members: list[dict[str, Any]]) -> dict[str, Any]:
    representative = event["representative"]
    signature = event.get("_selection_signature") or {}
    primary_sources = []
    for item in members[:3]:
        primary_sources.append({
            "source": chineseize_source_name(item.get("source") or item.get("source_domain") or "unknown"),
            "title": chineseize_title(item["title"], source=item.get("source") or item.get("source_domain"), fallback="相关事件出现新进展"),
            "url": item["url"],
        })

    summary_raw = event.get("raw_summary_material") or representative.get("summary") or representative["title"]
    what_happened_zh = chineseize_text(summary_raw)
    summary_text = what_happened_zh[:320]
    event_title_zh = event.get("event_title_zh") or chineseize_title(event.get("raw_event_title") or event.get("event_title"), source=representative.get("source"), fallback="相关事件出现新进展")
    representative_title_zh = event.get("representative_title_zh") or chineseize_title(representative["title"], source=representative.get("source") or representative.get("source_domain"), fallback="相关事件出现新进展")
    raw_members = [
        {
            "title": chineseize_title(item["title"], source=item.get("source") or item.get("source_domain"), fallback="相关事件出现新进展"),
            "source": chineseize_source_name(item.get("source") or item.get("source_domain") or "unknown"),
            "url": item["url"],
        }
        for item in members[:5]
    ]
    source_names = _unique_preserve_order([source["source"] for source in primary_sources] + list(event.get("sources") or []))[:5]
    keywords = build_event_card_keywords(event_title_zh, summary_text, signature=signature)
    representative_source = chineseize_source_name(representative.get("source") or representative.get("source_domain") or "unknown")
    event_key = (signature.get("axis_key") or "").strip() or f"{event.get('category') or 'event'}|{event.get('event_id') or 'unknown'}"
    content_brief = {
        "headline_seed": event_title_zh,
        "angle_seed": representative_title_zh,
        "summary_seed": summary_text,
        "keywords": keywords,
        "supporting_points": [source["title"] for source in primary_sources[:3]],
        "source_names": source_names,
    }
    return {
        "schema_version": "event-card/v2",
        "card_type": "event_card",
        "event_id": event.get("event_id"),
        "event_key": event_key,
        "category": event.get("category"),
        "topics_active": list(event.get("topics_active") or []),
        "keywords": keywords,
        "axis_core_terms": [term for term in signature.get("axis_core_units") or [] if term],
        "source_names": source_names,
        "coverage": {
            "member_count": event["member_count"],
            "source_count": event["source_count"],
            "primary_source_count": len(primary_sources),
        },
        "content_brief": content_brief,
        "event_title": event_title_zh,
        "event_title_zh": event_title_zh,
        "what_happened": summary_text,
        "what_happened_zh": summary_text,
        "summary": summary_text,
        "summary_zh": summary_text,
        "primary_sources": primary_sources,
        "member_count": event["member_count"],
        "source_count": event["source_count"],
        "heat_score": event["heat_score"],
        "relevance_score": event["relevance_score"],
        "representative_title": representative_title_zh,
        "representative_title_zh": representative_title_zh,
        "representative_source": representative_source,
        "representative_url": representative["url"],
        "raw_members": raw_members,
    }


def build_events(scored: list[dict[str, Any]], fetch_top_content: int = 0) -> list[dict[str, Any]]:
    members_by_cluster: dict[str, list[dict[str, Any]]] = {}
    for item in scored:
        members_by_cluster.setdefault(item["cluster_id"], []).append(item)

    for members in members_by_cluster.values():
        members.sort(key=item_sort_key, reverse=True)

    events: list[dict[str, Any]] = []
    for cluster_id, members in members_by_cluster.items():
        rank_representative = members[0]
        admitted_members = [item for item in members if item["admitted"]]
        event_members = admitted_members or members
        representative = choose_representative_item(event_members)
        sources = sorted({chineseize_source_name(item.get("source") or item.get("source_domain") or "unknown") for item in event_members})
        latest_ts = max((item.get("published_ts") or 0) for item in event_members)
        raw_event_title = build_event_title(representative, event_members)
        raw_summary_material = (representative.get("summary") or "")[:320]
        if raw_title_quality_score(raw_summary_material, raw_summary_material, representative.get("source")) < 8:
            raw_summary_material = raw_event_title
        event_title_zh = chineseize_title(raw_event_title, source=representative.get("source") or representative.get("source_domain"), fallback="相关事件出现新进展")
        representative_title_zh = chineseize_title(representative["title"], source=representative.get("source") or representative.get("source_domain"), fallback="相关事件出现新进展")
        had_numeric_fragmentary_military_surface = False
        if rank_representative["category"] == "military":
            had_numeric_fragmentary_military_surface = (
                _is_numeric_fragmentary_military_surface(event_title_zh)
                or _is_numeric_fragmentary_military_surface(representative_title_zh)
            )
            military_materials = [raw_event_title, raw_summary_material, representative.get("title") or ""]
            for item in event_members:
                military_materials.append(item.get("title") or "")
                military_materials.append((item.get("summary") or "")[:220])
            military_rescue_title = recover_military_cn_title(military_materials, fallback="")
            safe_military_rescue_title = "" if _is_dirty_military_cn_candidate(military_rescue_title) else military_rescue_title
            if safe_military_rescue_title:
                if (
                    should_prefer_military_rescue_title(event_title_zh, safe_military_rescue_title)
                    or looks_like_low_quality_title_candidate(event_title_zh, summary=event_title_zh)
                    or is_generic_event_title_candidate(event_title_zh)
                    or _is_dirty_military_cn_candidate(event_title_zh)
                ):
                    event_title_zh = safe_military_rescue_title
                if (
                    should_prefer_military_rescue_title(representative_title_zh, safe_military_rescue_title)
                    or looks_like_low_quality_title_candidate(representative_title_zh, summary=representative_title_zh)
                    or is_generic_event_title_candidate(representative_title_zh)
                    or _is_dirty_military_cn_candidate(representative_title_zh)
                ):
                    representative_title_zh = safe_military_rescue_title
                if raw_title_quality_score(safe_military_rescue_title, safe_military_rescue_title) >= raw_title_quality_score(event_title_zh, event_title_zh) + 18:
                    event_title_zh = safe_military_rescue_title
            if _is_dirty_military_cn_candidate(event_title_zh):
                event_title_zh = safe_military_rescue_title or "军事事件跟进"
            if _is_dirty_military_cn_candidate(representative_title_zh):
                representative_title_zh = safe_military_rescue_title or event_title_zh or "军事事件跟进"
        summary_material_zh = chineseize_text(raw_summary_material)
        event = {
            "event_id": cluster_id,
            "raw_event_title": raw_event_title,
            "event_title": event_title_zh,
            "event_title_zh": event_title_zh,
            "category": rank_representative["category"],
            "topics_active": rank_representative["topics_active"],
            "admitted": rank_representative["admitted"],
            "gate_reason": rank_representative["gate_reason"],
            "rank_score": rank_representative["rank_score"],
            "heat_score": rank_representative["heat_score"],
            "relevance_score": rank_representative["relevance_score"],
            "raw_representative_title": representative["title"],
            "representative_title": representative_title_zh,
            "representative_title_zh": representative_title_zh,
            "representative_url": representative["url"],
            "had_numeric_fragmentary_military_surface": had_numeric_fragmentary_military_surface,
            "member_count": len(event_members),
            "source_count": len(sources),
            "sources": sources,
            "latest_published_ts": latest_ts or rank_representative.get("published_ts"),
            "age_hours": rank_representative.get("age_hours"),
            "cluster_signature": rank_representative.get("cluster_signature") or "",
            "raw_summary_material": raw_summary_material,
            "summary_material": summary_material_zh,
            "summary_material_zh": summary_material_zh,
            "content_material": None,
            "members": [
                {
                    "title": chineseize_title(item["title"], source=item.get("source") or item.get("source_domain"), fallback="相关事件出现新进展"),
                    "url": item["url"],
                    "source": chineseize_source_name(item.get("source") or item.get("source_domain") or "unknown"),
                    "published_ts": item.get("published_ts"),
                    "heat_score": item["heat_score"],
                    "relevance_score": item["relevance_score"],
                    "admitted": item["admitted"],
                    "summary": chineseize_text(item.get("summary") or ""),
                }
                for item in event_members
            ],
            "representative": representative,
            "score_breakdown": rank_representative["score_breakdown"],
        }
        event["_selection_signature"] = build_event_selection_signature(
            rank_representative["category"],
            raw_event_title=raw_event_title,
            raw_summary_material=raw_summary_material,
            representative=representative,
            members=event_members,
        )
        event["event_card"] = build_event_card(event, event_members)
        events.append(event)

    events.sort(key=event_sort_key, reverse=True)
    events = diversify_event_order(events)

    if fetch_top_content > 0:
        for event in events[:fetch_top_content]:
            material = fetch_content_material(event["representative"])
            event["content_material"] = material
            if material:
                summary = material_summary(material)
                if summary:
                    summary_cn = chineseize_text(summary)
                    event["raw_summary_material"] = summary
                    event["summary_material"] = summary_cn
                    event["summary_material_zh"] = summary_cn
                    event["event_card"]["what_happened"] = summary_cn[:320]
                    event["event_card"]["what_happened_zh"] = summary_cn[:320]
                    event["event_card"]["summary"] = summary_cn[:320]
                    event["event_card"]["summary_zh"] = summary_cn[:320]
                    if event["event_card"].get("content_brief"):
                        event["event_card"]["content_brief"]["summary_seed"] = summary_cn[:320]

    for event in events:
        event.pop("representative", None)
        event.pop("raw_event_title", None)
        event.pop("raw_representative_title", None)
        event.pop("raw_summary_material", None)
        event.pop("_selection_signature", None)

    return events


def collect(
    fetch_top_content: int = 0,
    min_relevance: int = DEFAULT_MIN_RELEVANCE_SCORE,
    min_heat: int = DEFAULT_MIN_HEAT_SCORE,
    topics: tuple[str, ...] = DEFAULT_TOPICS,
) -> list[dict[str, Any]]:
    now = int(time.time())
    raw_items: list[dict[str, Any]] = []

    for feed_category in topics:
        urls = FEEDS[feed_category]
        for feed_url in urls:
            try:
                xml_text = fetch(feed_url)
            except Exception as exc:
                raw_items.append({
                    "category_hint": feed_category,
                    "error": f"fetch_failed: {exc}",
                    "feed": feed_url,
                })
                continue

            try:
                root = ET.fromstring(xml_text)
            except Exception as exc:
                raw_items.append({
                    "category_hint": feed_category,
                    "error": f"parse_failed: {exc}",
                    "feed": feed_url,
                })
                continue

            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                if not title:
                    continue
                summary = clean_html(item.findtext("description") or "")
                link = item_link(item)
                pub_ts = parse_pub_date(item.findtext("pubDate"))
                source = item_source(item, link)
                raw_items.append({
                    "title": title,
                    "title_norm": title_norm(title),
                    "title_signature": title_signature(title),
                    "event_signature_tokens": event_signature_tokens(title, summary),
                    "summary": summary,
                    "url": link,
                    "source": source,
                    "source_domain": domain(link),
                    "published_ts": pub_ts,
                    "feed_category": feed_category,
                    "classify": classify_score(title, summary, topics),
                    "event_signal": event_signal(title, summary),
                    "quality_penalty": quality_penalty(title, link, summary, source),
                    "age_hours": round((now - pub_ts) / 3600, 1) if pub_ts else None,
                })

    valid = [x for x in raw_items if x.get("title")]

    clusters, cluster_sources, cluster_feed_counts = build_clusters(valid)

    seen_titles: set[str] = set()
    scored: list[dict[str, Any]] = []
    for item in valid:
        norm = item["title_norm"]
        if norm in seen_titles:
            continue
        seen_titles.add(norm)
        if item["quality_penalty"] >= 18 and item["event_signal"] == 0:
            continue

        cluster_num = int(item["cluster_id"][1:])
        category, rel_score, rel_detail = relevance_score(item, topics)
        hot_score, hot_detail = heat_score(
            item,
            now=now,
            cluster_size=len(clusters[cluster_num]),
            cluster_source_count=len(cluster_sources[cluster_num]),
            feed_repeat_count=cluster_feed_counts[cluster_num],
        )

        admitted = rel_score >= min_relevance and hot_score >= min_heat
        gate_reasons = []
        if rel_score < min_relevance:
            gate_reasons.append(f"rel<{min_relevance}")
        if hot_score < min_heat:
            gate_reasons.append(f"heat<{min_heat}")
        rank_score = hot_score + rel_score if admitted else -1

        item["category"] = category
        item["topics_active"] = list(topics)
        item["relevance_score"] = rel_score
        item["heat_score"] = hot_score
        item["admitted"] = admitted
        item["gate_reason"] = "passed" if admitted else ",".join(gate_reasons)
        item["rank_score"] = rank_score
        item["score_breakdown"] = {
            "heat": hot_detail,
            "relevance": rel_detail,
            "gate": {
                "min_relevance": min_relevance,
                "min_heat": min_heat,
                "admitted": admitted,
                "reason": "passed" if admitted else gate_reasons,
            },
            "ranking": {
                "formula": "heat_score + relevance_score",
                "rank_score": rank_score,
            },
        }
        item["cluster_size"] = len(clusters[cluster_num])
        item["cluster_source_count"] = len(cluster_sources[cluster_num])
        item["cluster_signature"] = "|".join(item.get("event_signature_tokens") or [])
        scored.append(item)

    return build_events(scored, fetch_top_content=fetch_top_content)


def render_text(events: list[dict[str, Any]], limit: int) -> str:
    lines = []
    for idx, event in enumerate(events[:limit], start=1):
        lines.append(
            f"{idx}. EVENT {event['event_id']} [{event['category']}] topics={','.join(event.get('topics_active') or [])} pool={'Y' if event['admitted'] else 'N'} rank={event['rank_score']} heat={event['heat_score']} rel={event['relevance_score']} | {event['event_title']}\n"
            f"   representative={event['representative_title']}\n"
            f"   gate={event['gate_reason']} members={event['member_count']} sources={event['source_count']} age_h={event['age_hours']}\n"
            f"   sig={event.get('cluster_signature', '-') or '-'}\n"
            f"   representative_url={event['representative_url']}"
        )
        if event.get("summary_material"):
            lines.append(f"   summary={event['summary_material'][:220]}")
        if event.get("event_card"):
            card = event["event_card"]
            lines.append(f"   event_card.what_happened={card.get('what_happened', '')[:220]}")
            if card.get("primary_sources"):
                sources = "; ".join(f"{src['source']}: {src['title']}" for src in card["primary_sources"][:3])
                lines.append(f"   event_card.primary_sources={sources}")
        content = event.get("content_material") or {}
        if content:
            lines.append(
                f"   content={content.get('content_status')}"
                + (f" resolved={content.get('resolved_url')}" if content.get("resolved_url") else "")
            )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect hot military/geopolitics/politics news via RSS.")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--json", action="store_true", help="Output JSON")
    parser.add_argument("--fetch-top-content", type=int, default=0, help="Fetch content material for top N event representatives")
    parser.add_argument("--min-rel", type=int, default=DEFAULT_MIN_RELEVANCE_SCORE, help=f"Stage-1 minimum relevance score (default: {DEFAULT_MIN_RELEVANCE_SCORE})")
    parser.add_argument("--min-heat", type=int, default=DEFAULT_MIN_HEAT_SCORE, help=f"Stage-1 minimum heat score (default: {DEFAULT_MIN_HEAT_SCORE})")
    parser.add_argument("--translation-mode", default=DEFAULT_TRANSLATION_MODE, choices=["local", "remote", "hybrid"], help="Translation draft mode. local=rule fallback only (fast default), remote=allow external translator, hybrid=remote within limits then local fallback.")
    parser.add_argument("--translation-remote-limit", type=int, default=DEFAULT_TRANSLATION_REMOTE_LIMIT, help="Max remote translation calls for this run. 0 disables remote calls.")
    parser.add_argument("--translation-budget-ms", type=int, default=DEFAULT_TRANSLATION_BUDGET_MS, help="Total wall-clock budget for remote translation. 0 means no extra budget cap.")
    parser.add_argument("--translation-remote-timeout", type=float, default=DEFAULT_TRANSLATION_REMOTE_TIMEOUT, help="Per-request timeout for remote translation calls.")
    parser.add_argument(
        "--topics",
        default=",".join(DEFAULT_TOPICS),
        help=(
            "Comma-separated topic set. "
            f"Supported: {', '.join(SUPPORTED_TOPICS)}. "
            f"Default: {','.join(DEFAULT_TOPICS)}"
        ),
    )
    args = parser.parse_args()

    try:
        topics = parse_topics_arg(args.topics)
        configure_translation(
            mode=args.translation_mode,
            remote_timeout=args.translation_remote_timeout,
            remote_limit=args.translation_remote_limit,
            budget_ms=args.translation_budget_ms,
        )
    except ValueError as exc:
        parser.error(str(exc))

    events = collect(
        fetch_top_content=args.fetch_top_content,
        min_relevance=args.min_rel,
        min_heat=args.min_heat,
        topics=topics,
    )
    if args.json:
        json.dump({
            "count": len(events),
            "events": events[: args.limit],
            "config": {
                "min_rel": args.min_rel,
                "min_heat": args.min_heat,
                "fetch_top_content": args.fetch_top_content,
                "topics": list(topics),
                "output_object": "event",
                "card_layer": "event_card",
            },
        }, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print(render_text(events, args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
