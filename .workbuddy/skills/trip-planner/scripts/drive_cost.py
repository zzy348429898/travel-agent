#!/usr/bin/env python3
"""查询驾车/打车路段的距离、耗时与高速过路费（高德 Web 服务 v5 驾车接口, show_fields=cost）。

高德 MCP 的 maps_direction_driving 不返回过路费，所以单独用本脚本查。

用法:
    # 单段
    python drive_cost.py --from 121.473701,31.230416 --to 120.160796,30.263346
    # 批量: JSON 数组 [{"id": "d1-3", "from": "lon,lat", "to": "lon,lat"}, ...]
    python drive_cost.py --batch legs.json
    # 可选: --strategy 32(默认推荐) / 34(高速优先) / 35(不走高速) / 36(少收费)
    #       --cartype 0(燃油,默认) / 1(纯电) / 2(插混)

输出: stdout 一段 JSON
    {"ok": bool, "results": [{"id", "distance_m", "duration_s", "toll_yuan", "toll_distance_m",
      "toll_roads": [...], "alternatives": [{"distance_m", "duration_s", "toll_yuan", "toll_distance_m"}],
      "error": ""}]}

Key 读取顺序(不会打印 Key):
    1. 环境变量 AMAP_WEB_KEY
    2. 工作区(及上级目录) .mcp.json / .codebuddy/mcp.json / .workbuddy/mcp.json 中 amap 服务 url 的 key=
    3. ~/.workbuddy/mcp.json、~/.workbuddy/.mcp.json 中 amap 服务 url 的 key=

过路费为 7 座及以下小客车标准; 法定免费通行节假日不会体现在接口结果里。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://restapi.amap.com/v5/direction/driving"
COORD_RE = re.compile(r"^-?\d+(\.\d+)?,-?\d+(\.\d+)?$")
MIN_INTERVAL = 0.35  # 秒, 串行调用间隔, 避免 QPS 限流


def find_key() -> str | None:
    if os.environ.get("AMAP_WEB_KEY"):
        return os.environ["AMAP_WEB_KEY"].strip()
    here = Path(__file__).resolve()
    candidates = []
    for p in here.parents:
        candidates += [p / ".mcp.json", p / ".codebuddy" / "mcp.json", p / ".workbuddy" / "mcp.json"]
    candidates += [Path.home() / ".workbuddy" / "mcp.json", Path.home() / ".workbuddy" / ".mcp.json"]
    for cfg in candidates:
        try:
            servers = json.loads(cfg.read_text(encoding="utf-8")).get("mcpServers", {})
        except (OSError, json.JSONDecodeError):
            continue
        for name, conf in servers.items():
            url = str((conf or {}).get("url", ""))
            if "amap" in name.lower() or "amap.com" in url:
                m = re.search(r"[?&]key=([^&]+)", url)
                if m:
                    return m.group(1)
    return None


def to_int(v, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def query(key: str, origin: str, dest: str, strategy: int, cartype: int):
    params = {
        "key": key, "origin": origin, "destination": dest,
        "strategy": strategy, "cartype": cartype, "show_fields": "cost",
    }
    url = f"{API}?{urllib.parse.urlencode(params)}"
    last = ""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = f"请求失败: {type(e).__name__}"
            time.sleep(1 + attempt)
            continue
        if str(data.get("status")) == "1":
            return data, ""
        last = f"{data.get('info')} ({data.get('infocode')})"
        if "QPS" in str(data.get("info", "")).upper() or "LIMIT" in str(data.get("info", "")).upper():
            time.sleep(1 + attempt)
            continue
        break
    return None, last


def summarize(path: dict) -> dict:
    cost = path.get("cost") or {}
    roads = []
    for st in path.get("steps") or []:
        sc = st.get("cost") or {}
        road = re.sub(r"(出口|入口|匝道)$", "", (sc.get("toll_road") or "").strip())
        if road and to_int(sc.get("toll_distance")) > 0 and road not in roads:
            roads.append(road)
    return {
        "distance_m": to_int(path.get("distance")),
        "duration_s": to_int(cost.get("duration")),
        "toll_yuan": to_int(cost.get("tolls")),
        "toll_distance_m": to_int(cost.get("toll_distance")),
        "toll_roads": roads,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="查询驾车路段过路费")
    ap.add_argument("--from", dest="origin", help="起点 lon,lat")
    ap.add_argument("--to", dest="dest", help="终点 lon,lat")
    ap.add_argument("--id", default="leg", help="单段模式下的标识")
    ap.add_argument("--batch", help="批量 JSON 文件路径")
    ap.add_argument("--strategy", type=int, default=32)
    ap.add_argument("--cartype", type=int, default=0)
    args = ap.parse_args()

    if args.batch:
        try:
            segs = json.loads(Path(args.batch).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(json.dumps({"ok": False, "error": f"读取批量文件失败: {e}", "results": []}, ensure_ascii=False))
            return 1
    elif args.origin and args.dest:
        segs = [{"id": args.id, "from": args.origin, "to": args.dest}]
    else:
        ap.error("需要 --from/--to 或 --batch")

    key = find_key()
    if not key:
        print(json.dumps({"ok": False, "error": "未找到高德 Key：设置 AMAP_WEB_KEY，或在 mcp.json 的 amap-maps url 中带 key=", "results": []}, ensure_ascii=False))
        return 1

    results, ok = [], True
    for i, seg in enumerate(segs):
        sid = seg.get("id", str(i))
        o, d = str(seg.get("from", "")).replace(" ", ""), str(seg.get("to", "")).replace(" ", "")
        if not (COORD_RE.match(o) and COORD_RE.match(d)):
            results.append({"id": sid, "error": "坐标格式应为 lon,lat"})
            ok = False
            continue
        if i:
            time.sleep(MIN_INTERVAL)
        data, err = query(key, o, d, args.strategy, args.cartype)
        if not data:
            results.append({"id": sid, "error": err})
            ok = False
            continue
        paths = (data.get("route") or {}).get("paths") or []
        if not paths:
            results.append({"id": sid, "error": "无可用路线"})
            ok = False
            continue
        main_path = summarize(paths[0])
        alts = [summarize(p) for p in paths[1:3]]
        for a in alts:
            a.pop("toll_roads", None)
        results.append({"id": sid, **main_path, "alternatives": alts, "error": ""})

    print(json.dumps({"ok": ok, "strategy": args.strategy, "results": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
