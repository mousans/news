#!/usr/bin/env python3
"""Minimal local MP4 renderer for news_script_demo video_script artifacts.

This stays intentionally small and honest:
- input: a video_script package, downstream_handoff bundle, payload.json, or artifact directory
- output: a silent MP4 made of timed text slides rendered with ffmpeg
- scope: demo validation for the existing video_script/downstream_handoff contract
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


VIDEO_RENDER_SCHEMA_VERSION = "video-render-demo/v1"
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
DEFAULT_FPS = 30
DEFAULT_PLATFORM = "base"
PLATFORM_CHOICES = ("base", "bilibili", "youtube")
DEFAULT_TITLE_WRAP = 16
DEFAULT_BODY_WRAP = 20
DEFAULT_MAX_TITLE_LINES = 3
DEFAULT_MAX_BODY_LINES = 4

SEGMENT_TYPE_LABELS = {
    "opening": "开场",
    "story": "事件",
    "closing": "收尾",
}

ROLE_LABELS = {
    "hook": "钩子",
    "setup": "铺垫",
    "headline": "标题",
    "detail": "细节",
    "proof": "证据",
    "wrap": "收束",
    "sources": "来源",
}

COLOR_BY_SEGMENT_TYPE = {
    "opening": "#0f172a",
    "story": "#111827",
    "closing": "#062c30",
}

ACCENT_BY_ROLE = {
    "hook": "#38bdf8",
    "setup": "#7dd3fc",
    "headline": "#60a5fa",
    "detail": "#c084fc",
    "proof": "#34d399",
    "wrap": "#f59e0b",
    "sources": "#fbbf24",
}


@dataclass
class RenderClip:
    clip_index: int
    segment_id: str
    segment_type: str
    beat_id: str
    role: str
    duration_sec: float
    header_text: str
    title_text: str
    body_text: str
    footer_text: str
    background_color: str
    accent_color: str


class VideoRenderDemoError(RuntimeError):
    """Raised when input/video rendering cannot be resolved."""


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _normalize_compare(text: str | None) -> str:
    clean = (text or "").strip()
    clean = re.sub(r"\s+", "", clean)
    clean = re.sub(r"[，。；;:：！？!?、｜|\-—_（）()【】\[\]·]+", "", clean)
    return clean.lower()


def _sameish(a: str | None, b: str | None) -> bool:
    na = _normalize_compare(a)
    nb = _normalize_compare(b)
    return bool(na and nb and (na == nb or na in nb or nb in na))


def _clean_text(text: str | None) -> str:
    out = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    out = re.sub(r"[\t\f\v]+", " ", out)
    out = re.sub(r"\u200b+", "", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = re.sub(r" {2,}", " ", out)
    return out.strip()


def wrap_display_text(text: str | None, width: int, *, max_lines: int) -> str:
    clean = _clean_text(text)
    if not clean:
        return ""

    raw_lines: list[str] = []
    for paragraph in clean.splitlines():
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        while len(paragraph) > width:
            chunk = paragraph[:width]
            split_at = max(chunk.rfind(sep) for sep in "，。；;:：！？!?、｜| ")
            if split_at >= max(4, width // 2):
                raw_lines.append(paragraph[: split_at + 1].strip())
                paragraph = paragraph[split_at + 1 :].strip()
            else:
                raw_lines.append(paragraph[:width].strip())
                paragraph = paragraph[width:].strip()
        if paragraph:
            raw_lines.append(paragraph)

    if not raw_lines:
        return ""
    if len(raw_lines) <= max_lines:
        return "\n".join(raw_lines)

    clipped = raw_lines[:max_lines]
    clipped[-1] = clipped[-1].rstrip("，。；;:：！？!?、")
    if not clipped[-1].endswith("…"):
        clipped[-1] += "…"
    return "\n".join(clipped)


def _choose_package_from_object(payload: dict[str, Any]) -> dict[str, Any] | None:
    if payload.get("schema_version") == "video-script/v1":
        return payload
    if payload.get("schema_version") == "downstream-handoff/v1":
        return (((payload.get("branches") or {}).get("video_script") or {}).get("package")) or None
    if isinstance(payload.get("video_script"), dict):
        return payload["video_script"]
    handoff = payload.get("downstream_handoff") or {}
    return (((handoff.get("branches") or {}).get("video_script") or {}).get("package")) or None


def load_video_script_package(input_path: str | Path) -> tuple[dict[str, Any], Path]:
    path = Path(input_path)
    if path.is_dir():
        direct_branch = path / "branches" / "video_script.json"
        if direct_branch.exists():
            payload = _read_json(direct_branch)
            package = _choose_package_from_object(payload)
            if package:
                return package, direct_branch
            if payload.get("schema_version") == "video-script/v1":
                return payload, direct_branch

        manifest_path = path / "manifest.json"
        if manifest_path.exists():
            manifest = _read_json(manifest_path)
            video_branch_rel = ((manifest.get("files") or {}).get("video_branch_json"))
            if video_branch_rel:
                candidate = path / video_branch_rel
                if candidate.exists():
                    payload = _read_json(candidate)
                    package = _choose_package_from_object(payload)
                    if package:
                        return package, candidate
                    if payload.get("schema_version") == "video-script/v1":
                        return payload, candidate

        for candidate_name in ("downstream_handoff.json", "payload.json"):
            candidate = path / candidate_name
            if candidate.exists():
                payload = _read_json(candidate)
                package = _choose_package_from_object(payload)
                if package:
                    return package, candidate

        raise VideoRenderDemoError(f"no video_script-compatible artifact found under directory: {path}")

    payload = _read_json(path)
    package = _choose_package_from_object(payload)
    if not package:
        raise VideoRenderDemoError(f"input does not contain a video_script package: {path}")
    return package, path


def ordered_video_segments(video_script: dict[str, Any]) -> list[dict[str, Any]]:
    segments: dict[str, dict[str, Any]] = {}
    for candidate in (
        video_script.get("opening_segment"),
        *(video_script.get("story_segments") or []),
        video_script.get("closing_segment"),
    ):
        if isinstance(candidate, dict) and candidate.get("segment_id"):
            segments[candidate["segment_id"]] = candidate

    order = list(video_script.get("assembly_order") or [])
    if order:
        ordered = [segments[segment_id] for segment_id in order if segment_id in segments]
        if ordered:
            return ordered
    return list(segments.values())


def resolve_beat_duration(segment: dict[str, Any], beat: dict[str, Any], platform: str) -> float:
    base_duration = float((((beat.get("timing") or {}).get("estimated_duration_sec")) or 1.2))
    if platform == "base":
        return round(max(0.8, base_duration), 1)

    platform_segment = ((segment.get("platform_pacing") or {}).get(platform)) or {}
    for override in platform_segment.get("beat_overrides") or []:
        if override.get("beat_id") != beat.get("beat_id"):
            continue
        target_duration = (((override.get("target_timing") or {}).get("estimated_duration_sec")) or base_duration)
        return round(max(0.8, float(target_duration)), 1)
    return round(max(0.8, base_duration), 1)


def _build_body_text(segment: dict[str, Any], beat: dict[str, Any], title_text: str) -> str:
    body_parts: list[str] = []

    on_screen_text = _clean_text(beat.get("on_screen_text"))
    if on_screen_text and not _sameish(on_screen_text, title_text):
        body_parts.append(on_screen_text)

    subtitle_groups = beat.get("subtitle_groups") or []
    subtitle_text = "\n".join(group.get("text", "").strip() for group in subtitle_groups if group.get("text"))
    subtitle_text = _clean_text(subtitle_text)
    if subtitle_text and not _sameish(subtitle_text, title_text) and not any(_sameish(subtitle_text, part) for part in body_parts):
        body_parts.append(subtitle_text)

    voiceover = _clean_text(beat.get("voiceover"))
    if not body_parts and voiceover and not _sameish(voiceover, title_text):
        body_parts.append(voiceover)

    editorial_focus = _clean_text(segment.get("editorial_focus"))
    if editorial_focus and not _sameish(editorial_focus, title_text) and not any(_sameish(editorial_focus, part) for part in body_parts):
        body_parts.append(editorial_focus)

    return "\n\n".join(body_parts[:2])


def build_render_plan(video_script: dict[str, Any], *, platform: str = DEFAULT_PLATFORM) -> dict[str, Any]:
    if platform not in PLATFORM_CHOICES:
        raise ValueError(f"unsupported platform: {platform}")

    clips: list[RenderClip] = []
    ordered_segments = ordered_video_segments(video_script)
    total_clips = sum(len(segment.get("beats") or []) for segment in ordered_segments)

    clip_index = 0
    for segment in ordered_segments:
        segment_type = segment.get("segment_type") or "story"
        background_color = COLOR_BY_SEGMENT_TYPE.get(segment_type, COLOR_BY_SEGMENT_TYPE["story"])
        for beat in segment.get("beats") or []:
            role = beat.get("role") or "detail"
            accent_color = ACCENT_BY_ROLE.get(role, "#93c5fd")
            title_source = (
                segment.get("headline")
                if role in {"setup", "detail", "proof", "sources"} and segment.get("headline")
                else beat.get("on_screen_text") or segment.get("headline") or beat.get("voiceover") or beat.get("beat_id") or ""
            )
            title_text = wrap_display_text(title_source, DEFAULT_TITLE_WRAP, max_lines=DEFAULT_MAX_TITLE_LINES)
            body_text = wrap_display_text(_build_body_text(segment, beat, title_text), DEFAULT_BODY_WRAP, max_lines=DEFAULT_MAX_BODY_LINES)
            duration_sec = resolve_beat_duration(segment, beat, platform)
            header_text = f"片段 {clip_index + 1}/{max(1, total_clips)} · {SEGMENT_TYPE_LABELS.get(segment_type, segment_type)} · {ROLE_LABELS.get(role, role)}"
            footer_bits = [segment.get("segment_id") or "", f"{duration_sec:.1f}s"]
            source_labels = segment.get("source_labels") or []
            if source_labels:
                footer_bits.insert(1, "来源：" + "、".join(source_labels[:2]))
            footer_text = " ｜ ".join(bit for bit in footer_bits if bit)
            clips.append(RenderClip(
                clip_index=clip_index,
                segment_id=segment.get("segment_id") or f"segment-{clip_index + 1}",
                segment_type=segment_type,
                beat_id=beat.get("beat_id") or f"beat-{clip_index + 1}",
                role=role,
                duration_sec=duration_sec,
                header_text=header_text,
                title_text=title_text,
                body_text=body_text,
                footer_text=footer_text,
                background_color=background_color,
                accent_color=accent_color,
            ))
            clip_index += 1

    expected_duration_sec = round(sum(clip.duration_sec for clip in clips), 1)
    return {
        "schema_version": VIDEO_RENDER_SCHEMA_VERSION,
        "platform": platform,
        "aspect_ratio": video_script.get("aspect_ratio") or "16:9",
        "target_platforms": list(video_script.get("target_platforms") or []),
        "clip_count": len(clips),
        "expected_duration_sec": expected_duration_sec,
        "clips": [asdict(clip) for clip in clips],
    }


def choose_fontfile(explicit_font: str | None = None) -> str:
    candidates: list[str] = []
    if explicit_font:
        candidates.append(explicit_font)
    fc_match = shutil.which("fc-match")
    if fc_match:
        for family in ("Noto Sans CJK SC", "Noto Serif CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP"):
            result = subprocess.run(
                [fc_match, family, "-f", "%{file}\n"],
                check=False,
                capture_output=True,
                text=True,
            )
            matched = result.stdout.strip()
            if matched:
                candidates.append(matched)
    candidates.extend([
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ])
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(Path(candidate))
    raise VideoRenderDemoError("no usable font file found for ffmpeg drawtext")


def _escape_filter_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def render_clip(clip: RenderClip, *, width: int, height: int, fps: int, fontfile: str, work_dir: Path) -> Path:
    clip_dir = work_dir / f"clip-{clip.clip_index:03d}"
    clip_dir.mkdir(parents=True, exist_ok=True)

    header_path = clip_dir / "header.txt"
    title_path = clip_dir / "title.txt"
    body_path = clip_dir / "body.txt"
    footer_path = clip_dir / "footer.txt"
    output_path = clip_dir / "clip.mp4"

    _write_text(header_path, clip.header_text)
    _write_text(title_path, clip.title_text or " ")
    _write_text(body_path, clip.body_text or " ")
    _write_text(footer_path, clip.footer_text)

    vf = ",".join([
        f"drawbox=x=0:y=0:w=iw:h=ih:color={clip.background_color}:t=fill",
        f"drawbox=x=40:y=40:w={width - 80}:h=90:color=#0b1120@0.42:t=fill",
        f"drawbox=x=40:y=160:w={width - 80}:h=340:color=#0b1120@0.30:t=fill",
        f"drawbox=x=40:y={height - 120}:w={width - 80}:h=70:color=#0b1120@0.42:t=fill",
        f"drawbox=x=40:y=40:w=18:h=90:color={clip.accent_color}:t=fill",
        (
            "drawtext="
            f"fontfile='{_escape_filter_value(fontfile)}':"
            f"textfile='{_escape_filter_value(str(header_path))}':"
            "fontcolor=white:fontsize=32:x=70:y=68:line_spacing=10"
        ),
        (
            "drawtext="
            f"fontfile='{_escape_filter_value(fontfile)}':"
            f"textfile='{_escape_filter_value(str(title_path))}':"
            "fontcolor=white:fontsize=64:x=(w-text_w)/2:y=210:line_spacing=18"
        ),
        (
            "drawtext="
            f"fontfile='{_escape_filter_value(fontfile)}':"
            f"textfile='{_escape_filter_value(str(body_path))}':"
            "fontcolor=#dbe4ee:fontsize=34:x=(w-text_w)/2:y=395:line_spacing=14"
        ),
        (
            "drawtext="
            f"fontfile='{_escape_filter_value(fontfile)}':"
            f"textfile='{_escape_filter_value(str(footer_path))}':"
            "fontcolor=#cbd5e1:fontsize=28:x=70:y=h-95:line_spacing=10"
        ),
    ])

    command = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={clip.background_color}:s={width}x{height}:d={clip.duration_sec}:r={fps}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)
    return output_path


def ffprobe_summary(path: Path) -> dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return {}
    payload = json.loads(result.stdout)
    format_info = payload.get("format") or {}
    streams = payload.get("streams") or []
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    return {
        "duration_sec": round(float(format_info.get("duration") or 0.0), 2) if format_info.get("duration") else None,
        "size_bytes": int(format_info.get("size") or 0) if format_info.get("size") else None,
        "bit_rate": int(format_info.get("bit_rate") or 0) if format_info.get("bit_rate") else None,
        "codec_name": video_stream.get("codec_name"),
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
        "avg_frame_rate": video_stream.get("avg_frame_rate"),
    }


def render_video(
    video_script: dict[str, Any],
    *,
    output_dir: str | Path,
    platform: str = DEFAULT_PLATFORM,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    fontfile: str | None = None,
    source_path: str | Path | None = None,
) -> dict[str, Any]:
    output_root = Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    work_dir = output_root / "work"
    clips_dir = work_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    chosen_font = choose_fontfile(fontfile)
    render_plan = build_render_plan(video_script, platform=platform)
    if not render_plan["clips"]:
        raise VideoRenderDemoError("video_script does not contain any beats to render")
    _write_json(output_root / "render_plan.json", render_plan)

    clip_paths: list[Path] = []
    for clip_payload in render_plan["clips"]:
        clip = RenderClip(**clip_payload)
        clip_path = render_clip(clip, width=width, height=height, fps=fps, fontfile=chosen_font, work_dir=clips_dir)
        clip_paths.append(clip_path)

    concat_path = work_dir / "concat.txt"
    concat_lines = [f"file '{path.resolve()}'" for path in clip_paths]
    _write_text(concat_path, "\n".join(concat_lines) + "\n")

    output_video = output_root / "video_demo.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_path),
            "-c",
            "copy",
            str(output_video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    manifest = {
        "schema_version": VIDEO_RENDER_SCHEMA_VERSION,
        "input": str(source_path) if source_path else None,
        "output_video": str(output_video),
        "render_plan": str(output_root / "render_plan.json"),
        "platform": platform,
        "dimensions": {"width": width, "height": height, "fps": fps},
        "fontfile": chosen_font,
        "clip_count": render_plan["clip_count"],
        "expected_duration_sec": render_plan["expected_duration_sec"],
        "ffprobe": ffprobe_summary(output_video),
        "clips": [str(path) for path in clip_paths],
        "work_dir": str(work_dir),
    }
    _write_json(output_root / "render_manifest.json", manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Render a minimal local MP4 from news_script_demo video_script artifacts.")
    parser.add_argument("--input", required=True, help="video_script.json, downstream_handoff.json, payload.json, or an artifact directory")
    parser.add_argument("--output-dir", required=True, help="Directory for the generated MP4 and render manifest")
    parser.add_argument("--platform", default=DEFAULT_PLATFORM, choices=list(PLATFORM_CHOICES), help="Which timing profile to use")
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS)
    parser.add_argument("--fontfile", help="Optional explicit font file for ffmpeg drawtext")
    args = parser.parse_args()

    video_script, source_path = load_video_script_package(args.input)
    manifest = render_video(
        video_script,
        output_dir=args.output_dir,
        platform=args.platform,
        width=args.width,
        height=args.height,
        fps=args.fps,
        fontfile=args.fontfile,
        source_path=source_path,
    )
    json.dump(manifest, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
