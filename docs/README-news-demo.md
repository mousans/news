# 热点新闻自动收集 demo

一个**最小可运行**的小 demo，用来验证：是否可以自动收集偏 **军事 / 地缘政治 / 政治** 的热点新闻，并输出成更适合下游消费的 **事件级对象**，而不是直接把单条 news item 当成最终结果。

当前链路已经分成两层：

1. **上游**：`news_demo.py` 产出 `event` / `event_card`
2. **下游**：`news_script_demo.py` 把同一份事件对象分流成两种内容模式
   - `spoken`：更适合 **B 站 / YouTube** 的口播新闻稿
   - `written`：更适合 **小红书** 的正式书面热点稿

---

## 设计原则

- 只用 **公开 RSS / 公开网页**
- 只依赖 **Python 标准库**
- 继续保持 **小步、可运行、可解释**
- 不做大工程重写，尽量复用已有 item scoring / cluster 逻辑
- 当前目标不是完美事件抽取，而是先把“**事件对象层** + **双下游输出层**”跑通

---

## 当前方案

### 上游：`news_demo.py`

做的事情：

1. 从 Google News RSS 搜索源抓近 1 天相关新闻
2. 补少量直链 RSS 源（当前有 NYT / BBC politics/world）
3. 对标题和摘要做轻量主题分类：`military / geopolitics / politics`
4. 使用两段式候选机制：
   - **第一段：准入筛选**
     - `relevance_score >= min_rel`
     - `heat_score >= min_heat`
   - **第二段：候选内排序**
     - `rank_score = heat_score + relevance_score`
5. 先对 news items 做**事件级聚类**
6. 把每个 cluster 提升为一个 **event object**
7. 基于 event object 生成一个更适合下游消费的 **event card**
8. 可选对 top N event representative 抓一层内容素材（summary / page_description / article_text）

### 下游：`news_script_demo.py`

输入不变，仍然吃上游的 `event` / `event_card`；但输出现在明确分成两条内容路径：

- `spoken` 模式：强调开场 hook、口播节奏、视频解说感
- `written` 模式：强调书面标题、导语、正文分节、来源备注

这意味着：

- **同一组事件数据，不再只生成一种统一脚本**
- 而是可以根据平台直接切到不同表达结构

---

## 上游输出结构：event / event_card

JSON 输出顶层：

```json
{
  "count": 10,
  "events": [...],
  "config": {
    "output_object": "event",
    "card_layer": "event_card"
  }
}
```

每个 event 当前至少包含：

- `event_id`
- `event_title`
- `category`
- `topics_active`
- `heat_score`
- `relevance_score`
- `representative_title`
- `representative_url`
- `member_count`
- `source_count`
- `summary_material`
- `content_material`（如果启用 `--fetch-top-content`）
- `members`
- `event_card`

每个 `event_card` 当前至少尝试包含：

- `event_title`
- `what_happened`
- `summary`
- `primary_sources`
- `member_count`
- `source_count`
- `heat_score`
- `relevance_score`
- `representative_title`
- `representative_url`
- `raw_members`

---

## 下游输出模式

## 1) spoken 模式（B 站 / YouTube）

用途：做口播新闻、视频旁白、主播串词底稿。

结构特征：

- `script_title`
- `hook`
- `opening`
- `main_sections`
  - `section_title`
  - `angle`
  - `narration`
  - `key_points`
  - `references`
- `closing`
- `source_note`

风格目标：

- 标题更像视频题面
- 开头先抓重点
- 每段更适合直接念出来
- 节奏感强于书面完整性

### spoken 命令

```bash
python3 news_script_demo.py --limit 5 --script-limit 3
```

或显式写：

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --mode spoken
```

### spoken 文本输出示意

```text
口播标题：口播热点速览｜美国批准台湾导弹方案等3条
开场钩子：今天这波热点，先盯住美国批准台湾导弹方案，另外还有2条进展也很关键。
开场导语：下面用口播方式，快速过一遍这一轮军事、地缘政治热点。这版内容更偏视频解说节奏，适合继续改成 B 站或 YouTube 的旁白稿。
主体段落：
- 第1条｜美国批准台湾导弹方案
  事件角度：美国在中国施压背景下批准面向台湾的导弹方案。
  口播稿：先看第1条。美国批准台湾导弹方案。目前这一事件聚合了2条相关报道，来源数为2个，热度还在持续跟进中。
