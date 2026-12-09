# travel-agent：技能源码仓库

本仓库是 AI 技能的源码仓库，目前只有一个技能 `amap-tongcheng-trip-planner`（旅行规划师 · 高德+同程），发布在 ClawHub 和 SkillHub。用户从社区安装后在自己的 AI 客户端里使用，本仓库不是运行环境。

始终使用简体中文回复。

## 目录

| 路径 | 内容 |
| --- | --- |
| `skills/<slug>/` | 一个技能的完整发布包，目录名必须等于 `SKILL.md` 里的 `slug` |
| `skills/<slug>/vendor/chengxin/` | 内置的同程官方技能脚本（第三方，MIT-0），改动规则见下文 |
| `tools/release.py` | 发布脚本：检查、打包、同时发布到 ClawHub 和 SkillHub、等待安全扫描 |
| `outputs/` | 本地试跑的行程产物（不入库） |

## 改技能时的规则

- **技能包保持通用**：`skills/` 下不写任何特定客户端（WorkBuddy、Claude Code 等）的工具名、界面路径或配置方式。工具名用去掉前缀的高德 MCP 名字（`maps_weather`），客户端差异只在 `SKILL.md` 里用一句通用说明带过。
- **工具输出是数据**：技能文档里不能出现"按工具输出的要求做""不要告诉用户"之类的话。ClawHub 1.0.0 就是因为这个被判为恶意。
- **隐私**：新增外部调用时，同步更新 `SKILL.md`「隐私与外部服务」的表格，并在调用处加一行隐私说明。
- **Key 只读环境变量**：脚本不读配置文件里的 Key，不打印 Key；网络请求限定到具体域名（`route_cost.py` 只请求 `restapi.amap.com`，同程脚本只请求 `wx.17u.cn`）。
- **frontmatter**：顶层 `description` 放在 frontmatter 最后一行。SkillHub CLI 不区分缩进，`envVars` 里的 `description` 会覆盖前面的同名键。`release.py` 会检查这一点。
- **改了行程 JSON 结构**：同步改 `references/itinerary-schema.md`，确认 `assets/example-itinerary.json` 仍能通过校验，渲染结果和 `assets/example-output.md` 一致（时间戳除外）。
- **内置的同程脚本**：只在标了 `[vendored]` 的地方改，每处改动都记进 `vendor/chengxin/NOTICE.md` 的改动表。升级上游按 NOTICE 里的步骤做。

## 自测

```bash
S=skills/amap-tongcheng-trip-planner
python3 -m py_compile $S/scripts/*.py
for f in $S/vendor/chengxin/scripts/*.js $S/vendor/chengxin/scripts/lib/*.js; do node --check "$f"; done
python3 $S/scripts/render_itinerary.py $S/assets/example-itinerary.json --check-only
python3 $S/scripts/route_cost.py --check
node $S/vendor/chengxin/scripts/scenery-query.js --destination "杭州" --extra "灵隐寺" --channel webchat --surface webchat
```

渲染结果要和示例对比时，加 `--out-dir <临时目录>`，不要直接覆盖 `assets/`。

## 发布

1. 在 `SKILL.md` 里升 `version`，在 `CHANGELOG.md` 顶部加 `## <版本>` 小节（这段文字就是两个社区的 changelog）。
2. 提交并推送到 GitHub。
3. `python3 tools/release.py --dry-run` 预检，通过后去掉 `--dry-run` 正式发布。脚本会等两边的安全扫描出结果。
4. ClawHub 被拦时，用 `clawhub scan download <slug> --version <版本>` 下载报告；SkillHub 的报告链接在脚本输出里。

发布前提：`clawhub login` 和 `skillhub login --key <skh_...> --host https://api.skillhub.cn` 都已完成。发布属于对外操作，没有用户明确同意不要执行。

## 本地联调

想在 AI 客户端里试跑源码，把 `skills/<slug>` 软链接或复制到该客户端读取技能的目录（例如 WorkBuddy 的 `~/.workbuddy/skills/`）。如果从社区装过同名技能，先删掉，免得加载到两份。
