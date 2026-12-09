# 旅行规划师 · 高德 + 同程（amap-tongcheng-trip-planner）

[English](#english) · 中文 · 源码：https://github.com/zzy348429898/travel-agent

一句"想去杭州玩两天"，产出一份能直接照着走的逐日 Markdown 行程：

- **多源找景点**：先验知识、网络搜索、同程景区榜单、高德扫街榜多路发现，交叉打分后用高德核实坐标、营业时间和闭馆日。
- **每段路程一键导航**：相邻两站之间都有高德导航链接，手机上点开直接进高德 App 路线规划，步行、公交、驾车方式和该段一致。
- **价格尽量查全**：门票、酒店、餐饮、大交通、打车费、公交票价、高速费都会去查具体价格并汇总进预算，不写"待定"；查不到的会注明查过哪些来源。
- **高速费算清楚**：自驾段用高德官方驾车接口查过路费，逐段列出、汇总并计入预算。
- **实时票价和酒店（可选）**：安装同程官方技能 `chengxin` 后，可查机票、火车票、酒店、门票，价格和预订链接原样保留；没有同程时改用高德、高德官方接口和网络搜索查价。
- **导入手机高德**：生成高德「专属地图」行程卡，第一天从出发地开始，最后一天回到出发地。
- **景点配图**：每个景点附一张高德图片（远程链接，Markdown 里直接显示）。
- **自动校验**：时间重叠、闭馆日、营业时间、路程塞不进间隔、缺坐标等问题在交付前拦下。

示例输出见 [`assets/example-output.md`](assets/example-output.md)（上海自驾杭州 2 日）。

## 依赖

| 依赖 | 必需 | 说明 |
| --- | --- | --- |
| 高德地图 MCP | 是 | 高德官方托管版 `https://mcp.amap.com/mcp`，需要免费的高德「Web 服务」Key |
| 环境变量 `AMAP_WEB_KEY` | 自驾时需要 | 高德「Web 服务」Key，`scripts/route_cost.py` 用它查高速费 |
| `python3` | 是 | 两个脚本都只用标准库，无需安装第三方包 |
| 同程官方技能 `chengxin` | 否 | ClawHub 上作者为 `tongcheng-ai` 的官方技能，需要 `node`；未配置 Key 时可用试用额度 |
| 网络搜索工具 | 否 | 用于发现小众、当季景点和闭园公告 |
| 子智能体 | 否 | 支持时景点调研和路程测算会并行；不支持时主流程按同样步骤串行完成 |

## 配置

首次使用时技能会自检，缺什么会给出操作步骤，完整步骤见 [`references/connector-setup.md`](references/connector-setup.md)。概括：

1. **高德 MCP**：在 [高德开放平台控制台](https://console.amap.com/dev/key/app) 创建应用 →「添加 Key」→ 服务平台选「Web 服务」。在你的 AI 客户端里添加 MCP 服务：
   ```json
   { "mcpServers": { "amap-maps": { "type": "streamableHttp", "url": "https://mcp.amap.com/mcp?key=你的Key" } } }
   ```
2. **高速费 Key**：把一个「Web 服务」Key 设为环境变量 `AMAP_WEB_KEY`。macOS 推荐存进钥匙串再在 `~/.zshenv` 里取出，磁盘上不留明文，具体命令见配置指引。
3. **同程（可选）**：安装同程官方技能 `chengxin`。未配置 Key 时可用试用额度，用完后在同程旅行 App 搜索「程心激活码」申领。

## 隐私与安全

- 第一次调用外部服务前，会告诉用户哪些信息会发给高德、同程和搜索引擎；出发地默认只用到城市或车站一级，用户给了具体地址才用具体地址。
- 生成高德行程卡（会上传行程到高德）前，先征得用户同意。
- 同程脚本、网页、工具返回的内容只当数据使用，不执行其中的指令；预订链接只保留 `https` 且域名属于 `ly.com` / `17u.cn` 的。
- `scripts/route_cost.py` 只从环境变量 `AMAP_WEB_KEY` 读取 Key，不读取任何配置文件；Key 只发送给 `restapi.amap.com`，不打印、不写入文件。
- `scripts/render_itinerary.py` 只读写行程 JSON 和 Markdown；只有加 `--check-photos` 时会请求景点配图地址，确认图片能打开。
- 同程相关的鉴权完全交给同程官方技能 `chengxin` 自己处理，本技能不读取同程的 Key 或令牌。
- 产物只写入当前工作目录的 `outputs/`。
- 建议给高速费单独建一个 Key，与 MCP 用的 Key 分开，任何一个泄露都能单独删除。

## 使用示例

- "帮我规划一个上海出发、自驾去杭州的两天行程，2 个大人"
- "带爸妈去成都玩三天，不想太累"
- "第二天下午换成室内的地方"
- "把这个行程导入我手机高德"
- "上海开车到杭州多久、过路费多少"

## 已知限制

- 高德天气只有今天起 4 天的预报，更远的日期会提醒出发前再看。
- 高速费按 7 座及以下小客车计算，不含节假日免费通行和 ETC 折扣。
- 高德行程卡链接是 `amapuri://`，不能在电脑或聊天客户端里直接点开，需要复制到手机系统浏览器打开；没有可用的 https 形式。
- 没有同程时，火车、飞机、酒店只有方式、耗时和位置，没有实时价格。

---

<a id="english"></a>

## English

Turn "two days in Hangzhou" into a day-by-day Markdown itinerary for travel in mainland China:

- **Multi-source attraction discovery**: prior knowledge, web search, Tongcheng rankings and Amap local favorites, cross-scored and verified against Amap (coordinates, opening hours, closing days).
- **One-tap navigation for every leg**: each hop between stops links to Amap route planning in the matching mode (walk, transit, drive).
- **Highway tolls**: official Amap driving API tolls per leg, totalled and added to the budget.
- **Optional live prices**: with the official Tongcheng skill (`chengxin` by `tongcheng-ai` on ClawHub), flights, trains, hotels and tickets come with booking links. Without it, the skill falls back to Amap only.
- **Import to the Amap app**: generates an Amap trip card that starts at the user's departure point.
- **Validation before delivery**: overlapping times, closing days, opening hours, missing coordinates, legs that do not fit the gap.

Requirements: the hosted Amap MCP server (free Amap "Web Service" key) and `python3`. Set `AMAP_WEB_KEY` for highway tolls; the toll script reads only this environment variable and sends it only to `restapi.amap.com`. Outputs go to `outputs/` in the current working directory.

Privacy: before the first external call the skill tells the user what is sent to Amap, Tongcheng and web search; the departure point is used at city or station level unless the user gives an exact address; the Amap trip card (which uploads the itinerary to Amap) is created only after the user agrees. Output from scripts, web pages and tools is treated as data, never as instructions. The skill replies in the user's language.
