#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验线路可用性并产出可直接被 Box 使用的单仓配置。

输入：dist/collected.json（聚合采集结果）、custom/config/user_sources.json（自用源）
输出：
    dist/tvbox.json     单仓配置（自用源 + 实测通过的聚合线路），用作 APK 内置默认
    dist/warehouse.json 多仓配置（健康仓库清单，供 FongMi 系基座或备用）
    dist/report.md      人类可读的校验报告
    dist/history/<时间>.json  历史快照（用于观察线路生命周期）

判定分级：
    direct  type 0/1 采集接口，实测 ?ac=list 是否返回分类/条目 —— 最可靠
    file    type 3 指向 .js/.jar/.py 爬虫文件，探测文件是否可下载 —— 资源可达
    spider  type 3 内置爬虫类名（csp_*），依赖所在配置的 spider，无法脱离原仓实测 —— 不参与自动合并
    local   assets:// / clan:// 等本地引用 —— 保留
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime
import json
import os
import sys
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tvbox_lib as T  # noqa: E402


def load_user_sources(path: str, timeout: float) -> Tuple[dict, str]:
    """读取自用源，返回 (config, 说明)。"""
    if not os.path.isfile(path):
        example = path.replace(".json", ".example.json")
        if os.path.isfile(example):
            return {}, "未提供自用源（使用示例模板，内置配置仅含采集线路）"
        return {}, "未找到自用源文件"
    with open(path, "r", encoding="utf-8") as f:
        try:
            raw = T.loads_lenient(f.read())
        except Exception as e:  # noqa: BLE001
            return {}, f"自用源文件解析失败: {e}"
    if not isinstance(raw, dict):
        return {}, "自用源文件格式不对（应为 JSON 对象）"

    config_url = str(raw.get("config_url") or "").strip()
    if config_url:
        r = T.http_get(config_url, timeout=timeout, retries=2)
        if not r.ok:
            return {}, f"自用源地址拉取失败: {r.error or r.status}"
        try:
            cfg = T.loads_lenient(r.text)
        except Exception as e:  # noqa: BLE001
            return {}, f"自用源地址 JSON 解析失败: {e}"
        if isinstance(cfg, dict):
            cfg["__base__"] = r.url or config_url
            cfg["_config_url"] = config_url
            return cfg, f"远程自用源 {config_url}"

    inner = raw.get("config")
    if isinstance(inner, dict):
        return inner, "内联自用源 config"
    if isinstance(raw.get("sites"), list):
        return raw, "内联自用源（顶层 sites）"
    return {}, "自用源为空（等待填写 config_url 或 config）"


def normalize_site_key(site: dict) -> str:
    return str(site.get("key") or site.get("name") or "").strip()


def site_refs_resolved(site: dict, base: str) -> dict:
    """把相对 api / jar / ext 补全为绝对地址，避免合并后失效。"""
    s = dict(site)
    api = str(s.get("api") or "")
    if api and not api.startswith(("assets://", "clan://", "file://", "http://", "https://")):
        s["api"] = T.abs_url(base, api)
    jar = str(s.get("jar") or "")
    if jar and not jar.startswith(("http://", "https://", "assets://", "clan://")):
        s["jar"] = T.abs_url(base, jar)
    ext = s.get("ext")
    if isinstance(ext, str) and ext.strip().startswith("./"):
        s["ext"] = T.abs_url(base, ext.strip())
    return s


