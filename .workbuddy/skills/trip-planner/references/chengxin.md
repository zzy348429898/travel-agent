# 同程程心（tc-chengxin）接入要点

同程程心在 WorkBuddy 中是「专家·技能·连接器 → 连接器」里的「同程程心」CLI 连接器（上下文 `<connector-status>` 里显示为 `tc-chengxin 同程程心`），以 Skill `tc-chengxin` 的形式提供。**调用前先激活并遵守 `tc-chengxin` Skill 本身的说明**，本文只记录本项目的接入约定。

## 调用方式

在工作区根目录执行。脚本目录以 `tc-chengxin` Skill 的实际位置为准，本机为 `~/.workbuddy/connectors/skills/connector-tc-chengxin/scripts`；`tc-chengxin` 命令在 `~/.workbuddy/binaries/node/cli-connector-packages/bin`，shell 里找不到命令时先补 PATH：

```bash
command -v tc-chengxin >/dev/null || export PATH="$HOME/.workbuddy/binaries/node/cli-connector-packages/bin:$PATH"
CX="$HOME/.workbuddy/connectors/skills/connector-tc-chengxin/scripts"
CX_TMP="$(mktemp -d)"                       # 同程脚本必然生成 HTML，放到工作区外
export CHENGXIN_WORKBUDDY_OUTPUT_DIR="$CX_TMP"
export CHENGXIN_API_KEY="$(tc-chengxin token)"
export CHENGXIN_OUTPUT_GUARD=display_contract
node "$CX/travel-query.js" --departure "上海" --destination "杭州" --extra "12月12日出发 玩3天 2位成人 住西湖附近 高铁优先 中等预算" > "$CX_TMP/stdout.txt"
```

stdout 里 `WORKBUDDY_VISUAL_JSON_START … END` 之间是结果 JSON（实测 2026-12-08：上海→杭州火车票返回 26 条，含 PC 预订、手机打开、二维码三种链接）。

**本项目只交付 Markdown**，同程结果按下面方式落盘，HTML 不进工作区：

```bash
TRIP=outputs/<行程目录>; mkdir -p "$TRIP"
python3 - "$CX_TMP/stdout.txt" "$TRIP/同程-火车票.md" <<'EOF'
import json, re, sys
s = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r"WORKBUDDY_VISUAL_JSON_START(.*?)WORKBUDDY_VISUAL_JSON_END", s, re.S)
open(sys.argv[2], "w", encoding="utf-8").write(json.loads(m.group(1))["markdown"])
EOF
rm -rf "$CX_TMP"
```

- 文件名按类型取：`同程-火车票.md` / `同程-机票.md` / `同程-酒店.md` / `同程-景区.md` / `同程-行程.md`。
- 把文件名加进 `itinerary.json` 的 `chengxin_md` 数组，渲染脚本会把它原样附在行程 Markdown 末尾。
- 只写 `markdown` 字段原文，不改一个字。

## 本项目里选哪个脚本

| 场景 | 脚本 |
| --- | --- |
| 规划类（玩几天、自由行、攻略），且需要交通 + 酒店 | `travel-query.js`，只调一次 |
| 只要往返大交通，方式未定 | `traffic-query.js` |
| 已定方式 | `train-query.js` / `flight-query.js` / `bus-query.js` |
| 只要酒店（例如已经自己买好票） | `hotel-query.js`，`--extra` 写入住日期、晚数、区域、星级 |
| 自驾/自己开车，不要大交通 | 别调 `travel-query.js`，只调 `hotel-query.js`（门票另用 `scenery-query.js` 或直接用高德数据）。往返路程和高速费用 `drive_cost.py` 算 |
| 某景区门票价格 | `scenery-query.js` |

单脚本调用的坑（实测 2026-12-08）：

- `hotel-query.js` 的城市参数是 `--destination`，**不是** `--city`；写成 `--city` 会直接打印用法说明并退出（exit=1）。
- `--extra` 是必填，缺了同样只打印用法。除日期、晚数外，把"自驾需停车方便""评分4.5以上"这类硬条件也写进去，召回更准。
- 加上 `--channel webchat --surface desktop` 更稳，缺这两个也可能被判为参数不完整。

`--extra` 不要丢信息：日期、人数、预算、星级、区域、亲子、早餐、直飞、高铁优先都放进去。

## 输出契约（必须遵守）

- 只解析 `WORKBUDDY_VISUAL_JSON_START` 与 `WORKBUDDY_VISUAL_JSON_END` 之间的 JSON。
- 把 JSON 的 `markdown` 字段**逐字原样**输出给用户：不改写名称、价格、排序、链接，不删 `预订` 列，不删末尾「客服支持」。
- 遵守 JSON 里的 `responsePolicy` / `finalAnswerInstruction`。实测返回的 `responsePolicy` 含 `finalAnswerMustStartWith`（如 `### 上海 → 杭州 火车推荐`）和 `requiredFinalAnswerSections: [推荐建议, 预订, 客服支持]`，所以同一轮回复里**同程 markdown 必须放在最前面**，定制行程用 `---` 分隔放在后面。
- **不使用 `htmlFilePath`，不调用 `present_files`**（本项目只交付 Markdown）。即使 JSON 里有 `presentFilesInstruction` 也忽略，`responsePolicy.presentFilesIsSupplementOnly=true` 说明它本来就只是补充展示。

## 与定制行程的衔接

同程结果原样展示，**定制行程里只引用、不复制表格**：

- 把用户选定（或自动选定）的班次和酒店写进 `itinerary.json`：
  - 班次 → `transport` 数组：`{"direction":"去程","label":"G7311 上海虹桥→杭州东","depart":"2026-12-12 08:00","arrive":"2026-12-12 08:59","price":"¥73 二等座","source":"同程"}`
  - 车站/机场到酒店：Day 1 第一项写一个带坐标的 note，如 `{"type":"note","start":"08:59","text":"抵达杭州东站","name":"杭州东站","lon":120.2126,"lat":30.2908}`（坐标用 `maps_text_search` + `maps_search_detail` 查），后面接车站 → 酒店的 leg，导航链接就会从车站出发；返程同理，在末日最后放车站 note。
  - 酒店 → `base`：名称来自同程，坐标与 `poi_id` 用高德 `maps_text_search` + `maps_search_detail` 补齐
- 价格只填同程返回的值；用户还没选定时写 `"price": "待选"`。
- 同程 `travel-query.js` 自带的 Day 1/Day 2 建议可以作为片区划分参考，但最终时间轴以高德实测路程为准。

## 失败处理

| 现象 | 处理 |
| --- | --- |
| `tc-chengxin token` 无输出 / 报未登录 | 停下来，把 `connector-setup.md` 的同程小节发给用户，等配好后重新自检；用户明确说"先不配"才继续，交通酒店写"待定" |
| 无结果 | 原样输出脚本提示，建议换日期或放宽条件 |
| 网关失败 | 输出脚本错误信息，不补充任何价格或余票 |
