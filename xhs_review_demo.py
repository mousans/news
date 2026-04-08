#!/usr/bin/env python3
"""Generate a small local Xiaohongshu written-draft review bundle.

This stays intentionally local and contract-safe:
- input: written-draft package, downstream_handoff.json, payload.json, or an artifact directory
- output: static HTML/Markdown/text review artifacts for human inspection
- scope: review ergonomics for existing written-draft artifacts before any publish path exists
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from typing import Any


WRITTEN_DRAFT_SCHEMA_VERSION = "written-draft/v1"
REVIEW_SCHEMA_VERSION = "xhs-written-review/v1"
DEFAULT_SOFT_TITLE_LIMIT = 20

REQUIRED_SECTION_FIELDS = (
    "section_title",
    "hook",
    "angle_line",
    "support_line",
    "follow_line",
    "body",
)


class XHSReviewDemoError(RuntimeError):
    """Raised when the written-draft input cannot be resolved."""


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if content and not content.endswith("\n"):
        content += "\n"
    path.write_text(content, encoding="utf-8")


def _clean_text(text: str | None) -> str:
    value = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[\t\f\v]+", " ", value)
    value = re.sub(r"\u200b+", "", value)
    value = re.sub(r" {2,}", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _normalize_compare(text: str | None) -> str:
    clean = _clean_text(text)
    clean = re.sub(r"\s+", "", clean)
    clean = re.sub(r"[，。；;:：！？!?、｜|\-—_（）()【】\[\]·'\"“”‘’]+", "", clean)
    return clean.lower()


def _dedupe_texts(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        normalized = _normalize_compare(value)
        if not normalized or normalized in seen:
            continue
        deduped.append(_clean_text(value))
        seen.add(normalized)
    return deduped


def _looks_like_written_payload(payload: dict[str, Any]) -> bool:
    return payload.get("mode") == "written" and isinstance(payload.get("body_sections"), list) and bool(payload.get("title"))


def _normalize_written_package(payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload.get("meta") or {}
    section_count = meta.get("section_count")
    if section_count is None:
        section_count = len(payload.get("body_sections") or [])

    target_platforms = meta.get("target_platforms") or ["xiaohongshu"]
    return {
        "schema_version": meta.get("written_draft_schema") or WRITTEN_DRAFT_SCHEMA_VERSION,
        "title": _clean_text(payload.get("title")),
        "title_options": [_clean_text(item) for item in payload.get("title_options") or [] if _clean_text(item)],
        "intro": _clean_text(payload.get("intro")),
        "opening_template": _clean_text(payload.get("opening_template")),
        "interaction_prompt": _clean_text(payload.get("interaction_prompt")),
        "hashtags": [_clean_text(item) for item in payload.get("hashtags") or [] if _clean_text(item)],
        "body_sections": payload.get("body_sections") or [],
        "closing": _clean_text(payload.get("closing")),
        "source_note": _clean_text(payload.get("source_note")),
        "references": [_clean_text(item) for item in payload.get("references") or [] if _clean_text(item)],
        "meta": {
            "language": meta.get("language") or "zh-CN",
            "topics": list(meta.get("topics") or []),
            "section_count": int(section_count or 0),
            "target_platforms": list(target_platforms),
        },
    }


def _choose_package_from_object(payload: dict[str, Any]) -> dict[str, Any] | None:
    if payload.get("schema_version") == WRITTEN_DRAFT_SCHEMA_VERSION:
        return payload
    if payload.get("schema_version") == "downstream-handoff/v1":
        return ((((payload.get("branches") or {}).get("xiaohongshu_written_draft") or {}).get("package")) or None)
    if _looks_like_written_payload(payload):
        return _normalize_written_package(payload)
    handoff = payload.get("downstream_handoff") or {}
    return ((((handoff.get("branches") or {}).get("xiaohongshu_written_draft") or {}).get("package")) or None)


def load_written_draft_package(input_path: str | Path) -> tuple[dict[str, Any], Path]:
    path = Path(input_path)
    if path.is_dir():
        direct_branch = path / "branches" / "xiaohongshu_written_draft.json"
        if direct_branch.exists():
            payload = _read_json(direct_branch)
            package = _choose_package_from_object(payload)
            if package:
                return package, direct_branch
            if payload.get("schema_version") == WRITTEN_DRAFT_SCHEMA_VERSION:
                return payload, direct_branch

        manifest_path = path / "manifest.json"
        if manifest_path.exists():
            manifest = _read_json(manifest_path)
            written_branch_rel = ((manifest.get("files") or {}).get("written_branch_json"))
            if written_branch_rel:
                candidate = path / written_branch_rel
                if candidate.exists():
                    payload = _read_json(candidate)
                    package = _choose_package_from_object(payload)
                    if package:
                        return package, candidate
                    if payload.get("schema_version") == WRITTEN_DRAFT_SCHEMA_VERSION:
                        return payload, candidate

        for candidate_name in ("downstream_handoff.json", "payload.json"):
            candidate = path / candidate_name
            if candidate.exists():
                payload = _read_json(candidate)
                package = _choose_package_from_object(payload)
                if package:
                    return package, candidate

        raise XHSReviewDemoError(f"no written-draft-compatible artifact found under directory: {path}")

    payload = _read_json(path)
    package = _choose_package_from_object(payload)
    if not package:
        raise XHSReviewDemoError(f"input does not contain a written-draft package: {path}")
    return package, path


def build_full_draft_text(package: dict[str, Any]) -> str:
    lines: list[str] = []
    title = _clean_text(package.get("title"))
    if title:
        lines.append(title)
        lines.append("")

    for block in (
        package.get("opening_template"),
        *(section.get("body") for section in package.get("body_sections") or []),
        package.get("closing"),
        package.get("interaction_prompt"),
    ):
        text = _clean_text(block)
        if text:
            lines.append(text)
            lines.append("")

    hashtags = " ".join(_clean_text(tag) for tag in package.get("hashtags") or [] if _clean_text(tag))
    if hashtags:
        lines.append(hashtags)
        lines.append("")

    source_note = _clean_text(package.get("source_note"))
    if source_note:
        lines.append(source_note)

    return "\n".join(lines).strip()


def analyze_title_options(title: str, title_options: list[str], soft_limit: int) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    warnings: list[dict[str, str]] = []
    combined = [title, *title_options]
    seen: dict[str, str] = {}
    items: list[dict[str, Any]] = []

    for idx, raw in enumerate(combined):
        text = _clean_text(raw)
        if not text:
            continue
        normalized = _normalize_compare(text)
        duplicate_of = seen.get(normalized)
        if not duplicate_of:
            seen[normalized] = text
        length = len(text)
        notes: list[str] = []
        if idx == 0:
            notes.append("当前推荐标题")
        else:
            notes.append(f"候选 {idx}")
        if duplicate_of and duplicate_of != text:
            notes.append("与其他标题候选基本重复")
        elif duplicate_of and idx > 0:
            notes.append("与其他标题候选重复")
        if length > soft_limit:
            notes.append(f"超出 {soft_limit} 字软上限")
        items.append({
            "index": idx,
            "text": text,
            "length": length,
            "within_soft_limit": length <= soft_limit,
            "duplicate_of": duplicate_of,
            "notes": notes,
        })

    if not items:
        warnings.append({"scope": "title", "message": "缺少推荐标题，review 时无法先看标题面。"})
    elif len(items) < 2:
        warnings.append({"scope": "title", "message": "标题候选不足 2 个，review 时横向比较空间较小。"})

    for item in items:
        if item["duplicate_of"]:
            warnings.append({"scope": "title", "message": f"标题候选有重复：{item['text']}"})
        if not item["within_soft_limit"]:
            warnings.append({"scope": "title", "message": f"标题偏长（{item['length']} 字）：{item['text']}"})

    return items, warnings


def analyze_sections(sections: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    analyzed: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []

    for idx, section in enumerate(sections, start=1):
        missing_fields = [field for field in REQUIRED_SECTION_FIELDS if not _clean_text(section.get(field))]
        comparable_fields = {
            "hook": _clean_text(section.get("hook")),
            "angle_line": _clean_text(section.get("angle_line")),
            "support_line": _clean_text(section.get("support_line")),
            "follow_line": _clean_text(section.get("follow_line")),
        }
        normalized_to_labels: dict[str, list[str]] = {}
        for label, text in comparable_fields.items():
            normalized = _normalize_compare(text)
            if normalized:
                normalized_to_labels.setdefault(normalized, []).append(label)
        repeated_groups = [labels for labels in normalized_to_labels.values() if len(labels) > 1]
        section_warnings: list[str] = []

        if missing_fields:
            section_warnings.append(f"缺少字段：{', '.join(missing_fields)}")
        if repeated_groups:
            pairs = [" / ".join(group) for group in repeated_groups]
            section_warnings.append(f"行文有重复：{'; '.join(pairs)}")

        reference_count = len(section.get("references") or [])
        if reference_count == 0:
            section_warnings.append("没有挂参考链接")

        body_text = _clean_text(section.get("body"))
        summary = {
            "index": idx,
            "event_id": section.get("event_id") or f"event-{idx}",
            "downstream_key": section.get("downstream_key") or f"event-{idx}",
            "section_title": _clean_text(section.get("section_title")) or f"第 {idx} 段",
            "hook": comparable_fields["hook"],
            "angle_line": comparable_fields["angle_line"],
            "support_line": comparable_fields["support_line"],
            "follow_line": comparable_fields["follow_line"],
            "body": body_text,
            "missing_fields": missing_fields,
            "repeated_groups": repeated_groups,
            "reference_count": reference_count,
            "warnings": section_warnings,
        }
        analyzed.append(summary)

        for message in section_warnings:
            warnings.append({
                "scope": f"section:{summary['section_title']}",
                "message": message,
            })

    if not analyzed:
        warnings.append({"scope": "sections", "message": "缺少正文分段，当前包还不能形成可 review 的正文骨架。"})
    return analyzed, warnings


def build_checklist(package: dict[str, Any], title_items: list[dict[str, Any]], sections: list[dict[str, Any]]) -> list[dict[str, str]]:
    meta = package.get("meta") or {}
    section_count_meta = int(meta.get("section_count") or 0)
    checklist: list[dict[str, str]] = []

    checklist.append({
        "key": "title-options",
        "label": "标题候选",
        "status": "pass" if len(title_items) >= 2 else "warn",
        "detail": f"可比较标题 {len(title_items)} 个",
    })
    checklist.append({
        "key": "opening-template",
        "label": "开头模板",
        "status": "pass" if _clean_text(package.get('opening_template')) else "warn",
        "detail": "有开头模板可直接改写" if _clean_text(package.get('opening_template')) else "缺少开头模板",
    })
    checklist.append({
        "key": "body-sections",
        "label": "正文分段",
        "status": "pass" if sections else "warn",
        "detail": f"正文分段 {len(sections)} 段",
    })
    checklist.append({
        "key": "section-count-match",
        "label": "meta / 正文段数对齐",
        "status": "pass" if section_count_meta == len(sections) else "warn",
        "detail": f"meta={section_count_meta} / 实际={len(sections)}",
    })
    checklist.append({
        "key": "hashtags",
        "label": "推荐话题",
        "status": "pass" if package.get("hashtags") else "warn",
        "detail": f"hashtags {len(package.get('hashtags') or [])} 个",
    })
    checklist.append({
        "key": "references",
        "label": "全局参考链接",
        "status": "pass" if package.get("references") else "warn",
        "detail": f"references {len(package.get('references') or [])} 条",
    })
    return checklist


def build_review_report(package: dict[str, Any], source_path: str | Path, *, soft_title_limit: int = DEFAULT_SOFT_TITLE_LIMIT) -> dict[str, Any]:
    title = _clean_text(package.get("title"))
    title_options = [_clean_text(item) for item in package.get("title_options") or [] if _clean_text(item)]
    title_items, title_warnings = analyze_title_options(title, title_options, soft_title_limit)
    sections, section_warnings = analyze_sections(package.get("body_sections") or [])
    checklist = build_checklist(package, title_items, sections)
    warnings = [*title_warnings, *section_warnings]

    readiness = "reviewable"
    if any(item["status"] == "warn" for item in checklist):
        readiness = "needs_attention"
    if warnings and readiness == "reviewable":
        readiness = "reviewable_with_notes"

    review_focus = _dedupe_texts([warning["message"] for warning in warnings])[:6]

    return {
        "schema_version": REVIEW_SCHEMA_VERSION,
        "source_path": str(source_path),
        "source_name": Path(source_path).name,
        "review_status": readiness,
        "soft_title_limit": soft_title_limit,
        "package_schema_version": package.get("schema_version"),
        "meta": package.get("meta") or {},
        "summary": {
            "title": title,
            "title_option_count": len(title_items),
            "section_count": len(sections),
            "hashtag_count": len(package.get("hashtags") or []),
            "reference_count": len(package.get("references") or []),
        },
        "checklist": checklist,
        "warnings": warnings,
        "review_focus": review_focus,
        "titles": title_items,
        "draft_blocks": {
            "intro": _clean_text(package.get("intro")),
            "opening_template": _clean_text(package.get("opening_template")),
            "interaction_prompt": _clean_text(package.get("interaction_prompt")),
            "closing": _clean_text(package.get("closing")),
            "source_note": _clean_text(package.get("source_note")),
            "hashtags": [_clean_text(tag) for tag in package.get("hashtags") or [] if _clean_text(tag)],
            "full_draft_text": build_full_draft_text(package),
        },
        "sections": sections,
        "references": [_clean_text(item) for item in package.get("references") or [] if _clean_text(item)],
    }


def render_review_text(review: dict[str, Any]) -> str:
    lines = [
        "小红书 written-draft review",
        f"状态：{review['review_status']}",
        f"输入：{review['source_path']}",
        f"推荐标题：{review['summary']['title']}",
        f"标题候选：{review['summary']['title_option_count']} 个 | 正文分段：{review['summary']['section_count']} 段 | 话题：{review['summary']['hashtag_count']} 个 | 链接：{review['summary']['reference_count']} 条",
        "",
        "检查清单：",
    ]
    for item in review.get("checklist") or []:
        badge = "[OK]" if item.get("status") == "pass" else "[WARN]"
        lines.append(f"- {badge} {item.get('label')}: {item.get('detail')}")

    lines.append("")
    lines.append("标题面：")
    for item in review.get("titles") or []:
        note = f" ({'; '.join(item.get('notes') or [])})" if item.get("notes") else ""
        lines.append(f"- {item['text']} | {item['length']} 字{note}")

    if review.get("warnings"):
        lines.append("")
        lines.append("提醒：")
        for warning in review["warnings"]:
            lines.append(f"- [{warning['scope']}] {warning['message']}")

    draft_blocks = review.get("draft_blocks") or {}
    lines.extend([
        "",
        "草稿预览：",
        f"- 开头模板：{draft_blocks.get('opening_template', '')}",
        f"- 互动收口：{draft_blocks.get('interaction_prompt', '')}",
        f"- 结尾：{draft_blocks.get('closing', '')}",
        f"- 推荐话题：{' '.join(draft_blocks.get('hashtags') or [])}",
        "",
        "正文分段：",
    ])

    for section in review.get("sections") or []:
        lines.append(f"- {section['section_title']} ({section['reference_count']} refs)")
        lines.append(f"  起笔句：{section['hook']}")
        lines.append(f"  补充句：{section['angle_line']}")
        lines.append(f"  信息句：{section['support_line']}")
        lines.append(f"  收尾句：{section['follow_line']}")
        lines.append(f"  可直接扩写：{section['body']}")
        if section.get("warnings"):
            for message in section["warnings"]:
                lines.append(f"  - 注意：{message}")

    if draft_blocks.get("full_draft_text"):
        lines.extend([
            "",
            "可复制全文：",
            draft_blocks["full_draft_text"],
        ])

    return "\n".join(lines).strip()


def render_review_markdown(review: dict[str, Any]) -> str:
    draft_blocks = review.get("draft_blocks") or {}
    lines = [
        "# 小红书 written-draft review",
        "",
        f"- 状态：`{review['review_status']}`",
        f"- 输入：`{review['source_path']}`",
        f"- 推荐标题：{review['summary']['title']}",
        f"- 标题候选：{review['summary']['title_option_count']} 个",
        f"- 正文分段：{review['summary']['section_count']} 段",
        f"- 推荐话题：{review['summary']['hashtag_count']} 个",
        f"- 全局参考链接：{review['summary']['reference_count']} 条",
        "",
        "## 检查清单",
        "",
    ]
    for item in review.get("checklist") or []:
        marker = "- [x]" if item.get("status") == "pass" else "- [ ]"
        lines.append(f"{marker} **{item.get('label')}** — {item.get('detail')}")

    lines.extend(["", "## 标题候选", ""])
    for item in review.get("titles") or []:
        notes = f" — {'；'.join(item.get('notes') or [])}" if item.get("notes") else ""
        lines.append(f"- `{item['length']}字` {item['text']}{notes}")

    if review.get("warnings"):
        lines.extend(["", "## 重点提醒", ""])
        for warning in review["warnings"]:
            lines.append(f"- **{warning['scope']}**：{warning['message']}")

    lines.extend([
        "",
        "## 草稿骨架",
        "",
        f"- 草稿说明：{draft_blocks.get('intro', '')}",
        f"- 开头模板：{draft_blocks.get('opening_template', '')}",
        f"- 互动收口：{draft_blocks.get('interaction_prompt', '')}",
        f"- 结尾：{draft_blocks.get('closing', '')}",
        f"- 来源说明：{draft_blocks.get('source_note', '')}",
        f"- 推荐话题：{' '.join(draft_blocks.get('hashtags') or [])}",
        "",
        "## 正文分段",
        "",
    ])

    for section in review.get("sections") or []:
        lines.extend([
            f"### {section['section_title']}",
            "",
            f"- event_id: `{section['event_id']}`",
            f"- 起笔句：{section['hook']}",
            f"- 补充句：{section['angle_line']}",
            f"- 信息句：{section['support_line']}",
            f"- 收尾句：{section['follow_line']}",
            f"- 可直接扩写：{section['body']}",
            f"- 参考链接：{section['reference_count']} 条",
        ])
        if section.get("warnings"):
            lines.append("- 注意：")
            for message in section["warnings"]:
                lines.append(f"  - {message}")
        lines.append("")

    full_draft_text = draft_blocks.get("full_draft_text")
    if full_draft_text:
        lines.extend([
            "## 可复制全文",
            "",
            "```text",
            full_draft_text,
            "```",
            "",
        ])

    return "\n".join(lines).strip()


def _render_checklist_html(checklist: list[dict[str, str]]) -> str:
    items = []
    for item in checklist:
        klass = "pass" if item.get("status") == "pass" else "warn"
        items.append(
            f"<li class=\"{klass}\"><strong>{html.escape(item.get('label') or '')}</strong><span>{html.escape(item.get('detail') or '')}</span></li>"
        )
    return "\n".join(items)


def _render_title_rows_html(titles: list[dict[str, Any]]) -> str:
    rows = []
    for item in titles:
        notes = "；".join(item.get("notes") or [])
        rows.append(
            "<tr>"
            f"<td>{item.get('index')}</td>"
            f"<td>{html.escape(item.get('text') or '')}</td>"
            f"<td>{item.get('length')}</td>"
            f"<td>{'是' if item.get('within_soft_limit') else '否'}</td>"
            f"<td>{html.escape(notes)}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def _render_warnings_html(warnings: list[dict[str, str]]) -> str:
    if not warnings:
        return '<p class="muted">当前没有额外提醒。</p>'
    items = [f"<li><strong>{html.escape(item['scope'])}</strong>：{html.escape(item['message'])}</li>" for item in warnings]
    return "<ul>" + "".join(items) + "</ul>"


def _render_sections_html(sections: list[dict[str, Any]]) -> str:
    cards = []
    for section in sections:
        warning_html = ""
        if section.get("warnings"):
            warning_items = "".join(f"<li>{html.escape(message)}</li>" for message in section["warnings"])
            warning_html = f"<div class=\"section-warnings\"><strong>注意</strong><ul>{warning_items}</ul></div>"
        cards.append(
            "<section class=\"section-card\">"
            f"<h3>{html.escape(section['section_title'])}</h3>"
            f"<p class=\"meta\">event_id={html.escape(section['event_id'])} · refs={section['reference_count']}</p>"
            f"<dl><dt>起笔句</dt><dd>{html.escape(section['hook'])}</dd>"
            f"<dt>补充句</dt><dd>{html.escape(section['angle_line'])}</dd>"
            f"<dt>信息句</dt><dd>{html.escape(section['support_line'])}</dd>"
            f"<dt>收尾句</dt><dd>{html.escape(section['follow_line'])}</dd>"
            f"<dt>可直接扩写</dt><dd>{html.escape(section['body'])}</dd></dl>"
            f"{warning_html}"
            "</section>"
        )
    return "\n".join(cards)


def render_review_html(review: dict[str, Any]) -> str:
    draft_blocks = review.get("draft_blocks") or {}
    full_draft_text = html.escape(draft_blocks.get("full_draft_text") or "")
    hashtags = " ".join(draft_blocks.get("hashtags") or [])
    return f"""<!doctype html>
