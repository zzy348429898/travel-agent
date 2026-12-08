---
name: trip-planner
description: '旅行规划主流程。用户要做旅游计划、安排几日游、排行程/路线、自驾游、改行程、把行程推到手机高德时使用。串联同程程心（tc-chengxin，交通/酒店/门票实时资源）与高德地图 MCP（amap-maps，POI/天气/路线），产出唯一的 Markdown 行程文件：每段路程带高德导航链接，驾车段统计高速费。'
description_zh: '旅行规划：需求收集 → 资源查询 → 逐日编排 → 测算路程与高速费 → 校验 → 交付 Markdown 行程'
version: '1.1.0'
---

# 旅行规划 Skill

把用户的一句"想去 X 玩几天"变成一份 **Markdown 行程**：每个点有坐标、营业时间，每段路程有耗时和一键打开高德 App 的导航链接，自驾/打车段算清高速费。

## 交付硬性要求

1. **只输出 Markdown 产物**。行程文件只有 `outputs/<行程目录>/<行程标题>.md`（另保留 `itinerary.json` 作为可修改的数据源）。不生成 HTML、PNG、二维码图片，不调用 `present_files` 展示 HTML。
2. **每段路程都有导航链接**。相邻两站之间（含酒店 ↔ 首末站、自驾大交通）都要有"🧭 导航：上一站 → 下一站"链接，点开直接进高德 App 路线规划，方式与该段一致（步行/骑行/公交/驾车）。由渲染脚本根据坐标自动生成，前提是每个点都有坐标。
3. **统计高速费**。所有 `driving` 段、所有 20 km 以上的 `taxi` 段、所有自驾大交通，都要用 `scripts/drive_cost.py` 查过路费并写入 JSON；Markdown 里逐段显示、单列「高速费用」表并计入预算。

## 数据分工

| 数据 | 来源 | 说明 |
| --- | --- | --- |
| 大交通（机票/火车/汽车）、酒店、景区门票、度假产品 | 同程程心 `tc-chengxin` Skill | 实时价格和预订链接，展示受其输出契约约束 |
| 景点发现（候选从哪来） | 先验知识 + `WebSearch`/`WebFetch` + 同程 `scenery-query.js` + 高德榜单 | 由 `poi-scout` 四路发现、交叉打分 |
| POI 坐标、评分、营业时间、人均、周边餐饮（核实） | 高德 `amap-maps` MCP | `maps_text_search` / `maps_around_search` / `maps_search_detail` |
| 天气 | 高德 `maps_weather` | 只有今天起 4 天预报 |
| 步行/骑行/公交的距离与耗时 | 高德 `maps_distance` / `maps_direction_*` | |
| 驾车距离、耗时与**高速费** | `scripts/drive_cost.py` | 高德 Web 服务 v5 驾车接口；MCP 的 `maps_direction_driving` 不返回过路费 |
| 导航链接 | 渲染脚本自动生成 | 高德官方 URI API `uri.amap.com/navigation` |
| 整条行程导入高德 | 高德 `maps_schema_personal_map` | 返回 `amapuri://` 行程卡链接，写进 Markdown |

开始之前确认 `AGENTS.md`「开工前自检」已在本对话做过且两项都通过；没做就先做。

参考文档（按需读取，不要一次全读）：

- `references/connector-setup.md`：同程、高德连接器的配置指引（自检不通过时原样发给用户）

- `references/intake.md`：需求字段、默认值、追问话术
- `references/planning-rules.md`：节奏、时段、餐饮、天气、自驾与高速费规则
- `references/amap-tools.md`：高德工具、过路费脚本、导航链接与已知的坑
- `references/chengxin.md`：同程程心调用方式与输出契约要点
- `references/itinerary-schema.md`：行程 JSON 结构（渲染脚本的输入）
- `assets/example-itinerary.json`：完整示例（杭州 2 日自驾）

## 0. 意图分流

