# news

A public-safe export of the workspace's news/media automation project, focused on a practical path toward:

**hot news collection -> event cards -> Bilibili-oriented spoken script -> local video demo -> publish-ready draft package**

This repo is intentionally kept narrower than the private workspace version:
- includes project code, tests, and public-facing docs
- excludes private notes, memory, todos, chat exports, credentials, and local operator state

## Included scripts

- `news_demo.py` — collect public RSS/news feeds and build event/event-card objects
- `news_script_demo.py` — turn event cards into downstream outputs
  - `spoken`: Bilibili/YouTube oriented oral script
  - `written`: Xiaohongshu oriented written draft
- `video_render_demo.py` — render the `video_script` package into a minimal local MP4 demo using ffmpeg
- `xhs_review_demo.py` — render a local review bundle for written drafts

## Why this repo exists

The current main execution line is not a generic AI demo. It is a practical media-automation project aimed at real value:

**Bilibili hot-news content automation**

The current MVP direction is:
1. collect hot news
2. cluster into events / event cards
3. generate a Bilibili-usable spoken draft
4. generate a local video demo or publish bundle
5. move toward Bilibili draft upload / semi-automated publishing

## Quick start

Requirements:
- Python 3.11+
- `ffmpeg` for local video demo rendering

### 1) Collect event cards

```bash
python3 news_demo.py --limit 10
python3 news_demo.py --limit 10 --topics military,politics --json
```

### 2) Generate downstream scripts

Spoken / Bilibili-oriented:

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --mode spoken
```

Written / Xiaohongshu-oriented:

```bash
python3 news_script_demo.py --limit 5 --script-limit 2 --mode written
```

Write a stable artifact bundle:

```bash
python3 news_script_demo.py --limit 5 --script-limit 2 --json --output-dir tmp/news-script-artifacts
```

### 3) Render local MP4 demo

```bash
python3 video_render_demo.py --input tmp/news-script-artifacts --output-dir tmp/news-video-demo --platform bilibili
```

### 4) Generate written-draft review bundle

```bash
python3 xhs_review_demo.py --input tmp/news-script-artifacts --output-dir tmp/xhs-review-demo
```

## Tests

```bash
python3 -m unittest tests.test_news_demo tests.test_news_script_demo tests.test_video_render_demo tests.test_xhs_review_demo
```

## Docs

- `docs/BILIBILI-AUTOMATION-PLAN.md` — current execution plan for the Bilibili automation line
- `docs/SCORING-event-match-v1.md` — event matching scoring notes
- `docs/README-news-demo.md` — longer design notes for the news/event/script pipeline

## Notes

This is a public export of a larger private workspace. Public pushes should continue to keep private operator files out of scope.
