# travel-agent

AI 技能源码仓库。

| 技能 | 说明 | 安装 |
| --- | --- | --- |
| [`amap-tongcheng-trip-planner`](skills/amap-tongcheng-trip-planner/)（旅行规划师 · 高德+同程） | 国内旅行逐日行程规划：高德核实景点与路线，每段带导航链接，统计高速费、门票、酒店等费用，内置同程查实时票价，支持多城市按晚住宿 | [ClawHub](https://clawhub.ai/zzy348429898/skills/amap-tongcheng-trip-planner) · [SkillHub](https://skillhub.cn/skills/amap-tongcheng-trip-planner) |

技能的功能、依赖和配置见各自目录下的 `README.md`。

## 目录

```
skills/<slug>/        一个技能的完整发布包
tools/release.py      发布到 ClawHub 和 SkillHub
```

## 发布

需要先装好并登录 [clawhub CLI](https://clawhub.ai) 和 [skillhub CLI](https://skillhub.cn/tutorials)。

```bash
# 1. 升 SKILL.md 的 version，在 CHANGELOG.md 顶部写好这一版的小节
# 2. 提交并推送
python3 tools/release.py --dry-run     # 检查 + 两边预检，不发布
python3 tools/release.py               # 发布到两个社区并等待安全扫描
python3 tools/release.py --target skillhub   # 只发一边
```

脚本会检查 frontmatter、CHANGELOG、版本是否已发布、Git 是否已推送，跑一遍自测，再把技能按 `.clawhubignore` 打包到临时目录，两个社区上传同一份内容。

## 许可

MIT-0。`skills/amap-tongcheng-trip-planner/vendor/chengxin/` 来自同程官方技能 `chengxin`（MIT-0），来源和改动见其中的 `NOTICE.md`。