| 用户说法 | 走法 |
| --- | --- |
| 只问单项资源："明天北京到上海的高铁""外滩附近酒店" | 直接按 `tc-chengxin` Skill 执行，不进入本流程 |
| 只问天气、附近有什么吃的 | 直接调高德对应工具回答 |
| 只问"A 到 B 开车多久、过路费多少" | 直接运行 `drive_cost.py`，回答距离、耗时、高速费、收费道路，附一条导航链接 |
| "帮我规划 / 安排 X 天 / 自由行 / 自驾游 / 排个路线" | 完整流程 1 → 6 |
| "改一下：第二天换成… / 加个点 / 太累了" | 第 7 节：修改已有行程 |
| "推到手机 / 导入高德" | 第 6.3 节 |

## 1. 需求收集

按 `references/intake.md` 提取字段。**必需字段只有两个：目的地、天数（或起止日期）**。缺必需字段时用一句话追问，并把能推断的默认值一并列出让用户确认，例如：

> 去杭州玩几天？我先按「2 位成人、常规节奏、中等预算、地铁+打车、住西湖附近」来排，有不一样的告诉我。

用户提到"自驾/开车/租车"时，`local_mode=driving`，并确认出发城市（用于算往返高速费）。其他字段用默认值，在交付时写进"规划假设"。不要连环追问超过一轮。

## 2. 锚点资源（同程程心）

先定下大交通和住宿，它们决定每天的起止时间和出发点。

1. 用户给了出发地且需要大交通或酒店时，按 `tc-chengxin` Skill 调用**一次** `travel-query.js`（规划类意图，不要拆成多个脚本）；只要酒店或只要交通时改用 `hotel-query.js` / `train-query.js` / `flight-query.js`。参数与 `--extra` 规则见 `references/chengxin.md`。
2. 自驾用户不查同程大交通，只查酒店；往返路程在第 4 步用 `drive_cost.py` 算。
3. 用户说"不用管交通和住宿"时跳过本节。
4. 同程脚本会自带 HTML，按 `references/chengxin.md` 把 HTML 输出到临时目录，只把 `markdown` 字段**逐字**存成 `outputs/<行程目录>/同程-<类型>.md`，并在对话中原样输出。

**两轮还是一轮：**

- 默认两轮：本轮输出同程结果，请用户选定班次与酒店（或回复"你帮我选"）。下一轮再做第 3–6 步。
- 用户要"一次给全"时一轮完成：按"抵达最早的合理班次 + 评分最高且在推荐住宿区的酒店"自动选择，并在假设里写明。

同程未连接或令牌失效：按 `AGENTS.md`「开工前自检」的不通过流程处理，停下来给用户发 `references/connector-setup.md` 中的同程小节。用户明确说"先不配"才继续，此时大交通和酒店写"待定"，不编造价格。网关临时失败（令牌正常但请求报错）时不用停，原样输出脚本错误，其余部分照常规划。

## 3. 目的地调研（多源发现 + 高德核实）

1. `maps_weather(city)`：行程日期落在今天起 4 天内的，记录逐日天气；超出范围写"出发前 3 天再看预报"。
2. 确定住宿基点 `base`：已选酒店用其坐标；未选则 `maps_geo` 解析推荐住宿区。**`base` 必须有坐标**，它是每天首段、末段导航链接的起终点。
3. **景点发现（最重要的一步）**：不要只用高德搜索结果。景点要从先验知识、网络搜索、同程景区、高德榜单四路发现，交叉比对后再核实，方法见 `.workbuddy/agents/poi-scout.md`。分两阶段：
   - 派发方式：按 `AGENTS.md`「子智能体」一节，`Agent` 工具 + `subagent_type="general-purpose"`，prompt 开头让它先读 `.workbuddy/agents/poi-scout.md`；任务输入第一行写 `mode=city` 或 `mode=area`，其余按 `poi-scout.md`「输入」一节逐项写全（子智能体看不到主对话）。
   - **阶段 A · 全城发现**：派发 1 个 `poi-scout`，`mode=city`，写清城市、日期与星期、天数、兴趣、人群、天气。它返回打过分的候选（约"天数 × 5"个）和按坐标聚好的 `clusters`。1 天行程也要做这一步。
   - **主流程选点**：按 `score` 和 `category` 配比挑点，把 `clusters` 映射到具体哪一天；`far: true` 的点单独占半天或整天，或者不选。用户点名要去的地方必须保留。
   - **阶段 B · 片区补全**（2 天及以上）：每天的片区**并行**派发一个 `poi-scout`，`mode=area`，把已选景点一并传入，让它补缺口、找餐厅和雨天室内备选。1 天行程可以由主流程直接找餐厅。
   - 子智能体不可用时，主流程按 `poi-scout.md` 的四路方法自己做。
   - 高德有 QPS 限制：每批最多并发 3 个请求（含子智能体），片区超过 3 个分两批；遇到 `CUQPS_HAS_EXCEEDED_THE_LIMIT` 等 1–2 秒重试。
