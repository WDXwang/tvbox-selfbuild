#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动发现在 GitHub 上共享的 TVBox 配置源，追加到 custom/sources/discovered.txt。

需要 GitHub Token（Actions 里用 secrets.GITHUB_TOKEN，本地用环境变量 GITHUB_TOKEN）：
    unauthenticated 搜索/遍历接口限流很低，几乎跑不动；带 token 后 5000 次/小时足够。

策略：
1. 搜索近 180 天内更新、star >= 5 的 tvbox 配置类仓库；
2. 遍历仓库文件树，挑选浅层、体积合理的 json 配置候选；
3. 逐个拉取校验：必须含 sites（且站点有 api）或 urls，才认定为“配置源”；
4. 结果写入 discovered.txt（去重、限量），供 collect_sources.py 一起采集。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import urllib.parse
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tvbox_lib as T  # noqa: E402

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"

# 文件名白名单（TVBox 配置常见命名）
NAME_HINTS = ("config", "api", "tvbox", "index", "main", "single", "multi",
              "warehouse", "box", "json", "多仓", "单仓", "one", "list", "source")
BAD_PATH_WORDS = ("adult", "porn", "18jin", "成人", "色情", "福利", "node_modules",
                  ".github", "test", "example")


def gh_get(url: str, token: Optional[str], timeout: float = 15.0) -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = T.http_get(url, timeout=timeout, retries=2, headers=headers)
    if not r.ok:
        raise RuntimeError(f"{r.error or r.status} {url}")
    return json.loads(r.text)


def search_repos(token: Optional[str], max_repos: int, days: int, min_stars: int) -> List[dict]:
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    q = f"tvbox in:name,description pushed:>{since} stars:>={min_stars}"
    url = f"{API}/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "updated", "order": "desc", "per_page": min(50, max_repos)})
    data = gh_get(url, token)
    return data.get("items", [])


def candidate_files(repo: dict, token: Optional[str], per_repo: int) -> List[dict]:
    branch = repo.get("default_branch") or "main"
    full = repo["full_name"]
    tree_url = f"{API}/repos/{full}/git/trees/{urllib.parse.quote(branch)}?recursive=1"
    try:
        tree = gh_get(tree_url, token, timeout=20)
    except Exception:
        return []
    out = []
    for node in tree.get("tree", []):
        if node.get("type") != "blob":
            continue
        path = node.get("path", "")
        low = path.lower()
        if not low.endswith(".json"):
            continue
        if any(w in low for w in BAD_PATH_WORDS):
            continue
        if node.get("size", 0) < 1024 or node.get("size", 0) > 3 * 1024 * 1024:
            continue
        base = os.path.basename(low)
        if not any(h in base for h in NAME_HINTS):
            continue
        if path.count("/") > 2:
            continue
        out.append({"repo": full, "branch": branch, "path": path, "size": node.get("size", 0)})
    # 浅层优先、名字更像配置的优先
    out.sort(key=lambda x: (x["path"].count("/"), 0 if "config" in x["path"].lower() else 1, len(x["path"])))
    return out[:per_repo]


def looks_like_config(text: str) -> bool:
    try:
        cfg = T.loads_lenient(text)
    except Exception:
        return False
    if not isinstance(cfg, dict):
        return False
    sites = T.sites_of(cfg)
    if sites and any(str(s.get("api") or "").strip() for s in sites):
        return True
    if isinstance(cfg.get("urls"), list) and cfg["urls"]:
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="custom/sources/discovered.txt")
    ap.add_argument("--max-repos", type=int, default=25)
    ap.add_argument("--per-repo", type=int, default=3)
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--min-stars", type=int, default=5)
    ap.add_argument("--max-lines", type=int, default=40, help="discovered.txt 最多保留多少条")
    ap.add_argument("--timeout", type=float, default=10.0)
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("[警告] 未设置 GITHUB_TOKEN，GitHub 接口大概率被限流，自动发现可能几乎无结果。")

    # 读已有清单，保持累积
    existing: List[str] = []
    if os.path.isfile(args.out):
        for line in open(args.out, encoding="utf-8"):
            s = line.strip()
            if s.startswith("http"):
                existing.append(s.split("|", 1)[-1].strip())

    try:
        repos = search_repos(token, args.max_repos, args.days, args.min_stars)
    except Exception as e:  # noqa: BLE001
        print(f"[失败] 仓库搜索失败：{e}")
        repos = []
    print(f"搜索到 {len(repos)} 个候选仓库")

    found: List[str] = []
    for repo in repos:
        full = repo["full_name"]
        if any(w in full.lower() for w in ("adult", "porn", "av")):
            continue
        files = candidate_files(repo, token, args.per_repo)
        for f in files:
            raw = f"{RAW}/{f['repo']}/{f['branch']}/{urllib.parse.quote(f['path'])}"
            if raw in existing or raw in found:
                continue
            r = T.http_get(raw, timeout=args.timeout, retries=1)
            if not r.ok:
                continue
            if looks_like_config(r.text):
                found.append(raw)
                print(f"  ✓ {full}/{f['path']}")
        if len(found) + len(existing) >= args.max_lines:
            break

    merged = existing + [u for u in found if u not in existing]
    merged = merged[: args.max_lines]
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("# 由 discover_sources.py 自动写入；如需排除，直接删除对应行\n")
        for u in merged:
            f.write(f"{u}\n")
    print(f"新增 {len(found)} 条，累计 {len(merged)} 条 -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