```

---

## 2) written 模式（小红书）

用途：做热点简报、正式图文文案、较清爽的书面表达。

结构特征：

- `title`
- `intro`
- `body_sections`
  - `section_title`
  - `intro`
  - `body`
  - `key_points`
  - `references`
- `closing`
- `source_note`

风格目标：

- 标题更像一篇书面热点稿
- 先有导语，再进入正文分节
- 每节偏信息整理，不追求口播腔
- 适合继续改写成小红书正式文案

### written 命令

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --mode written
```

### written 文本输出示意

```text
书面标题：美国批准台湾导弹方案等3条热点梳理
导语：本文根据当前聚合到的军事、地缘政治事件卡片整理，共选出3条值得关注的热点，按事件进展、热度和来源覆盖情况做简要梳理。
正文：
- 1. 美国批准台湾导弹方案
  简介：美国在中国施压背景下批准面向台湾的导弹方案。
  正文：事件类别：军事；热度 29；相关性 38。当前事件聚合了2条相近报道，覆盖2个来源；核心来源包括路透社、美联社。代表性标题：美国批准台湾导弹方案。
```

---

## 运行方式

### 1) 先看事件层 / event_card 层

```bash
python3 news_demo.py --limit 10
python3 news_demo.py --limit 10 --topics military
python3 news_demo.py --limit 10 --topics politics --min-rel 30 --min-heat 10 --fetch-top-content 3
python3 news_demo.py --limit 10 --topics military,politics --json
```

### 2) 再把 event / event_card 转成脚本层

#### 口播稿（默认）

```bash
python3 news_script_demo.py --limit 5 --script-limit 3
```

#### 书面稿

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --mode written
```

#### spoken JSON

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --json
```

#### written JSON

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --mode written --json
```

#### 直接落盘成下游可消费文件包

当下游不想只接 stdout，而是希望直接拿文件时，可以加：

```bash
python3 news_script_demo.py --limit 5 --script-limit 3 --json \
  --output-dir tmp/news-script-artifacts
```

会稳定写出：

- `payload.json`：当前主输出 payload
- `payload.txt`：当前主输出的可读文本版
- `downstream_handoff.json`：统一 handoff 包
- `event_bridge.json`：按 `event_id` 对齐的 branch bridge
- `branches/xiaohongshu_written_draft.json`
- `branches/video_script.json`
- `manifest.json`：文件索引和 schema 概览

这样小红书草稿链路和视频链路就不用再从 stdout 里临时拆 JSON。

### 基于现有 `video_script` contract 直接渲染本地 MP4 demo

现在额外有一个最小本地渲染脚本：`video_render_demo.py`。

它不会改上游 contract，只是消费已经落盘的 `video_script` / `downstream_handoff` / `payload`，用 ffmpeg 生成一个**静音文字卡片 MP4**，用来验证：

- `video_script` 的 beat 顺序是否足够稳定
- beat / segment timing 是否已经能驱动一个最小视频生成器
- 下游是否可以不再从整段口播稿反拆结构

示例：

```bash
python3 news_script_demo.py --limit 5 --script-limit 2 --json \
  --output-dir tmp/news-script-artifacts

python3 video_render_demo.py \
  --input tmp/news-script-artifacts \
  --output-dir tmp/news-video-demo \
  --platform bilibili