4. 每个入选点都必须有 `maps_search_detail` 返回的 `location`、`poi_id`、`open_time`、`opentime2`；高德查不到的点不进行程。季节性营业时间要换成出行日期适用的那一段再写入。
5. 调研结果写进行程时：同程表格里的价格和预订链接原样放进该点的 `cost` 与 `booking_url`（手机打开链接优先）；`why` 改写成该点的 `desc`；季节看点、当期展览、近期公告写进 `alerts` 或 `desc`；网络来源的 URL 汇总到 `sources.notes`。

## 4. 编排与路程测算

按 `references/planning-rules.md` 编排：

1. **按片区分天**，同一天的点走单向线或环线，不回头。
2. **定每天骨架**：首日从抵达时间开始，末日在返程前留足时间（高铁 2 小时、飞机 2.5 小时、自驾按 `drive_cost.py` 的耗时倒推）。
3. **排时段**：检查 `open_time` 与闭馆日。
4. **插餐饮**：午餐、晚餐用 `maps_around_search` 在当时所在点 1.5 km 内找。
5. **算路程**：把当天有序点列（首尾是酒店）交给 `route-checker` 子智能体（按 `AGENTS.md`「子智能体」一节派发 `general-purpose`，prompt 开头让它先读 `.workbuddy/agents/route-checker.md`；多天时每天一个并行派发；prompt 里写城市、点列 `[{name, lon, lat}]`、交通偏好、节奏、天气），或自己算：
   - 步行/骑行/公交段：`maps_distance` / `maps_direction_*`。
   - **驾车段和 20 km 以上的打车段**：`drive_cost.py --batch`，一次查完当天所有段，把 `distance_m`、`duration_s`、`toll_yuan`、`toll_distance_m`、`toll_roads` 写进 leg。
   - **自驾往返大交通**：`drive_cost.py` 查出发地 → 酒店、末站 → 出发地，写进 `transport`（`mode: "driving"`，带 `from`/`to` 坐标）。结果里的 `alternatives` 若有 0 元方案，在 `tips` 写"不走高速可省 ¥X，多约 Y 小时"。
   - 每段耗时计入时间轴，另留 10–15 分钟缓冲。
6. **天气调整**：雨天把户外点压缩或换成室内备选，写入 `alerts`。

## 5. 校验

把行程写成 JSON（结构见 `references/itinerary-schema.md`），保存到 `outputs/<行程目录>/itinerary.json`，然后运行：

```bash
PY="$HOME/.workbuddy/binaries/python/envs/default/bin/python"
[ -x "$PY" ] || PY=python3
"$PY" .workbuddy/skills/trip-planner/scripts/render_itinerary.py outputs/<行程目录>/itinerary.json --check-only
```

- `errors` 非空：必须修正后重跑，直到为空。常见项：缺坐标、时间重叠、闭馆日。
- `warnings`：逐条处理。**"未查询过路费""找不到前后坐标点，无法生成导航链接"这两类必须修掉**，其余能修就修，保留的在 `alerts` 或该点 `desc` 里说明。

## 6. 交付

### 6.1 渲染

```bash
"$PY" .workbuddy/skills/trip-planner/scripts/render_itinerary.py outputs/<行程目录>/itinerary.json
```

产物只有 `outputs/<行程目录>/<行程标题>.md`。stdout 的 JSON 含 `markdown` 路径、`warnings` 和 `tolls`（`total_yuan`、`unknown_legs`）。`tolls.unknown_legs > 0` 时回到第 4 步补查。

