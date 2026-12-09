#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把校验后的配置写进 App 资产，成为“离线内置配置”，并生成预置地址清单。

产物：
    app/src/main/assets/builtin/tvbox.json     主内置配置（自用源 + 实测线路）
    app/src/main/assets/builtin/full-<n>.json  完整备用仓（含各自 spider，可整仓切换）
    app/src/main/assets/builtin/meta.json      构建信息（日期/站点数/来源）
    dist/presets.txt                            App 内“配置历史”预置项

用法：
    python3 merge_assets.py --root <Box 仓库根目录>
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sys
from typing import List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tvbox_lib as T  # noqa: E402


def load_fallback(root: str) -> dict:
    """没有 dist 时，退回用自用源文件里的内联配置。"""
    p = os.path.join(root, "custom/config/user_sources.json")
    if not os.path.isfile(p):
        p = os.path.join(root, "custom/config/user_sources.example.json")
    if os.path.isfile(p):
        try:
            raw = json.loads(open(p, encoding="utf-8").read())
            cfg = raw.get("config")
            if isinstance(cfg, dict) and cfg.get("sites"):
                return cfg
        except Exception:
            pass
    return {"name": "空配置（等待填写自用源）", "sites": []}


def sanitize_for_app(cfg: dict) -> dict:
    """只保留 Box 解析的字段，避免私有 / 调试字段进 APK。"""
    out = {}
    for k in ("name", "spider", "wallpaper", "logo", "lives", "parses", "flags",
              "rules", "doh", "ads", "livePlayHeaders"):
        if k in cfg and cfg[k]:
            out[k] = cfg[k]
    sites = []
    for s in cfg.get("sites") or []:
        if not isinstance(s, dict):
            continue
        item = {k: v for k, v in s.items() if not str(k).startswith("_")}
        if not item.get("key") or not item.get("api"):
            continue
        if T.is_maccms_site(item):
            continue
        try:
            item["type"] = int(item.get("type") or 0)
        except Exception:
            item["type"] = 0
        sites.append(item)
    out["sites"] = sites
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--dist", default="dist")
    ap.add_argument("--backups", type=int, default=2, help="内置完整备用仓数量")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    dist = os.path.join(root, args.dist) if not os.path.isabs(args.dist) else args.dist
    assets = os.path.join(root, "app/src/main/assets/builtin")
    os.makedirs(assets, exist_ok=True)

    main_cfg_path = os.path.join(dist, "tvbox.json")
    if os.path.isfile(main_cfg_path):
        cfg = json.loads(open(main_cfg_path, encoding="utf-8").read())
        source_desc = "dist/tvbox.json（每日校验产物）"
    else:
        cfg = load_fallback(root)
        source_desc = "custom/config/user_sources.json（内联兜底）"

    clean = sanitize_for_app(cfg)

    # [TVB-CUSTOM:EXTRA] 并入指定接口站点；站点里的 GitHub 直链统一走加速前缀
    try:
        info = json.loads(open(os.path.join(root, "custom/config/app_info.json"),
                               encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        info = {}
    gacc = (info.get("ghAccelPrefix") or "").strip()

    def accel_url(u: str) -> str:
        if not gacc or not u:
            return u
        for host in ("https://raw.githubusercontent.com/", "https://github.com/",
                     "https://gist.githubusercontent.com/"):
            if u.startswith(host):
                return gacc + u
        return u

    extra_p = os.path.join(dist, "extra.json")
    if os.path.isfile(extra_p):
        try:
            extra = json.loads(open(extra_p, encoding="utf-8").read())
        except Exception:  # noqa: BLE001
            extra = {}
        sp = str(extra.get("spider") or "")
        if sp and not clean.get("spider"):
            clean["spider"] = accel_url(sp)
            print(f"内置 spider 取自额外接口：{sp[:60]}")
        used_keys = {str(x.get("key") or "") for x in clean["sites"]}
        used_apis = {str(x.get("api") or "") for x in clean["sites"]}
        for s in extra.get("sites") or []:
            api = str(s.get("api") or "")
            if not api or api in used_apis:
                continue
            item = {k: v for k, v in s.items() if not str(k).startswith("_")}
            item["api"] = accel_url(api)
            base_key = str(item.get("key") or "") or ("ex" + str(len(used_keys)))
            key, n = base_key, 2
            while key in used_keys:
                key = base_key + "_" + str(n)
                n += 1
            item["key"] = key
            used_keys.add(key)
            used_apis.add(api)
            if not item.get("name"):
                item["name"] = key
            clean["sites"].append(item)
        for r in extra.get("reports") or []:
            print("  " + str(r))
    for s in clean["sites"]:
        s["api"] = accel_url(str(s.get("api") or ""))
    if not clean["sites"]:
        print("[警告] 内置配置没有站点，App 首次启动会提示配置为空。请填好自用源后重跑。")
    with open(os.path.join(assets, "tvbox.json"), "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=1)

    # 完整备用仓（保留 spider，整仓切换即可用）
    presets: List[str] = ["内置自用仓（离线）|assets://builtin/tvbox.json"]
    collected_p = os.path.join(dist, "collected.json")
    if args.backups > 0 and os.path.isfile(collected_p):
        collected = json.loads(open(collected_p, encoding="utf-8").read())
        cands = [c for c in collected.get("configs", [])
                 if c.get("ok") and c.get("kind") == "single" and int(c.get("site_count") or 0) > 10]
        cands.sort(key=lambda c: -int(c.get("site_count") or 0))
        picked = []
        for c in cands:
            if len(picked) >= args.backups:
                break
            if any(p["url"] == c["url"] for p in picked):
                continue
            picked.append(c)
        for i, c in enumerate(picked, 1):
            r = T.http_get(c["url"], timeout=15, retries=2)
            if not r.ok:
                continue
            try:
                full = T.loads_lenient(r.text)
            except Exception:
                continue
            if not isinstance(full, dict) or not T.sites_of(full):
                continue
            # 完整仓也要剔除成人/违规站点与苹果CMS采集线路，避免混入内置包
            clean_sites = [x for x in T.sites_of(full)
                           if not T.is_blocked(x) and not T.is_maccms_site(x)]
            if len(clean_sites) < 10:
                continue
            if len(clean_sites) != len(T.sites_of(full)):
                if isinstance(full.get("sites"), list):
                    full["sites"] = clean_sites
                elif isinstance(full.get("video"), dict) and isinstance(full["video"].get("sites"), list):
                    full["video"]["sites"] = clean_sites
            name = f"full-{i}"
            with open(os.path.join(assets, name + ".json"), "w", encoding="utf-8") as f:
                json.dump(full, f, ensure_ascii=False, indent=1)
            label = (c.get("name") or c["url"].split("/")[-1])[:20]
            presets.append(f"完整仓 {label}（内置 {len(clean_sites)} 站）|assets://builtin/{name}.json")

    repo = os.environ.get("TVB_DATA_REPO") or os.environ.get("GITHUB_REPOSITORY", "")
    if repo:
        presets.append(f"云端每日校验仓|https://raw.githubusercontent.com/{repo}/main/dist/tvbox.json")

    # 自用接口（整份配置地址）预置：只放实测可用的，点一下即可切换
    iface_p = os.path.join(dist, "interfaces.json")
    if os.path.isfile(iface_p):
        try:
            iface = json.loads(open(iface_p, encoding="utf-8").read())
        except Exception:  # noqa: BLE001
            iface = {}
        ok_items = [i for i in (iface.get("items") or []) if i.get("ok")]
        ok_items.sort(key=lambda i: -int(i.get("sites") or 0))
        for i in ok_items[:20]:
            label = (i.get("name") or "接口")[:14]
            presets.append(f"接口 {label}（{i.get('sites')} 站）|{i['url']}")

    # [TVB-CUSTOM:ACCEL] GitHub 加速前缀：只改写 GitHub 直链，本地 assets 与其他地址不动
    try:
        info = json.loads(open(os.path.join(root, "custom/config/app_info.json"),
                               encoding="utf-8").read())
        gacc = (info.get("ghAccelPrefix") or "").strip()
    except Exception:  # noqa: BLE001
        gacc = ""

    def accel(line: str) -> str:
        if "|" not in line:
            return line
        name, url = line.split("|", 1)
        for host in ("https://raw.githubusercontent.com/", "https://github.com/",
                     "https://gist.githubusercontent.com/"):
            if url.startswith(host):
                return name + "|" + gacc + url
        return line

    if gacc:
        presets = [accel(x) for x in presets]
        for fname in sorted(os.listdir(assets)):
            if not (fname.startswith("full-") and fname.endswith(".json")):
                continue
            fp = os.path.join(assets, fname)
            try:
                cfg = json.loads(open(fp, encoding="utf-8").read())
            except Exception:  # noqa: BLE001
                continue
            sp = str(cfg.get("spider") or "")
            for host in ("https://raw.githubusercontent.com/", "https://github.com/"):
                if sp.startswith(host):
                    cfg["spider"] = gacc + sp
                    with open(fp, "w", encoding="utf-8") as f:
                        json.dump(cfg, f, ensure_ascii=False, indent=1)
                    break
        print(f"加速前缀 {gacc} 已应用于预置与完整仓 spider")

    with open(os.path.join(dist, "presets.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(presets) + "\n")
    os.makedirs(dist, exist_ok=True)

    meta = {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "sites": len(clean["sites"]),
        "source": source_desc,
        "presets": len(presets),
    }
    with open(os.path.join(assets, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)

    print(f"内置配置 -> {assets}/tvbox.json（{len(clean['sites'])} 站点，来源：{source_desc}）")
    print(f"预置地址 {len(presets)} 条 -> dist/presets.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
