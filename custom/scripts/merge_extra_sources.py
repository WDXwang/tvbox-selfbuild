#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把指定接口（整份配置）里能独立工作的站点并进内置配置。

规则（Box 一个 APK 只认一个 spider）：
    1) api 以 http 开头（远程 js/jar）或 type 0/1 的站点：不依赖 spider，任何来源都并入；
    2) api 是 csp_*/py_* 的内置爬虫站点：只有"该接口的 spider 与内置 spider 一致"时才并入，
       否则并入后必然失效，故跳过；
    3) 内置 spider 取"含 csp 站点最多的那个接口"的 spider。

输入：custom/config/app_info.json 的 extraInterfaces
输出：dist/extra.json  {"spider": "...", "sites": [...], "reports": [...]}
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from typing import Dict, List
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tvbox_lib as T  # noqa: E402

UA = {"User-Agent": ("Mozilla/5.0 (Linux; Android 13; SmartTV) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
      "Accept": "application/json,text/plain,*/*"}


def idna_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc
    if not host:
        return url
    try:
        host.encode("ascii")
        return url
    except UnicodeEncodeError:
        pass
    prefix = ""
    if "@" in host:
        prefix, host = host.split("@", 1)
        prefix += "@"
    try:
        host = host.encode("idna").decode("ascii")
    except Exception:  # noqa: BLE001
        return url
    return urlunsplit((parts.scheme, prefix + host, parts.path, parts.query, parts.fragment))


def fetch(url: str, timeout: float) -> Dict:
    req = urllib.request.Request(idna_url(url), headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return T.loads_lenient(r.read().decode("utf-8", "ignore"))


def sites_of(cfg: Dict) -> List[Dict]:
    return [s for s in T.sites_of(cfg)
            if not T.is_blocked(s) and not T.is_maccms_site(s)]


def main() -> int:
    root = "."
    ap_timeout = 12.0
    info_p = "custom/config/app_info.json"
    try:
        info = json.load(open(info_p, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        info = {}
    cands = info.get("extraInterfaces") or []
    if not cands:
        print("跳过：未配置 extraInterfaces")
        return 0

    loaded = []
    for c in cands:
        name, url = str(c.get("name") or "接口"), str(c.get("url") or "")
        if not url:
            continue
        try:
            cfg = fetch(url, ap_timeout)
            ss = sites_of(cfg)
            loaded.append({"name": name, "url": url, "cfg": cfg, "sites": ss,
                           "spider": str(cfg.get("spider") or "")})
            print(f"  ✓ {name}: {len(ss)} 站，spider {'有' if cfg.get('spider') else '无'}")
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {name}: 拉取失败 {type(e).__name__}")

    if not loaded:
        print("没有可用接口，跳过")
        return 0

    def csp_count(x):
        return sum(1 for s in x["sites"] if str(s.get("api") or "").startswith(("csp_", "py_")))

    primary = max(loaded, key=csp_count)
    builtin_spider = primary["spider"] if csp_count(primary) > 0 else ""

    out_sites, reports = [], []
    for src in loaded:
        kept = skipped = 0
        for s in src["sites"]:
            api = str(s.get("api") or "")
            need_spider = api.startswith(("csp_", "py_"))
            if need_spider and builtin_spider and src["spider"] != builtin_spider:
                skipped += 1
                continue
            item = {k: v for k, v in s.items() if not str(k).startswith("_")}
            item["api"] = api
            item["_src"] = src["name"]
            out_sites.append(item)
            kept += 1
        reports.append(f"{src['name']}: 并入 {kept} 站，跳过 {skipped} 站（spider 不匹配）")

    payload = {"spider": builtin_spider, "sites": out_sites, "reports": reports}
    os.makedirs("dist", exist_ok=True)
    with open("dist/extra.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    print(f"额外接口 -> dist/extra.json：{len(out_sites)} 站，spider={builtin_spider[:50] or '空'}")
    for r in reports:
        print("  " + r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