JSON 里 `chengxin_md` 列出的同程 Markdown 会被原样附在行程文件末尾，不用手动拼接。

### 6.2 回复用户

1. 若本轮调用过同程脚本：先逐字输出其 `markdown`，再 `---`（同程契约要求最终回复以它开头）。
2. 输出 `<行程标题>.md` 中**行程部分**的内容（已附在文件末尾的同程原文不要在对话里重复第二遍）。
3. 末尾用 2–4 行列出"规划假设"和需要用户决定的事项，并告诉用户 Markdown 文件路径。
4. 不调用 `present_files` 展示 HTML，也不生成二维码。

### 6.3 导入手机高德（用户要求时，或行程确定后主动询问一次）

1. **行程卡必须包含出发地和返程终点**。先确认 `itinerary.json` 里出发地有 `poi_id`（顶层 `origin`，或去程 transport 的 `from`；返程同理用 `return_to` 或返程 `to`）。用户只说了城市或镇名（如"北滘"）时，用 `maps_text_search` 查该地的镇政府、车站或用户给的小区，再 `maps_search_detail` 取坐标和 `poi_id`，名称写成"北滘（出发地）"这种形式。坐飞机、坐高铁的行程，出发地写用户家所在地（不知道就写出发城市的车站或机场）。
2. 用脚本生成入参，不要手拼：
   ```bash
   "$PY" .workbuddy/skills/trip-planner/scripts/render_itinerary.py outputs/<行程目录>/itinerary.json --personal-map-payload
   ```
   输出的 `payload` 规则：Day1 从出发地开始，之后每天从酒店开始，最后一天以返程终点结束；中间按时间顺序放有坐标的景点、餐厅、酒店，当天重复的点只留一次，当天以回酒店结束时终点保留酒店。`skipped_no_poi_id` 非空说明有点缺 `poi_id`，补齐后重跑。
3. 在**行程最终确定后**，把 `payload` 原样作为参数调用一次 `maps_schema_personal_map`（`orgName`、`lineList` 直接取自 payload）。整段复制，不要逐个手抄坐标；调用前核对每天第一站和最后一站的名称与坐标是否与 payload 一致，抄错一个坐标就会把该点放到错误位置。
4. 把返回的 `amapuri://...` 写入 JSON 的 `amap.personal_map_uri`，重新渲染。Markdown 顶部会出现「整条行程导入手机高德」小节：链接单独一行纯文本（不加代码块、不加反引号），附三步说明（复制整行 → 手机系统浏览器地址栏粘贴 → 允许打开高德后保存行程），并列出行程卡包含的站点，第一站应是出发地。
   - **不要把 `amapuri://` 写成 Markdown 可点链接**（`[文字](amapuri://...)`）：它不是 http(s) 链接，WorkBuddy 等阅读器会拦截点击。在对话里给用户时同样单独一行纯文本，前后空行，不要放代码块（复制会带上 ``` 和 text），也不要改成链接。
   - 逐段导航、单点标记用的是 `https://uri.amap.com/...`，这类 https 链接可以正常做成可点链接。
5. 每次调用都会生成新链接，旧链接作废；行程改动后要从第 2 步重新来。

## 7. 修改已有行程

1. 读取 `outputs/` 下对应的 `itinerary.json`，不要从对话记忆里重建。
2. 只改用户提到的部分；被改动那天的路程重新测算（驾车段重新跑 `drive_cost.py`），其他天不动。
3. 重新执行第 5、6 步，覆盖原 Markdown。生成过高德行程卡的，提醒用户旧链接已作废并重新生成。

## 硬性规则

- 价格、余票、营业时间、评分、过路费只能来自工具返回；工具没给就写"以现场/官方为准"，不要估。
- 坐标一律用高德返回的 GCJ-02 `lon,lat`，不要手填。
- 不输出原始工具 JSON；Markdown 底部注明数据来源与抓取时间。
- 所有产物写入工作区 `outputs/`，且只有 `.md` 和 `itinerary.json`。
