#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""巡检用户收集的“接口”（整份 TVBox 配置地址）是否还能打开。

输入：custom/sources/interfaces.txt（名称|URL，由 import_interfaces.py 生成）
输出：
    dist/interfaces.json  每条接口的体检结果（供 merge_assets.py 生成预置配置）
    dist/interfaces.md    人类可读报告

判定：
    multi   地址返回 JSON 且含非空 urls[]     -> 多仓（App 内可直接当配置用）
    single  地址返回 JSON 且含 sites[]        -> 单仓，可直接当配置用
    unknown 返回的不是 TVBox 配置（HTML 页/纯文本/空） -> 记入报告但不预置
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Dict, List, Tuple
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tvbox_lib as T  # noqa: E402

UA = ("Mozilla/5.0 (Linux; Android 13; TV) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Mobile Safari/537.36 TVBox/1.0")


def idna_url(url: str) -> str:
    """把中文/全角域名转成 punycode，urllib 只认 ASCII 主机名。"""
    parts = urlsplit(url.strip())
    host = parts.netloc
    if not host:
        return url
    try:
        host.encode("ascii")
        return url
    except UnicodeEncodeError:
        pass
    if "@" in host:
        user, host = host.split("@", 1)
        prefix = user + "@"
    else:
        prefix = ""
    try:
        host = host.encode("idna").decode("ascii")
    except Exception:  # noqa: BLE001
        return url
    return urlunsplit((parts.scheme, prefix + host, parts.path, parts.query, parts.fragment))


def probe(item: Tuple[str, str], timeout: float) -> Dict:
    name, url = item
    t0 = time.time()
    out = {"name": name, "url": url, "ok": False, "kind": "unknown",
           "http": 0, "ms": 0, "sites": 0, "detail": ""}
    req = urllib.request.Request(idna_url(url), headers={
        "User-Agent": UA,
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out["http"] = r.getcode()
            body = r.read(600_000)
    except urllib.error.HTTPError as e:
        out["http"] = e.code
        out["ms"] = int((time.time() - t0) * 1000)
        out["detail"] = f"HTTP {e.code}"
        return out
    except Exception as e:  # noqa: BLE001
        out["ms"] = int((time.time() - t0) * 1000)
        out["detail"] = f"连接失败 {type(e).__name__}"
        return out

    out["ms"] = int((time.time() - t0) * 1000)
    text = body.decode("utf-8", "ignore").lstrip("\ufeff \r\n\t")
    if not text or text[:1] not in "{[":
        out["detail"] = "返回的不是 JSON（多为网页/空响应）"
        return out
    try:
        data = T.loads_lenient(text)
    except Exception as e:  # noqa: BLE001
        out["detail"] = f"JSON 解析失败 {e}"
        return out

    if isinstance(data, dict):
        urls = data.get("urls")
        if isinstance(urls, list) and urls:
            out.update(ok=True, kind="multi", sites=len(urls), detail=f"多仓 {len(urls)} 个仓库")
            return out
        sites = T.sites_of(data)
        if sites:
            clean = [s for s in sites if not T.is_blocked(s)]
            out.update(ok=True, kind="single", sites=len(clean),
                       detail=f"单仓 {len(clean)} 个站点")
            return out
        out["detail"] = "JSON 里没有 urls/sites"
        return out
    if isinstance(data, list) and data:
        out.update(ok=True, kind="multi", sites=len(data), detail=f"仓库数组 {len(data)} 条")
        return out
    out["detail"] = "JSON 结构无法识别"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="custom/sources/interfaces.txt")
    ap.add_argument("--out", default="dist/interfaces.json")
    ap.add_argument("--report", default="dist/interfaces.md")
    ap.add_argument("--timeout", type=float, default=8.0)
    ap.add_argument("--concurrency", type=int, default=16)
    args = ap.parse_args()

    if not os.path.isfile(args.input):
        print(f"跳过：未找到 {args.input}")
        return 0
    items: List[Tuple[str, str]] = []
    for line in open(args.input, encoding="utf-8"):
        line = line.strip()
        if not line or "|" not in line:
            continue
        name, url = line.split("|", 1)
        if url.startswith("http"):
            items.append((name.strip(), url.strip()))
    if not items:
        print("跳过：接口清单为空")
        return 0

    print(f"接口巡检：{len(items)} 条，并发 {args.concurrency}，超时 {args.timeout}s")
    results: List[Dict] = []
    with cf.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as ex:
        futs = [ex.submit(probe, it, args.timeout) for it in items]
        done = 0
        for f in cf.as_completed(futs):
            try:
                results.append(f.result())
            except Exception as e:  # noqa: BLE001
                results.append({"name": "?", "url": "?", "ok": False, "kind": "unknown",
                                "http": 0, "ms": 0, "sites": 0, "detail": f"异常 {e}"})
            done += 1
            if done % 20 == 0:
                print(f"  已巡检 {done}/{len(items)}")

    order = {"multi": 0, "single": 1, "unknown": 2}
    results.sort(key=lambda r: (0 if r["ok"] else 1, order.get(r["kind"], 3), -r["sites"], r["name"]))
    alive = [r for r in results if r["ok"]]
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    payload = {
        "generated": datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(results),
        "alive": len(alive),
        "items": results,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    def cell(v) -> str:
        return str(v).replace("|", "｜").replace("\n", " ")

    lines = [f"# 自用接口体检（{payload['generated']}）", "",
             f"共 {len(results)} 条，可用 **{len(alive)}** 条。", "",
             "| 名称 | 类型 | 站点/仓库 | 耗时 | 地址 |", "| --- | --- | --- | --- | --- |"]
    for r in results:
        if not r["ok"]:
            continue
        lines.append(f"| {cell(r['name'])[:20]} | {r['kind']} | {r['sites']} | {r['ms']}ms | "
                     f"{cell(r['url'])[:70]} |")
    lines += ["", "## 打不开的接口", "", "| 名称 | 结果 | 地址 |", "| --- | --- | --- |"]
    for r in results:
        if r["ok"]:
            continue
        lines.append(f"| {cell(r['name'])[:20]} | {cell(r['detail'])[:34]} | {cell(r['url'])[:70]} |")
    with open(args.report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"可用 {len(alive)}/{len(results)} 条 -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