<html lang=\"zh-CN\">
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>XHS Written Draft Review</title>
  <style>
    :root {{ color-scheme: light; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 0; background: #f5f7fb; color: #172033; }}
    main {{ max-width: 1120px; margin: 0 auto; padding: 32px 20px 48px; }}
    h1, h2, h3 {{ margin: 0 0 12px; }}
    p {{ line-height: 1.6; }}
    .hero, .panel, .section-card {{ background: #fff; border-radius: 16px; padding: 20px; box-shadow: 0 10px 30px rgba(15, 23, 42, 0.06); margin-bottom: 18px; }}
    .hero h1 {{ margin-bottom: 8px; }}
    .meta, .muted {{ color: #5b6578; }}
    .summary-grid {{ display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); margin-top: 16px; }}
    .summary-grid div {{ background: #f8fafc; border-radius: 12px; padding: 12px; }}
    .status {{ display: inline-block; padding: 6px 10px; border-radius: 999px; font-size: 14px; background: #e2e8f0; margin-bottom: 12px; }}
    .status.reviewable {{ background: #dcfce7; color: #166534; }}
    .status.reviewable_with_notes {{ background: #fef3c7; color: #92400e; }}
    .status.needs_attention {{ background: #fee2e2; color: #991b1b; }}
    ul.checklist {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }}
    ul.checklist li {{ display: flex; justify-content: space-between; gap: 12px; padding: 12px 14px; border-radius: 12px; background: #f8fafc; }}
    ul.checklist li.pass {{ border-left: 4px solid #22c55e; }}
    ul.checklist li.warn {{ border-left: 4px solid #f59e0b; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid #e5e7eb; vertical-align: top; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .chip {{ display: inline-block; padding: 6px 10px; border-radius: 999px; background: #fee2e2; color: #9f1239; font-size: 14px; }}
    .two-col {{ display: grid; gap: 18px; grid-template-columns: 1.15fr 0.85fr; }}
    dl {{ display: grid; grid-template-columns: 96px 1fr; gap: 8px 12px; margin: 0; }}
    dt {{ color: #475569; font-weight: 600; }}
    dd {{ margin: 0; }}
    pre {{ white-space: pre-wrap; word-break: break-word; background: #0f172a; color: #e2e8f0; padding: 16px; border-radius: 14px; overflow: auto; }}
    .section-warnings {{ margin-top: 12px; padding: 12px; border-radius: 12px; background: #fff7ed; color: #9a3412; }}
    @media (max-width: 860px) {{ .two-col {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <main>
    <section class=\"hero\">
      <div class=\"status {html.escape(review['review_status'])}\">{html.escape(review['review_status'])}</div>
      <h1>Xiaohongshu written-draft review</h1>
      <p class=\"meta\">输入：{html.escape(review['source_path'])}</p>
      <p>{html.escape(review['summary']['title'])}</p>
      <div class=\"summary-grid\">
        <div><strong>{review['summary']['title_option_count']}</strong><br />标题候选</div>
        <div><strong>{review['summary']['section_count']}</strong><br />正文分段</div>
        <div><strong>{review['summary']['hashtag_count']}</strong><br />推荐话题</div>
        <div><strong>{review['summary']['reference_count']}</strong><br />全局链接</div>
      </div>
    </section>

    <section class=\"panel\">
      <h2>检查清单</h2>
      <ul class=\"checklist\">{_render_checklist_html(review.get('checklist') or [])}</ul>
    </section>

    <div class=\"two-col\">
      <section class=\"panel\">
        <h2>标题面</h2>
        <table>
          <thead>
            <tr><th>#</th><th>标题</th><th>字数</th><th>≤ 软上限</th><th>备注</th></tr>
          </thead>
          <tbody>{_render_title_rows_html(review.get('titles') or [])}</tbody>
        </table>
      </section>
      <section class=\"panel\">
        <h2>重点提醒</h2>
        {_render_warnings_html(review.get('warnings') or [])}
      </section>
    </div>

    <section class=\"panel\">
      <h2>草稿骨架</h2>
      <dl>
        <dt>草稿说明</dt><dd>{html.escape(draft_blocks.get('intro') or '')}</dd>
        <dt>开头模板</dt><dd>{html.escape(draft_blocks.get('opening_template') or '')}</dd>
        <dt>互动收口</dt><dd>{html.escape(draft_blocks.get('interaction_prompt') or '')}</dd>
        <dt>结尾</dt><dd>{html.escape(draft_blocks.get('closing') or '')}</dd>
        <dt>来源说明</dt><dd>{html.escape(draft_blocks.get('source_note') or '')}</dd>
        <dt>话题</dt><dd><div class=\"chips\">{''.join(f'<span class="chip">{html.escape(tag)}</span>' for tag in draft_blocks.get('hashtags') or [])}</div></dd>
      </dl>
    </section>

    <section class=\"panel\">
      <h2>正文分段</h2>
      {_render_sections_html(review.get('sections') or [])}
    </section>

    <section class=\"panel\">
      <h2>可复制全文</h2>
      <pre>{full_draft_text}</pre>
      <p class=\"muted\">hashtags：{html.escape(hashtags)}</p>
    </section>
  </main>
</body>
</html>
"""


def write_review_artifacts(output_dir: str | Path, review: dict[str, Any]) -> dict[str, Any]:
    output_root = Path(output_dir)
    files = {
        "review_json": output_root / "review.json",
        "review_txt": output_root / "review.txt",
        "review_md": output_root / "review.md",
        "index_html": output_root / "index.html",
        "review_manifest_json": output_root / "review_manifest.json",
    }

    _write_json(files["review_json"], review)
    _write_text(files["review_txt"], render_review_text(review))
    _write_text(files["review_md"], render_review_markdown(review))
    _write_text(files["index_html"], render_review_html(review))

    manifest = {
        "schema_version": REVIEW_SCHEMA_VERSION,
        "review_status": review.get("review_status"),
        "source_path": review.get("source_path"),
        "source_name": review.get("source_name"),
        "package_schema_version": review.get("package_schema_version"),
        "summary": review.get("summary"),
        "files": {key: str(path.relative_to(output_root)) for key, path in files.items() if key != "review_manifest_json"},
    }
    _write_json(files["review_manifest_json"], manifest)
    manifest["files"]["review_manifest_json"] = str(files["review_manifest_json"].relative_to(output_root))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a local review bundle from a Xiaohongshu written-draft artifact.")
    parser.add_argument("--input", required=True, help="written draft json, downstream_handoff.json, payload.json, or artifact directory")
    parser.add_argument("--output-dir", required=True, help="Directory for HTML/Markdown/text review artifacts")
    parser.add_argument("--soft-title-limit", type=int, default=DEFAULT_SOFT_TITLE_LIMIT, help="Soft title-length target used for review notes")
    parser.add_argument("--json", action="store_true", help="Print the review manifest as JSON")
    args = parser.parse_args()

    try:
        package, source_path = load_written_draft_package(args.input)
        review = build_review_report(package, source_path, soft_title_limit=max(1, args.soft_title_limit))
        manifest = write_review_artifacts(args.output_dir, review)
    except XHSReviewDemoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        json.dump(manifest, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print(f"Wrote review bundle to {Path(args.output_dir).resolve()}")
        print(f"- HTML: {Path(args.output_dir, manifest['files']['index_html']).resolve()}")
        print(f"- Markdown: {Path(args.output_dir, manifest['files']['review_md']).resolve()}")
        print(f"- Text: {Path(args.output_dir, manifest['files']['review_txt']).resolve()}")
        print(f"- JSON: {Path(args.output_dir, manifest['files']['review_json']).resolve()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
