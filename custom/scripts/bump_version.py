#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每次构建自增版本号：versionCode 严格递增，versionName 带日期与构建序号。

version.json: {"code": 1000, "name": "1.0.0", "builds": 0}
输出：
    versionCode = code + builds
    versionName = name.<yyyymmdd>.<builds>

用法：
    python3 bump_version.py [--file custom/version.json] [--github-output]
"""

from __future__ import annotations

import argparse
import datetime
import json
import os


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="custom/version.json")
    ap.add_argument("--github-output", action="store_true")
    args = ap.parse_args()

    data = {"code": 1000, "name": "1.0.0", "builds": 0}
    if os.path.isfile(args.file):
        try:
            data.update(json.loads(open(args.file, encoding="utf-8").read()))
        except Exception:
            pass

    data["builds"] = int(data.get("builds") or 0) + 1
    code = int(data.get("code") or 1000) + data["builds"]
    base = str(data.get("name") or "1.0.0")
    version_name = f"{base}.{datetime.date.today():%Y%m%d}.{data['builds']}"

    with open(args.file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"versionCode={code} versionName={version_name}")
    out = os.environ.get("GITHUB_OUTPUT")
    if args.github_output and out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"code={code}\nname={version_name}\nbuilds={data['builds']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