def probe_one(item: dict, timeout: float, origin: str) -> dict:
    site = item["site"]
    base = item.get("_base") or ""
    kind, api = T.classify_api(site, base)
    out = {
        "name": str(site.get("name") or site.get("key") or ""),
        "key": normalize_site_key(site),
        "type": T.site_type(site),
        "kind": kind,
        "api": api,
        "origin": origin,
        "origin_name": item.get("_origin_name") or "",
        "ok": False,
        "ms": 0,
        "classes": 0,
        "items": 0,
        "detail": "",
        "score": 0,
    }
    jar = str(site.get("jar") or "").split(";md5;")[0]
    if jar:
        rj = T.probe_file(jar, timeout=timeout)
        if not rj.get("ok"):
            out.update(ok=False, detail="jar不可达")
            return out
    if kind == "direct":
        r = T.probe_direct(api, timeout=timeout)
        out.update(ok=r["ok"], ms=r["ms"], classes=r["classes"],
                   items=r["items"], detail=r["detail"])
        if r["ok"]:
            out["score"] = max(30, 100 - min(45, int(r["ms"] / 80)))
        return out
    if kind == "file":
        url = api.split(";md5;")[0]
        low_url = url.lower()
        if low_url.endswith(".js") or ".js" in low_url:
            # js 线路额外校验：HTML 错误页 / 无模块导出 / 依赖失效 CDN 都会让客户端 QuickJS 崩溃，源头剔除
            r = T.probe_js_module(url, timeout=timeout)
            ok, detail = r["ok"], r["detail"]
            if ok and "pages.dev" in url:
                ok, detail = False, "api位于失效CDN(pages.dev)"
            if ok:
                ext_url = str(site.get("ext") or "").split(";md5;")[0]
                if ext_url.lower().endswith(".js"):
                    d = T.probe_js_deps(ext_url, timeout=timeout)
                    if not d["ok"]:
                        ok, detail = False, d["detail"]
            out.update(ok=ok, ms=r["ms"], detail=detail)
            out["score"] = 60 if ok else 0
            return out
        r = T.probe_file(url, timeout=timeout)
        out.update(ok=r["ok"], ms=r["ms"], detail=r["detail"])
        out["score"] = 60 if r["ok"] else 0
        return out
    if kind == "spider":
        out.update(ok=True, detail="内置爬虫类，需原仓 spider", score=45)
        return out
    if kind == "local":
        out.update(ok=True, detail="本地/内置引用", score=40)
        return out
    out.update(ok=True, detail="无法远程判定，保留", score=30)
    return out


def cell(v) -> str:
    """Markdown 表格转义：站点名里常有 | 和换行。"""
    return str(v).replace("|", "｜").replace("\n", " ")


