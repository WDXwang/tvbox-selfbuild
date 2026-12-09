#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集共享 TVBox 线路（多仓/单仓自动展开），输出 dist/collected.json。

用法：
    python3 collect_sources.py \
        --aggregators custom/sources/aggregators.txt \
        --out dist/collected.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tvbox_lib as T  # noqa: E402


def read_aggregators(path: str) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    if not os.path.isfile(path):
        return items
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                name, url = [x.strip() for x in line.split("|", 1)]
            else:
                name, url = "", line
            if not url.startswith(("http://", "https://")):
                continue
            items.append({"name": name or url.split("/")[-1], "url": url})
    return items


def fetch_config(url: str, timeout: float, depth: int, visited: set,
                 logs: List[str]) -> List[Dict]:
    """返回展开后的配置列表（含多仓子仓）。"""
    if url in visited:
        return []
    visited.add(url)
    out: List[Dict] = []
    r = T.http_get(url, timeout=timeout, retries=2)
    if not r.ok:
        logs.append(f"[跳过] {url} -> {r.error or r.status}")
        out.append({"url": url, "name": "", "ok": False, "kind": "error",
                    "error": r.error or f"HTTP {r.status}", "sites": [], "spider": ""})
        return out

    try:
        cfg = T.loads_lenient(r.text)
    except Exception as e:  # noqa: BLE001
        logs.append(f"[跳过] {url} -> JSON 解析失败 {e}")
        out.append({"url": url, "name": "", "ok": False, "kind": "error",
                    "error": f"JSON 解析失败: {e}", "sites": [], "spider": ""})
        return out
    if not isinstance(cfg, dict):
        logs.append(f"[跳过] {url} -> 顶层不是对象")
        return out

    cfg["__base__"] = r.url or url
    if T.is_multi(cfg):
        kids = T.child_urls(cfg)
        logs.append(f"[多仓] {url} -> {len(kids)} 个子仓")
        if depth <= 0:
            out.append({"url": url, "name": "", "ok": True, "kind": "multi",
                        "sites": [], "spider": "", "children": len(kids),
                        "error": None})
            return out
        for name, kurl in kids:
            if kurl.startswith("http"):
                for c in fetch_config(kurl, timeout, depth - 1, visited, logs):
                    if name and not c.get("name"):
                        c["name"] = name
                    out.append(c)
        return out

    sites = T.sites_of(cfg)
    blocked = [s for s in sites if T.is_blocked(s)]
    sites = [s for s in sites if not T.is_blocked(s)]
    if blocked:
        logs.append(f"[过滤] {url} 剔除 {len(blocked)} 个成人/违规站点")
    cms = [s for s in sites if T.is_maccms_site(s)]
    sites = [s for s in sites if not T.is_maccms_site(s)]
    if cms:
        logs.append(f"[过滤] {url} 剔除 {len(cms)} 个苹果CMS采集线路")
    out.append({
        "url": url,
        "name": str(cfg.get("name") or "").strip(),
        "ok": True,
        "kind": "single",
        "sites": sites,
        "spider": str(cfg.get("spider") or ""),
        "lives": cfg.get("lives") if isinstance(cfg.get("lives"), list) else [],
        "parses": cfg.get("parses") if isinstance(cfg.get("parses"), list) else [],
        "error": None,
        "_base": r.url or url,
    })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--aggregators", nargs="+",
                    default=["custom/sources/aggregators.txt", "custom/sources/discovered.txt"])
    ap.add_argument("--out", default="dist/collected.json")
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--depth", type=int, default=1, help="多仓展开层数（默认 1）")
    args = ap.parse_args()

    aggs = []
    for path in args.aggregators:
        part = read_aggregators(path)
        print(f"  {path}: {len(part)} 条")
        aggs.extend(part)
    # 去重（同一个地址只采一次）
    uniq, seen_url = [], set()
    for a in aggs:
        if a["url"] in seen_url:
            continue
        seen_url.add(a["url"])
        uniq.append(a)
    aggs = uniq
    print(f"聚合源清单合计 {len(aggs)} 条")
    logs: List[str] = []
    visited: set = set()
    configs: List[Dict] = []
    for a in aggs:
        for c in fetch_config(a["url"], args.timeout, args.depth, visited, logs):
            if not c.get("name"):
                c["name"] = a["name"]
            configs.append(c)

    flat_sites: List[Dict] = []
    seen = set()
    for c in configs:
        base = c.get("_base") or c["url"]
        for s in c.get("sites") or []:
            api = str(s.get("api") or "").strip()
            key = (str(s.get("key") or "").strip(), api)
            if not api or key in seen:
                continue
            seen.add(key)
            item = dict(s)
            item["_base"] = base
            item["_origin"] = c["url"]
            item["_origin_name"] = c.get("name") or ""
            flat_sites.append(item)

    ok_cfg = [c for c in configs if c.get("ok")]
    report = {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "configs": [{k: v for k, v in c.items() if k != "sites"} | {"site_count": len(c.get("sites") or [])}
                    for c in configs],
        "summary": {
            "aggregators": len(aggs),
            "configs_total": len(configs),
            "configs_ok": len(ok_cfg),
            "unique_sites": len(flat_sites),
        },
        "sites": flat_sites,
        "logs": logs,
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"配置 {len(configs)}（可用 {len(ok_cfg)}），去重站点 {len(flat_sites)}")
    for line in logs[:20]:
        print("  ", line)
    print(f"已写出 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