```

会输出：

- `video_demo.mp4`：最小本地视频成品
- `render_plan.json`：按 beat 展开的渲染计划
- `render_manifest.json`：渲染参数、clip 列表、ffprobe 摘要
- `work/`：中间 clip 与 concat 清单，方便 debug

当前刻意保持 demo 级：

- 只有文字卡片，没有真实素材检索
- 默认无旁白音频
- 主要验证 contract + timing 能不能直接驱动 ffmpeg 渲染

### 基于现有 `written_draft` contract 直接生成本地 review 包

现在还额外有一个最小本地 review 脚本：`xhs_review_demo.py`。

它同样不改上游 contract，只消费已经落盘的 `written_draft` / `downstream_handoff` / `payload`，输出一个**review 友好的本地文件包**，让人在没有登录 / 发布链路的情况下也能先看：

- 推荐标题和标题候选是否够短、够分化
- opening / interaction / closing 是否已经成骨架
- 每段正文的 hook / angle / support / follow 是否有明显重复
- 当前草稿是否已经到了“值得人工 review 和继续润色”的状态

示例：

```bash
python3 news_script_demo.py --limit 5 --script-limit 2 --mode written --json \
  --output-dir tmp/news-script-artifacts

python3 xhs_review_demo.py \
  --input tmp/news-script-artifacts \
  --output-dir tmp/xhs-review-demo
```

会输出：

- `index.html`：本地静态 review 页面
- `review.md`：适合 diff / 复制到笔记里的 Markdown 摘要
- `review.txt`：纯文本 review 摘要
- `review.json`：结构化 review 数据
- `review_manifest.json`：review 包索引

当前也刻意保持 demo 级：

- 不接任何真实登录 / 发布动作
- 只做本地 review ergonomics，不宣称已经 publish-ready
- 用软规则标出问题（比如标题过长、段内句子重复），方便下一刀继续改生成质量

---

## 翻译稳定性开关

为了避免 `news_script_demo.py` 在演示时因为外部翻译接口慢、超时、被限流而卡住，当前把翻译底稿链路改成了**默认本地快速模式**：

- 默认：`--translation-mode local`
  - 不访问外部翻译接口
  - 仍保留“翻译底稿 + 轻改写”链路，只是底稿先用本地 glossary/rule fallback 生成
- 需要更强翻译时，可显式打开：`--translation-mode hybrid` 或 `--translation-mode remote`
- 远端调用受硬限制：
  - `--translation-remote-limit`
  - `--translation-budget-ms`
  - `--translation-remote-timeout`
- 新增本地持久缓存：重复标题/摘要不会每次重打外部接口

示例：

```bash
python3 news_script_demo.py --limit 5 --script-limit 3

python3 news_script_demo.py \
  --limit 5 \
  --script-limit 3 \
  --mode written \
  --translation-mode hybrid \
  --translation-remote-limit 2 \
  --translation-budget-ms 1500 \
  --translation-remote-timeout 0.7
```

---

## 本次改造的价值

### 1) 下游输出真正分流了

现在不再是“一份统一脚本硬适配多个平台”，而是：

- B 站 / YouTube 走 `spoken`
- 小红书走 `written`

### 2) 上游 event / event_card 保持稳定

事件聚类、事件对象、事件卡片这条主干没有被拆坏，下游只是在消费层做模式分流。

### 3) 测试可以分别验证两条路径

当前测试已覆盖：

- spoken 模式 JSON / 文本结构
- written 模式 JSON / 文本结构
- section 在两种模式下的真实差异
- source note 与标题兜底逻辑仍然有效

---

## 明显局限

- 仍然高度依赖 RSS，尤其 Google News RSS
- 事件聚类仍是启发式规则，不是严格事件抽取系统
- 中文表达虽然已做双模式拆分，但仍可能有少量措辞生硬
- written 模式当前只是“正式书面稿骨架”，还不是最终的小红书爆款文风
- spoken 模式当前更像“可直接继续改写的口播底稿”，还不是成品主播稿
- `primary_sources` 目前只是代表性抽取，不是严格 source ranking
- 正文抓取仍会遇到 403 / 反爬 / 聚合链接解码问题

---

## 如果后续继续演进

最自然的下一步：

1. 给 spoken 模式补更强的 hook / 转场 / 收束句模板
2. 给 written 模式补更稳的标题风格和段落压缩规则
3. 在 `event_card` 上补时间、地点、关键方、冲突点/看点
4. 进一步把 spoken / written 接到视频生成、小红书文案模板层