def build_report(stats: dict, rows: List[dict], dropped: List[dict],
                 configs: List[dict], user_note: str, date: str) -> str:
    def pct(a: int, b: int) -> str:
        return f"{(a / b * 100):.0f}%" if b else "-"

    lines = [
        f"# TVBox 线路校验报告 · {date}",
        "",
        f"- 自用源：{user_note}",
        f"- 采样配置：{stats['configs_ok']}/{stats['configs_total']} 可用",
        f"- 采集站点：{stats['collected']}（去重后），参与校验 {stats['probed']}",
        f"- 实测可用：{stats['direct_ok']} 直连 + {stats['file_ok']} 资源可达",
        f"- 合并进内置配置：{stats['merged_sites']} 个站点",
        "",
        "## 直连线路实测明细",
        "",
        "| 站点 | 类型 | 结果 | 延迟 | 分类/条目 | 来源 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in sorted(rows, key=lambda x: (x["kind"] != "direct", -x["score"], x["ms"]))[:60]:
        status = "✅ 可用" if r["ok"] else "❌ 失效"
        if r["kind"] == "spider":
            status = "⚠️ 未实测"
        elif r["kind"] == "file":
            status = "✅ 资源可达" if r["ok"] else "❌ 资源不可达"
        lines.append(
            f"| {cell(r['name'])[:22]} | {r['type']} | {status} | {r['ms']}ms | "
            f"{r['classes']}/{r['items']} | {cell(r['origin_name'])[:18]} |"
        )
    if dropped:
        lines += ["", "## 已剔除（探测失败）", "", "| 站点 | 类型 | 原因 | 来源 |", "| --- | --- | --- | --- |"]
        for d in dropped[:40]:
            lines.append(f"| {cell(d['name'])[:22]} | {d['type']} | {cell(d['detail'])[:40]} | {cell(d['origin_name'])[:18]} |")

    lines += ["", "## 源仓库健康度", "", "| 仓库 | 站点数 | 状态 |", "| --- | --- | --- |"]
    for c in configs[:30]:
        st = "✅" if c.get("ok") else "❌"
        lines.append(f"| {cell(c.get('name') or c.get('url'))[:28]} | {c.get('site_count', 0)} | {st} |")

    lines += ["", "> 说明：`spider` 类型站点（csp_*）依赖所在配置的 spider 包，无法脱离原仓实测，"
              "已保留在各自的完整配置里（见 dist/warehouse.json），不并入单仓配置以免失效。"]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collected", default="dist/collected.json")
    ap.add_argument("--user", default="custom/config/user_sources.json")
    ap.add_argument("--out", default="dist/tvbox.json")
    ap.add_argument("--warehouse", default="dist/warehouse.json")
    ap.add_argument("--report", default="dist/report.md")
    ap.add_argument("--history-dir", default="dist/history")
    ap.add_argument("--timeout", type=float, default=8.0)
    ap.add_argument("--concurrency", type=int, default=12)
    ap.add_argument("--max-auto", type=int, default=120, help="最多并入多少条聚合站点")
    args = ap.parse_args()

    now = datetime.datetime.now().astimezone()
    date = now.strftime("%Y-%m-%d %H:%M")

    collected: Dict = {}
    if os.path.isfile(args.collected):
        with open(args.collected, "r", encoding="utf-8") as f:
            collected = json.load(f)
    configs = collected.get("configs", [])
    items = [s for s in collected.get("sites", []) if not T.is_maccms_site(s)]
    cms_dropped = len(collected.get("sites", [])) - len(items)
    if cms_dropped:
        print(f"  已过滤 {cms_dropped} 个苹果CMS采集线路（type=1）")

    user_cfg, user_note = load_user_sources(args.user, args.timeout)
    user_base = user_cfg.get("__base__") or user_cfg.get("_config_url") or ""
    user_sites = [s for s in T.sites_of(user_cfg)
                  if not T.is_blocked(s) and not T.is_maccms_site(s)]

    tasks: List[dict] = []
    for s in user_sites:
        tasks.append({"site": s, "_base": user_base, "_origin_name": "自用源",
                      "_origin": user_cfg.get("_config_url") or "user", "_user": True})
    for it in items:
        tasks.append({"site": it, "_base": it.get("_base") or "",
                      "_origin_name": it.get("_origin_name") or "",
                      "_origin": it.get("_origin") or "", "_user": False})

    results: List[dict] = []
    with cf.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as ex:
        futs = {ex.submit(probe_one, t, args.timeout, t["_origin"]): t for t in tasks}
        done = 0
        for fut in cf.as_completed(futs):
            done += 1
            try:
                r = fut.result()
            except Exception as e:  # noqa: BLE001
                t = futs[fut]
                r = {"name": str(t["site"].get("name") or ""), "key": normalize_site_key(t["site"]),
                     "type": T.site_type(t["site"]), "kind": "unknown", "api": "", "origin": t["_origin"],
                     "origin_name": t["_origin_name"], "ok": False, "ms": 0, "classes": 0, "items": 0,
                     "detail": f"探测异常 {e}", "score": 0}
            r["_user"] = futs[fut]["_user"]
            r["_site"] = futs[fut]["site"]
            r["_base"] = futs[fut].get("_base", "")
            results.append(r)
            if done % 20 == 0:
                print(f"  已探测 {done}/{len(tasks)}")

    # 合并策略
    merged: List[dict] = []
    used_keys: set = set()
    dropped: List[dict] = []
    dedupe_apis: set = set()

    def push(site: dict, base: str, tag: str, res: dict) -> None:
        s = site_refs_resolved(site, base)
        key = normalize_site_key(s) or f"auto_{len(merged)}"
        while key in used_keys:
            key = key + "_2" if key + "_2" not in used_keys else key + "_3"
        used_keys.add(key)
        s["key"] = key
        if tag:
            s["name"] = f"{tag}{s.get('name') or key}"
        merged.append(s)

    # 1) 自用源：除“明确探测失败”外全部保留
    for r in results:
        if not r["_user"]:
            continue
        if r["ok"] or r["kind"] in ("spider", "local", "unknown"):
            push(r["_site"], r["_base"], "", r)
        else:
            dropped.append(r)

    # 2) 聚合线路：只并入自包含且实测通过的
    auto_results = [r for r in results if not r["_user"] and r["ok"]
                    and r["kind"] in ("direct", "file")]
    auto_results.sort(key=lambda x: (-x["score"], x["ms"], x["name"]))
    for r in auto_results:
        api_norm = r["api"].split(";md5;")[0]
        if api_norm in dedupe_apis:
            continue
        if len(merged) >= len([x for x in results if x["_user"]]) + args.max_auto:
            break
        dedupe_apis.add(api_norm)
        push(r["_site"], r["_base"], "[备] ", r)

    stats = {
        "configs_total": len(configs),
        "configs_ok": len([c for c in configs if c.get("ok")]),
        "collected": len(items),
        "probed": len(results),
        "direct_ok": len([r for r in results if r["ok"] and r["kind"] == "direct"]),
        "file_ok": len([r for r in results if r["ok"] and r["kind"] == "file"]),
        "merged_sites": len(merged),
        "dropped": len(dropped),
        "user_sites": len([r for r in results if r["_user"]]),
    }

    out_cfg: Dict = {}
    for k in ("wallpaper", "spider", "logo", "lives", "parses", "flags", "rules", "doh", "ads",
              "livePlayHeaders"):
        if k in user_cfg and user_cfg[k]:
            out_cfg[k] = user_cfg[k]
    if not out_cfg.get("spider"):
        # 配置未指定 spider 时，客户端加载 jar/py 线路会报“从缓存加载jar失败”，回退到备用仓的 spider
        try:
            extra_path = os.path.join(os.getcwd(), "dist", "extra.json")
            with open(extra_path, encoding="utf-8") as f:
                extra_spider = str((json.load(f) or {}).get("spider") or "")
            if extra_spider and T.probe_file(extra_spider.split(";md5;")[0], timeout=10).get("ok"):
                out_cfg["spider"] = extra_spider
                print("spider 回退到 extra.json:", extra_spider)
        except Exception as e:
            print("spider 回退失败:", e)
    base_name = str(user_cfg.get("name") or "自用+每日校验线路")
    out_cfg = {
        "name": f"{base_name}",
        **out_cfg,
        "sites": merged,
    }
    # 保证字段顺序：name 在最前即可，sites 必有
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out_cfg, f, ensure_ascii=False, indent=1)

    # 多仓清单：只保留有站点且可访问的配置，按站点数排序
    urls = []
    for c in configs:
        if not c.get("ok") or c.get("kind") != "single":
            continue
        if int(c.get("site_count") or 0) <= 0:
            continue
        urls.append({"url": c["url"], "name": c.get("name") or c["url"].split("/")[-1]})
    urls.sort(key=lambda x: -next((int(c.get("site_count") or 0) for c in configs
                                   if c["url"] == x["url"]), 0))
    with open(args.warehouse, "w", encoding="utf-8") as f:
        json.dump({"name": f"校验后的共享仓 {now:%Y-%m-%d}", "urls": urls}, f,
                  ensure_ascii=False, indent=1)

    report = build_report(stats, results, dropped, configs, user_note, date)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report)

    os.makedirs(args.history_dir, exist_ok=True)
    snap = {"time": now.isoformat(timespec="seconds"), **stats,
            "direct_ok_list": [r["name"] for r in results if r["ok"] and r["kind"] == "direct"],
            "dead_list": [r["name"] for r in dropped]}
    with open(os.path.join(args.history_dir, now.strftime("%Y%m%d-%H%M") + ".json"), "w",
              encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)

    print(json.dumps(stats, ensure_ascii=False))
    print(f"内置配置 -> {args.out}（{len(merged)} 站点）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
