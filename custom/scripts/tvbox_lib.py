#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TVBox 配置采集/校验公共库（仅标准库，可直接在 GitHub Actions 与本地运行）。

术语：
- 单仓配置：JSON 顶层含 sites，Box/TVBox 可直接当“配置地址”用；
- 多仓配置：JSON 顶层含 urls，指向若干子仓（FongMi 系支持，Box 不支持，需展开）。
"""

from __future__ import annotations

import json
import re
import socket
import ssl
import time
import urllib.parse
import urllib.request
import urllib.error
from typing import Any, Dict, Iterable, List, Optional, Tuple

UA = (
    "Mozilla/5.0 (Linux; Android 9; TVBox) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36"
)

# 不参与采集的站点关键词（成人/违规内容一律剔除）
BLOCK_WORDS = (
    # 通用
    "成人", "adult", "18禁", "十八禁", "伦理", "色情", "福利", "午夜",
    "porn", "av片", "三级", "里番", "无码", "有码", "h漫", "本子",
    # 常见成人资源站名/厂牌（宁可错杀，不进自用包）
    "秋霞", "麻豆", "蜜桃", "果冻传媒", "天美传媒", "星空传媒", "swag",
    "jable", "missav", "91制片", "杏吧", "含羞", "草榴", "汤头条",
    "黑料", "皇家华人", "精东", "乌鸦传媒", "扣扣传媒", "onlyfans",
)

SSL_CTX = ssl._create_unverified_context()


class HttpResp:
    __slots__ = ("url", "status", "text", "ms", "error", "headers")

    def __init__(self, url: str, status: int = 0, text: str = "", ms: int = 0,
                 error: Optional[str] = None, headers: Optional[dict] = None):
        self.url = url
        self.status = status
        self.text = text
        self.ms = ms
        self.error = error
        self.headers = headers or {}

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status < 400

    def __repr__(self) -> str:
        return f"<HttpResp {self.status} {self.ms}ms err={self.error}>"


def http_get(url: str, timeout: float = 10.0, retries: int = 1,
             headers: Optional[dict] = None, max_bytes: int = 4 * 1024 * 1024) -> HttpResp:
    """GET 请求，自动处理压缩与编码，返回文本。失败不抛异常。"""
    req_headers = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    if headers:
        req_headers.update(headers)
    last = HttpResp(url, error="unknown")
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers=req_headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
                raw = resp.read(max_bytes) or b""
                ctype = resp.headers.get("Content-Type", "")
                text = _decode(raw, ctype)
                last = HttpResp(url, getattr(resp, "status", 200), text,
                                int((time.time() - t0) * 1000), None,
                                dict(resp.headers))
            return last
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = _decode(e.read() or b"", e.headers.get("Content-Type", "") if e.headers else "")
            except Exception:
                pass
            last = HttpResp(url, e.code, body, int((time.time() - t0) * 1000), f"HTTP {e.code}")
            if e.code in (403, 404, 410, 451, 500, 502, 503, 504):
                return last
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError) as e:
            last = HttpResp(url, 0, "", int((time.time() - t0) * 1000), _short(e))
            if attempt < retries:
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            last = HttpResp(url, 0, "", int((time.time() - t0) * 1000), _short(e))
            break
    return last


def _short(e: Any) -> str:
    s = repr(e)
    return s[:120]


def _decode(raw: bytes, ctype: str) -> str:
    if "gzip" in (ctype or "") and raw[:2] == b"\x1f\x8b":
        try:
            import gzip
            raw = gzip.decompress(raw)
        except Exception:
            pass
    for enc in ("utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")


_JSON_TRAILING = re.compile(r",\s*([}\]])")


def loads_lenient(text: str) -> Any:
    """容错解析 JSON：去 BOM / 注释 / 末尾逗号。"""
    if text is None:
        raise ValueError("empty")
    s = text.lstrip("\ufeff").strip()
    start = min([i for i in (s.find("{"), s.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("no json start")
    s = s[start:]
    try:
        return json.loads(s)
    except Exception:
        pass
    # 去 // 与 /* */ 注释（不处理字符串内的转义，够用）
    s2 = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    s2 = re.sub(r"(?m)^\s*//.*$", "", s2)
    s2 = _JSON_TRAILING.sub(r"\1", s2)
    return json.loads(s2)


def is_multi(cfg: dict) -> bool:
    return "sites" not in cfg and isinstance(cfg.get("urls"), list)


def sites_of(cfg: dict) -> List[dict]:
    """兼容顶层 sites 与 video.sites 两种写法。"""
    if not isinstance(cfg, dict):
        return []
    if isinstance(cfg.get("sites"), list):
        return [s for s in cfg["sites"] if isinstance(s, dict)]
    video = cfg.get("video")
    if isinstance(video, dict) and isinstance(video.get("sites"), list):
        return [s for s in video["sites"] if isinstance(s, dict)]
    return []


def child_urls(cfg: dict) -> List[Tuple[str, str]]:
    """多仓：返回 [(name, url)]，url 已基于配置地址补全。"""
    out = []
    urls = cfg.get("urls")
    if not isinstance(urls, list):
        return out
    base = cfg.get("__base__", "")
    for item in urls:
        if isinstance(item, str):
            name, url = "", item
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("title") or "")
            url = str(item.get("url") or "")
        else:
            continue
        if not url:
            continue
        out.append((name or url, abs_url(base, url)))
    return out


def abs_url(base: str, ref: str) -> str:
    if not ref:
        return ref
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", ref):
        return ref
    if not base or not base.startswith("http"):
        return ref
    return urllib.parse.urljoin(base, ref)


def site_type(site: dict) -> int:
    try:
        return int(site.get("type") or 0)
    except Exception:
        return 0


_CLASS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{2,}$")


def classify_api(site: dict, base: str) -> Tuple[str, str]:
    """返回 (kind, resolved_api)。

    kind:
      direct  - type 0/1，可直接 HTTP 探测（采集接口）
      file    - type 3 且 api 指向 .js/.jar/.py 等可下载文件
      spider  - type 3 内置爬虫类名（csp_/py_ 等），必须由所在配置的 spider 提供，无法远程实测
      local   - assets:// / clan:// / 本地路径
      unknown - 其它
    """
    api = str(site.get("api") or "").strip()
    t = site_type(site)

    if api.startswith(("assets://", "clan://", "file://")):
        return "local", api

    if t in (0, 1):
        return "direct", abs_url(base, api)

    if t == 3:
        if _CLASS_RE.match(api) and not api.startswith(("http", "./", "/")):
            return "spider", api
        resolved = abs_url(base, api)
        if resolved.startswith("http"):
            return "file", resolved
        return "unknown", resolved

    if t == 4:
        resolved = abs_url(base, api)
        return ("direct" if resolved.startswith("http") else "unknown"), resolved

    resolved = abs_url(base, api)
    return ("file" if resolved.startswith("http") else "unknown"), resolved


# 已知成人资源站域名片段（用于按 api 地址兜底过滤，站点名看不出来时也能拦）
BLOCK_DOMAINS = (
    "qiuxia", "madou", "mitao", "91porn", "jable", "missav", "swag",
    "sehuatang", "t66y", "1024dh", "xchina", "hsex", "9porn", "av01",
)


def is_blocked(site: dict) -> bool:
    """站点名/键命中敏感词，或 api 域名命中成人站黑名单，均视为需剔除。"""
    blob = f"{site.get('name','')} {site.get('key','')}".lower()
    if any(w.lower() in blob for w in BLOCK_WORDS):
        return True
    api = str(site.get("api") or "").lower()
    host = api.split("://", 1)[-1].split("/", 1)[0] if api else ""
    return any(d in host for d in BLOCK_DOMAINS)


def is_maccms_site(site: dict) -> bool:
    """是否为苹果CMS采集线路（LibreTV 数据源同源），本项目一律不收录。

    TVBox 的 type 0(xml采集) / 1(json采集) 都是「整站采集接口」，
    不论 api 路径写成哪种变体（api.php、api_mac10.php、ls.php/vod…），一律剔除；
    只保留爬虫/资源类线路（type 3）与外部 api（type 4）。
    """
    return site_type(site) in (0, 1)


def probe_direct(api: str, timeout: float = 10.0) -> dict:
    """探测 type 0(xml)/1(json) 采集接口：请求 ?ac=list，统计分类与列表条数。"""
    if re.search(r"(^|[?&])ac=", api):
        url = api
    else:
        url = api + ("&" if "?" in api else "?") + "ac=list"
    r = http_get(url, timeout=timeout, retries=1)
    res = {"kind": "direct", "url": url, "ms": r.ms, "ok": False,
           "classes": 0, "items": 0, "status": r.status, "detail": ""}
    if not r.ok or not r.text:
        res["detail"] = r.error or f"HTTP {r.status}"
        return res
    body = r.text.strip()
    if body.startswith("{"):
        try:
            data = loads_lenient(body)
            cls = data.get("class") or data.get("classes") or data.get("types") or []
            lst = data.get("list") or data.get("data") or []
            res["classes"] = len(cls) if isinstance(cls, list) else 0
            res["items"] = len(lst) if isinstance(lst, list) else 0
            res["ok"] = res["classes"] > 0 or res["items"] > 0
            res["detail"] = f"JSON 分类{res['classes']}/列表{res['items']}"
            return res
        except Exception as e:  # noqa: BLE001
            res["detail"] = f"非标准 JSON: {_short(e)}"
            return res
    if body.startswith("<"):
        classes = len(re.findall(r"<ty\b", body)) or len(re.findall(r"<class\b", body))
        items = len(re.findall(r"<video\b", body))
        res["classes"] = classes
        res["items"] = items
        res["ok"] = classes > 0 or items > 0
        res["detail"] = f"XML 分类{classes}/条目{items}"
        return res
    res["detail"] = f"未知响应: {body[:40]!r}"
    return res


def probe_file(url: str, timeout: float = 10.0) -> dict:
    """探测 .js/.jar/.py 等爬虫文件是否可下载。"""
    r = http_get(url, timeout=timeout, retries=1, headers={"Range": "bytes=0-2047"})
    size = r.headers.get("Content-Length") or r.headers.get("Content-Range") or ""
    res = {"kind": "file", "url": url, "ms": r.ms, "ok": False,
           "classes": 0, "items": 0, "status": r.status,
           "detail": "", "size": str(size)}
    if r.ok and (r.text or r.headers.get("Content-Range")):
        # 常见爬虫文件至少几十 KB；这里只要求能取到内容
        res["ok"] = True
        res["detail"] = f"文件可达 {size or ''}".strip()
    else:
        res["detail"] = r.error or f"HTTP {r.status}"
    return res


# js 站点脚本必须能作为 ES 模块被客户端加载：
# 返回 HTML 错误页会在 QuickJS 编译阶段崩溃，无任何导出的脚本会在取 default 导出时空指针崩溃
JS_MODULE_MARKERS = (
    "export default", "__jsEvalReturn", "__JS_SPIDER__",
)


def probe_js_module(url: str, timeout: float = 10.0) -> dict:
    """探测 js 线路：是否可下载、是否为网页错误页、是否含模块导出。"""
    r = http_get(url, timeout=timeout, retries=1, max_bytes=512 * 1024)
    res = {"kind": "js", "url": url, "ms": r.ms, "ok": False, "status": r.status,
           "html": False, "module": False, "detail": ""}
    if not r.ok or not r.text:
        res["detail"] = r.error or f"HTTP {r.status}"
        return res
    text = r.text.lstrip()
    if text[:1] == "<":
        res["html"] = True
        res["detail"] = "返回网页(HTML)"
        return res
    if text.startswith("//bb") or text.startswith("//DRPY"):
        res["ok"] = True
        res["module"] = True
        res["detail"] = "编译字节码"
        return res
    dead = [m for m in DEAD_CDN_MARKERS if m in text]
    if dead:
        res["detail"] = "脚本依赖失效CDN:" + ",".join(dead)
        return res
    if any(m in text for m in JS_MODULE_MARKERS):
        res["ok"] = True
        res["module"] = True
        res["detail"] = "模块脚本"
    else:
        res["detail"] = "非模块脚本(无导出)"
    return res


# 已失效/大陆不可达的脚本 CDN，站点脚本一旦依赖这些地址，运行时必然加载失败并可能崩客户端
DEAD_CDN_MARKERS = ("pages.dev", "drpy-core-lite", "7moor")


def probe_js_deps(url: str, timeout: float = 10.0) -> dict:
    """检查站点 ext 脚本是否依赖失效 CDN。取不到内容时按可达性未知处理，保留线路。"""
    r = http_get(url, timeout=timeout, retries=1, max_bytes=512 * 1024)
    if not r.ok or not r.text:
        return {"ok": True, "ms": r.ms, "detail": "ext不可达(保留)"}
    dead = [m for m in DEAD_CDN_MARKERS if m in r.text]
    if dead:
        return {"ok": False, "ms": r.ms, "detail": "ext依赖失效CDN:" + ",".join(dead)}
    return {"ok": True, "ms": r.ms, "detail": "ext正常"}
