#!/usr/bin/env python3
"""把 skills/<技能名>/ 发布到 ClawHub 和 SkillHub。

用法：
  python3 tools/release.py                      # 发布唯一的技能到两个社区，并等待安全扫描结果
  python3 tools/release.py --dry-run            # 只做检查和打包预检，不发布
  python3 tools/release.py --target skillhub    # 只发 SkillHub（clawhub / skillhub / all）
  python3 tools/release.py amap-tongcheng-trip-planner --no-wait

发布前会检查：
  - SKILL.md frontmatter 有 name / slug / version / displayName，version 是 SemVer；
    SkillHub 的 CLI 逐行解析 frontmatter（不区分缩进），这里会模拟一遍，确认它读到的值和顶层字段一致
  - CHANGELOG.md 有当前版本的小节（内容作为两边的 changelog）
  - 该版本还没在对应社区发布过
  - 技能目录没有未提交的改动，且 HEAD 已推送（ClawHub 会记录源码仓库和 commit）；--allow-dirty 跳过
  - 脚本能编译、示例行程能通过校验
  - 两个 CLI 都已登录

打包：把技能目录复制到临时目录，按 .clawhubignore 排除文件，并去掉 .clawhubignore 本身
（SkillHub 不接受这个文件），两个社区上传的是同一份内容。

只用 Python 标准库。需要 clawhub CLI（npm i -g clawhub）和 skillhub CLI（https://skillhub.cn/tutorials）。
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO / "skills"
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$")
ALWAYS_EXCLUDE = (".clawhubignore", ".DS_Store", "__pycache__", "*.pyc", ".git")
SKILLHUB_API = "https://api.skillhub.cn"
POLL_SECONDS = 30


class ReleaseError(Exception):
    pass


def info(msg: str) -> None:
    print(msg, flush=True)


def step(msg: str) -> None:
    print(f"\n▶ {msg}", flush=True)


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.STDOUT if capture else None)
    if check and proc.returncode != 0:
        out = (proc.stdout or "").strip()
        raise ReleaseError(f"命令失败（退出码 {proc.returncode}）：{' '.join(cmd[:3])} …\n{out}")
    return proc


# ---------------------------------------------------------------- frontmatter

def frontmatter_lines(skill_md: Path) -> list[str]:
    text = skill_md.read_text(encoding="utf-8")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ReleaseError("SKILL.md 第一行必须是 ---")
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return lines[1:i]
    raise ReleaseError("SKILL.md frontmatter 缺少结束的 ---")


def scalar(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
        return val[1:-1]
    return val


def parse_top_level(lines: list[str]) -> dict:
    """只取没有缩进的 `key: value`（够用：本仓库的顶层字段都是单行标量）。"""
    out = {}
    for line in lines:
        if not line or line[0] in " \t#" or ":" not in line:
            continue
        k, _, v = line.partition(":")
        if v.strip():
            out[k.strip()] = scalar(v)
    return out


def parse_like_skillhub(lines: list[str]) -> dict:
    """模拟 SkillHub CLI 的解析：每行按第一个冒号切分，不看缩进，后出现的同名键覆盖前面的。"""
    out = {}
    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            continue
        k, _, v = line.partition(":")
        out[k.strip()] = scalar(v)
    return out


def read_meta(skill_dir: Path) -> dict:
    lines = frontmatter_lines(skill_dir / "SKILL.md")
    top = parse_top_level(lines)
    for key in ("name", "slug", "version", "displayName", "description"):
        if not top.get(key):
            raise ReleaseError(f"SKILL.md frontmatter 缺少顶层字段 `{key}`")
    if not SEMVER_RE.match(top["version"]):
        raise ReleaseError(f"version 不是 SemVer：{top['version']}")
    if not SLUG_RE.match(top["slug"]):
        raise ReleaseError(f"slug 不合法（小写字母、数字、连字符）：{top['slug']}")
    if top["slug"] != skill_dir.name:
        raise ReleaseError(f"slug `{top['slug']}` 和目录名 `{skill_dir.name}` 不一致")
    if len(top["description"].encode("utf-8")) > 1024:
        raise ReleaseError("description 超过 1024 字节（SkillHub 上限）")
    sh = parse_like_skillhub(lines)
    for key in ("slug", "version", "displayName", "description", "summary", "license", "homepage"):
        if key in top and sh.get(key) != top[key]:
            raise ReleaseError(
                f"SkillHub 会把 `{key}` 读成别的值（frontmatter 里有缩进的同名键覆盖了它）。"
                f"把顶层的 `{key}` 挪到 frontmatter 最后一行。")
    return top


def changelog_for(skill_dir: Path, version: str) -> str:
    path = skill_dir / "CHANGELOG.md"
    if not path.is_file():
        raise ReleaseError("缺少 CHANGELOG.md")
    text = path.read_text(encoding="utf-8")
    m = re.search(rf"^##\s+{re.escape(version)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    if not m or not m.group(1).strip():
        raise ReleaseError(f"CHANGELOG.md 没有 `## {version}` 小节，先写好本次变更")
    return m.group(1).strip()


# ---------------------------------------------------------------- checks

def git_source(skill_dir: Path, allow_dirty: bool) -> dict | None:
    """返回 ClawHub 的源码信息；技能目录有未提交改动或未推送时报错（--allow-dirty 时返回 None）。"""
    rel = skill_dir.relative_to(REPO).as_posix()
    dirty = run(["git", "status", "--porcelain", "--", rel], cwd=REPO).stdout.strip()
    ahead = run(["git", "rev-list", "--count", "@{u}..HEAD"], cwd=REPO, check=False)
    problems = []
    if dirty:
        problems.append(f"{rel} 有未提交的改动：\n{dirty}")
    if ahead.returncode != 0:
        problems.append("当前分支没有上游分支，无法确认是否已推送")
    elif ahead.stdout.strip() != "0":
        problems.append(f"有 {ahead.stdout.strip()} 个提交还没推送")
    if problems:
        if allow_dirty:
            info("  ⚠ " + "；".join(p.splitlines()[0] for p in problems) + "（--allow-dirty：不记录源码 commit）")
            return None
        raise ReleaseError("\n".join(problems) + "\n先提交并推送，或加 --allow-dirty。")
    url = run(["git", "remote", "get-url", "origin"], cwd=REPO).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    if not m:
        return None
    return {
        "repo": m.group(1),
        "commit": run(["git", "rev-parse", "HEAD"], cwd=REPO).stdout.strip(),
        "ref": run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=REPO).stdout.strip(),
        "path": rel,
    }


def self_test(skill_dir: Path) -> None:
    scripts = sorted((skill_dir / "scripts").glob("*.py"))
    if scripts:
        run([sys.executable, "-m", "py_compile", *map(str, scripts)])
        info(f"  ✓ 编译 {len(scripts)} 个 Python 脚本")
    js = sorted(skill_dir.glob("vendor/**/*.js"))
    if js:
        if shutil.which("node"):
            for f in js:
                run(["node", "--check", str(f)])
            info(f"  ✓ 语法检查 {len(js)} 个 JS 文件")
        else:
            info("  ⚠ 没有 node，跳过 JS 语法检查")
    renderer = skill_dir / "scripts" / "render_itinerary.py"
    example = skill_dir / "assets" / "example-itinerary.json"
    if renderer.is_file() and example.is_file():
        out = run([sys.executable, str(renderer), str(example), "--check-only"], check=False).stdout
        try:
            res = json.loads(out)
        except json.JSONDecodeError:
            raise ReleaseError(f"示例行程校验输出不是 JSON：\n{out}")
        if not res.get("ok"):
            raise ReleaseError(f"示例行程校验失败：{res.get('errors')}")
        info(f"  ✓ 示例行程校验通过（{len(res.get('warnings') or [])} 条提示）")


def find_cli(name: str, extra: list[Path] = ()) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for p in extra:
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


# ---------------------------------------------------------------- packaging

def ignore_patterns(skill_dir: Path) -> list[str]:
    pats = list(ALWAYS_EXCLUDE)
    f = skill_dir / ".clawhubignore"
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pats.append(line)
    return pats


def ignored(rel: str, is_dir: bool, pats: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    for p in pats:
        dir_only = p.endswith("/")
        p = p.rstrip("/").lstrip("/")
        if dir_only and not is_dir:
            continue
        if fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p):
            return True
    return False


def stage(skill_dir: Path, dest_root: Path) -> Path:
    dest = dest_root / skill_dir.name
    pats = ignore_patterns(skill_dir)
    count = 0
    for root, dirs, files in os.walk(skill_dir):
        rroot = Path(root).relative_to(skill_dir)
        dirs[:] = [d for d in dirs if not ignored((rroot / d).as_posix(), True, pats)]
        for fn in files:
            src = Path(root) / fn
            rel = (rroot / fn).as_posix()
            if src.is_symlink() or ignored(rel, False, pats):
                continue
            (dest / rroot).mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel)
            count += 1
    info(f"  ✓ 打包 {count} 个文件 → {dest}")
    return dest


# ---------------------------------------------------------------- ClawHub

def clawhub_stage(cli: str, slug: str, version: str) -> str | None:
    proc = run([cli, "skill", "publication", slug, "--version", version, "--json"], check=False)
    if proc.returncode != 0:
        return None
    try:
        return (json.loads(proc.stdout).get("publication") or {}).get("stage")
    except json.JSONDecodeError:
        return None


def clawhub_publish(cli, pkg, meta, changelog, source, dry_run):
    cmd = [cli, "skill", "publish", str(pkg), "--slug", meta["slug"], "--name", meta["displayName"],
           "--version", meta["version"], "--changelog", changelog]
    if source:
        cmd += ["--source-repo", source["repo"], "--source-commit", source["commit"],
                "--source-ref", source["ref"], "--source-path", source["path"]]
    if dry_run:
        cmd.append("--dry-run")
    out = run(cmd).stdout.strip()
    info("  " + out.replace("\n", "\n  "))


def clawhub_wait(cli, slug, version, timeout_s):
    deadline = time.time() + timeout_s
    while True:
        st = clawhub_stage(cli, slug, version) or "unknown"
        if st == "published":
            owner = run([cli, "whoami"], check=False).stdout.strip().splitlines()[-1:] or ["<owner>"]
            info(f"  ✓ ClawHub 已上架：https://clawhub.ai/{owner[0]}/skills/{slug}")
            return True
        if "pending" not in st and st != "unknown":
            info(f"  ✗ ClawHub 状态：{st}。查看扫描报告：clawhub scan download {slug} --version {version}")
            return False
        if time.time() > deadline:
            info(f"  … 等待超时，当前状态 {st}。稍后查看：clawhub skill publication {slug} --version {version}")
            return False
        info(f"  … ClawHub 状态 {st}，{POLL_SECONDS} 秒后再查")
        time.sleep(POLL_SECONDS)


# ---------------------------------------------------------------- SkillHub

def skillhub_info(slug: str) -> dict:
    req = urllib.request.Request(f"{SKILLHUB_API}/api/v1/skills/{slug}", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise ReleaseError(f"查询 SkillHub 失败：HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise ReleaseError(f"查询 SkillHub 失败：{type(e).__name__}")


def skillhub_version(slug: str) -> str:
    return ((skillhub_info(slug).get("latestVersion") or {}).get("version")) or ""


def skillhub_publish(cli, pkg, changelog, dry_run):
    cmd = [cli, "--skip-self-upgrade", "publish", str(pkg), "--changelog", changelog]
    if dry_run:
        cmd.append("--dry-run")
    out = run(cmd).stdout.strip()
    info("  " + out.replace("\n", "\n  "))


def skillhub_wait(slug, version, timeout_s):
    deadline = time.time() + timeout_s
    while True:
        d = skillhub_info(slug)
        latest = (d.get("latestVersion") or {}).get("version")
        reports = d.get("securityReports") or {}
        states = {k: (v or {}).get("status") for k, v in reports.items()}
        waiting = latest != version or not states or any(s in (None, "", "queued", "pending", "running", "scanning") for s in states.values())
        if not waiting:
            if all(s in ("benign", "clean", "safe") for s in states.values()):
                info(f"  ✓ SkillHub 安全扫描通过 {states}：https://skillhub.cn/skills/{slug}")
                return True
            for k, v in reports.items():
                info(f"  ✗ {k}: {(v or {}).get('status')} {(v or {}).get('statusText', '')} {(v or {}).get('reportUrl', '')}")
            return False
        if time.time() > deadline:
            info(f"  … 等待超时，线上版本 {latest or '无'}，扫描状态 {states}。稍后到 https://skillhub.cn/skills/{slug} 查看")
            return False
        info(f"  … SkillHub 线上版本 {latest or '无'}，扫描状态 {states or '未开始'}，{POLL_SECONDS} 秒后再查")
        time.sleep(POLL_SECONDS)


# ---------------------------------------------------------------- main

def pick_skill(name: str | None) -> Path:
    skills = sorted(p for p in SKILLS_DIR.iterdir() if (p / "SKILL.md").is_file()) if SKILLS_DIR.is_dir() else []
    if name:
        p = SKILLS_DIR / name
        if not (p / "SKILL.md").is_file():
            raise ReleaseError(f"找不到 skills/{name}/SKILL.md")
        return p
    if len(skills) != 1:
        raise ReleaseError("skills/ 下有多个技能，请指定技能名：" + "、".join(p.name for p in skills))
    return skills[0]


def main() -> int:
    ap = argparse.ArgumentParser(description="发布技能到 ClawHub 和 SkillHub")
    ap.add_argument("skill", nargs="?", help="skills/ 下的目录名；只有一个技能时可省略")
    ap.add_argument("--target", choices=("all", "clawhub", "skillhub"), default="all")
    ap.add_argument("--dry-run", action="store_true", help="只检查和预检，不发布")
    ap.add_argument("--no-wait", action="store_true", help="提交后不等待安全扫描结果")
    ap.add_argument("--allow-dirty", action="store_true", help="允许未提交或未推送（不记录源码 commit）")
    ap.add_argument("--timeout", type=int, default=20, help="等待扫描的分钟数，默认 20")
    args = ap.parse_args()
    targets = ("clawhub", "skillhub") if args.target == "all" else (args.target,)

    try:
        skill_dir = pick_skill(args.skill)
        step(f"检查 {skill_dir.relative_to(REPO)}")
        meta = read_meta(skill_dir)
        slug, version = meta["slug"], meta["version"]
        changelog = changelog_for(skill_dir, version)
        info(f"  ✓ {meta['displayName']}（{slug}）{version}")

        clis = {}
        if "clawhub" in targets:
            clis["clawhub"] = find_cli("clawhub") or ""
            if not clis["clawhub"]:
                raise ReleaseError("找不到 clawhub CLI：npm i -g clawhub，然后 clawhub login")
            who = run([clis["clawhub"], "whoami"], check=False)
            if who.returncode != 0:
                raise ReleaseError("ClawHub 未登录：运行 clawhub login")
            info(f"  ✓ ClawHub 账号 {who.stdout.strip().splitlines()[-1]}")
            if clawhub_stage(clis["clawhub"], slug, version) == "published":
                raise ReleaseError(f"ClawHub 上已有 {slug}@{version}，先在 SKILL.md 和 CHANGELOG.md 里升版本号")
        if "skillhub" in targets:
            clis["skillhub"] = find_cli("skillhub", [Path.home() / ".local/bin/skillhub"]) or ""
            if not clis["skillhub"]:
                raise ReleaseError("找不到 skillhub CLI：见 https://skillhub.cn/tutorials 第三步")
            who = run([clis["skillhub"], "--skip-self-upgrade", "auth", "whoami"], check=False)
            if who.returncode != 0 or "handle" not in who.stdout:
                raise ReleaseError("SkillHub 未登录：skillhub login --key <skh_...> --host https://api.skillhub.cn")
            handle = next((l.split(":", 1)[1].strip() for l in who.stdout.splitlines() if l.strip().startswith("handle")), "?")
            info(f"  ✓ SkillHub 账号 {handle}")
            if skillhub_version(slug) == version:
                raise ReleaseError(f"SkillHub 上已有 {slug}@{version}，先在 SKILL.md 和 CHANGELOG.md 里升版本号")

        source = git_source(skill_dir, args.allow_dirty or args.dry_run)
        if source:
            info(f"  ✓ 源码 {source['repo']}@{source['commit'][:7]} {source['path']}")

        step("自测")
        self_test(skill_dir)

        with tempfile.TemporaryDirectory(prefix="skill-release-") as tmp:
            step("打包")
            pkg = stage(skill_dir, Path(tmp))
            ok = True
            if "clawhub" in clis:
                step("ClawHub " + ("预检" if args.dry_run else "发布"))
                clawhub_publish(clis["clawhub"], pkg, meta, changelog, source, args.dry_run)
            if "skillhub" in clis:
                step("SkillHub " + ("预检" if args.dry_run else "发布"))
                skillhub_publish(clis["skillhub"], pkg, changelog, args.dry_run)
        if args.dry_run or args.no_wait:
            info("\n完成。" + ("（dry-run，未发布）" if args.dry_run else "未等待扫描结果。"))
            return 0

        timeout_s = args.timeout * 60
        if "clawhub" in clis:
            step("等待 ClawHub 安全扫描")
            ok = clawhub_wait(clis["clawhub"], slug, version, timeout_s) and ok
        if "skillhub" in clis:
            step("等待 SkillHub 安全扫描")
            ok = skillhub_wait(slug, version, timeout_s) and ok
        info("\n全部完成。" if ok else "\n有社区未通过或仍在审核，见上方输出。")
        return 0 if ok else 1
    except ReleaseError as e:
        print(f"\n✗ {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
