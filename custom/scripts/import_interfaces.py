#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把用户收集的“接口”清单（txt 文本 / xlsx 表格）规范化成 custom/sources/interfaces.txt。

输出格式：每行 `名称|URL`，供 validate_interfaces.py 巡检、merge_assets.py 生成预置配置。
用法：
    python3 custom/scripts/import_interfaces.py 接口目录或文件...
"""
from __future__ import annotations

import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

OUT = "custom/sources/interfaces.txt"
URL_RE = re.compile(r"https?://[^\s，。、,;；]+", re.I)
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

# 明显不是 TVBox 配置的地址（首页/文档页/直播源列表）
SKIP_HINTS = ("gunys.com", "yzyunhai.com", "kdocs.cn", "github.com/", ".m3u", "pastebin.com/raw")


def clean(u: str) -> str:
    return u.strip().strip("\"'").rstrip("。，,；;：:").strip()


def from_xlsx(path: str) -> list:
    rows, out = [], []
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(NS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(NS + "t")))
        for n in z.namelist():
            if not re.match(r"xl/worksheets/sheet\d+\.xml", n):
                continue
            root = ET.fromstring(z.read(n))
            for row in root.iter(NS + "row"):
                cells = []
                for c in row:
                    v = c.find(NS + "v")
                    val = ""
                    if v is not None:
                        if c.get("t") == "s":
                            idx = int(v.text)
                            val = shared[idx] if idx < len(shared) else ""
                        else:
                            val = v.text or ""
                    cells.append(val)
                if len(cells) >= 2:
                    rows.append((cells[0], cells[1]))
    for name, url in rows:
        u = clean(url)
        if not u.lower().startswith("http"):
            continue
        out.append((clean(name) or "接口", u))
    return out


def from_txt(path: str) -> list:
    out, cur = [], ""
    for raw in open(path, encoding="utf-8-sig", errors="ignore"):
        line = raw.strip().strip("\ufeff")
        if not line:
            continue
        m = URL_RE.search(line)
        if m:
            head = line[: m.start()].strip()
            if head and not head.lower().startswith("http"):
                cur = cur or head
            out.append((cur or "接口", clean(m.group(0))))
            if "：" in line[m.end():] or ":" in line[m.end():]:
                pass
        else:
            # 纯文本行当作下一条的名称，“接口”后缀去掉
            name = re.sub(r"接口$", "", line).strip()
            if name and len(name) <= 20 and "注意" not in name and "以下" not in name:
                cur = name
    return out


def main() -> int:
    paths = sys.argv[1:] or ["接口"]
    items = []
    for p in paths:
        if os.path.isdir(p):
            for base in sorted(os.listdir(p)):
                fp = os.path.join(p, base)
                if fp.lower().endswith(".xlsx"):
                    items += from_xlsx(fp)
                elif fp.lower().endswith((".txt", ".csv")):
                    items += from_txt(fp)
        elif p.lower().endswith(".xlsx"):
            items += from_xlsx(p)
        elif p.lower().endswith((".txt", ".csv")):
            items += from_txt(p)

    seen, clean_items = {}, []
    for name, url in items:
        key = url.lower().rstrip("/")
        if any(h in key for h in SKIP_HINTS):
            continue
        if key not in seen:
            seen[key] = name
            clean_items.append((name, url))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for name, url in clean_items:
            f.write(f"{name}|{url}\n")
    print(f"写入 {OUT}：{len(clean_items)} 条（去重后）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
