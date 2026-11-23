#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把“自用化”改动幂等地打进 takagen99/Box 源码。

每处改动带独立标记 [TVB-CUSTOM:<项>]，重复执行不会重复插入；CI 在 assemble 前调用。

改动清单：
1. strings.xml     app_source 默认 = assets://builtin/tvbox.json；交出 app_name 由构建注入
2. ApiConfig.java  支持 assets:// 内置配置（离线首启可用）
3. App.java        预置“配置地址”历史（内置仓 / 云端每日校验仓 / 备用完整仓）
4. Manifest        启动入口占位符，按参数区分 TV(LEANBACK) 与手机(LAUNCHER)
5. build.gradle    versionCode/versionName 参数化；app_name、包名后缀参数化；
                   release 签名从环境变量读取（密钥只在 CI Secret）

用法：
    python3 apply_custom.py --root <Box 仓库根目录> [--check]
"""

from __future__ import annotations

import argparse
import json
import os
import re
from typing import List, Tuple

BN = "[TVB-CUSTOM:%s]"

JAVA_PAN_DIALOG = '''    // [TVB-CUSTOM:PAN-M] 网盘 Cookie 输入（夸克 / UC / 百度），仅存本机
    private void showPanCookieDialog() {
        android.widget.LinearLayout box = new android.widget.LinearLayout(mActivity);
        box.setOrientation(android.widget.LinearLayout.VERTICAL);
        final android.widget.EditText etQuark = new android.widget.EditText(mActivity);
        etQuark.setHint("夸克 Cookie（含 __pus / __puus）");
        etQuark.setText(String.valueOf(Hawk.get(HawkConfig.QUARK_COOKIE, "")));
        final android.widget.EditText etUc = new android.widget.EditText(mActivity);
        etUc.setHint("UC Cookie（含 __puus）");
        etUc.setText(String.valueOf(Hawk.get(HawkConfig.UC_COOKIE, "")));
        final android.widget.EditText etBaidu = new android.widget.EditText(mActivity);
        etBaidu.setHint("百度网盘 Cookie（含 BDUSS / STOKEN）");
        etBaidu.setText(String.valueOf(Hawk.get(HawkConfig.BAIDU_COOKIE, "")));
        android.widget.Button btnQr = new android.widget.Button(mActivity);
        btnQr.setText("手机扫码录入（推荐，免遥控器打字）");
        btnQr.setOnClickListener(new android.view.View.OnClickListener() {
            @Override
            public void onClick(android.view.View v) {
                showPanCookieQr();
            }
        });
        box.addView(btnQr);
        box.addView(etQuark);
        box.addView(etUc);
        box.addView(etBaidu);
        box.setPadding(48, 24, 48, 0);
        new android.app.AlertDialog.Builder(mActivity)
                .setTitle("网盘 Cookie（只存本机，不会上传）")
                .setView(box)
                .setPositiveButton("保存", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface d, int w) {
                        Hawk.put(HawkConfig.QUARK_COOKIE, etQuark.getText().toString().trim());
                        Hawk.put(HawkConfig.UC_COOKIE, etUc.getText().toString().trim());
                        Hawk.put(HawkConfig.BAIDU_COOKIE, etBaidu.getText().toString().trim());
                        android.widget.Toast.makeText(mActivity, "已保存，重进该线路生效",
                                android.widget.Toast.LENGTH_SHORT).show();
                    }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    // [TVB-CUSTOM:PAN-QR] 手机扫码录入：电视端起局域网服务，手机扫码在网页里粘贴 Cookie 回传
    private void showPanCookieQr() {
        final com.github.tvbox.osc.util.PanCookieSyncServer srv = new com.github.tvbox.osc.util.PanCookieSyncServer(
                String.valueOf(Hawk.get(HawkConfig.QUARK_COOKIE, "")),
                String.valueOf(Hawk.get(HawkConfig.UC_COOKIE, "")),
                String.valueOf(Hawk.get(HawkConfig.BAIDU_COOKIE, "")),
                new com.github.tvbox.osc.util.PanCookieSyncServer.Callback() {
                    @Override
                    public void onSave(final String q, final String u, final String b) {
                        mActivity.runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                Hawk.put(HawkConfig.QUARK_COOKIE, q);
                                Hawk.put(HawkConfig.UC_COOKIE, u);
                                Hawk.put(HawkConfig.BAIDU_COOKIE, b);
                                android.widget.Toast.makeText(mActivity, "已从手机接收网盘 Cookie，重进该线路生效",
                                        android.widget.Toast.LENGTH_LONG).show();
                            }
                        });
                    }
                });
        final String url = srv.start();
        if (url == null) {
            android.widget.Toast.makeText(mActivity, "局域网服务没起来，请检查电视是否连着 WiFi 后重试",
                    android.widget.Toast.LENGTH_LONG).show();
            return;
        }
        android.widget.LinearLayout lay = new android.widget.LinearLayout(mActivity);
        lay.setOrientation(android.widget.LinearLayout.VERTICAL);
        lay.setPadding(40, 20, 40, 10);
        android.widget.ImageView iv = new android.widget.ImageView(mActivity);
        iv.setImageBitmap(com.github.tvbox.osc.ui.tv.QRCodeGen.generateBitmap(url, 440, 440, 1));
        android.widget.LinearLayout.LayoutParams lp = new android.widget.LinearLayout.LayoutParams(
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.gravity = android.view.Gravity.CENTER_HORIZONTAL;
        lay.addView(iv, lp);
        android.widget.TextView tv1 = new android.widget.TextView(mActivity);
        tv1.setText("手机扫码后粘贴 Cookie，点保存自动传回电视");
        tv1.setTextSize(15);
        tv1.setGravity(android.view.Gravity.CENTER_HORIZONTAL);
        lay.addView(tv1);
        android.widget.TextView tv2 = new android.widget.TextView(mActivity);
        tv2.setText("要求手机和电视连同一个 WiFi。扫码打不开时，在手机浏览器手动输入：" + url);
        tv2.setTextSize(12);
        tv2.setTextColor(0xFF888888);
        lay.addView(tv2);
        new android.app.AlertDialog.Builder(mActivity)
                .setTitle("手机扫码录入网盘 Cookie")
                .setView(lay)
                .setNegativeButton("关闭", new android.content.DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(android.content.DialogInterface d, int w) {
                        srv.stop();
                    }
                })
                .setOnCancelListener(new android.content.DialogInterface.OnCancelListener() {
                    @Override
                    public void onCancel(android.content.DialogInterface d) {
                        srv.stop();
                    }
                })
                .show();
    }

'''

JAVA_PAN_INJ = '''    // [TVB-CUSTOM:PAN-INJ] 把本机网盘 Cookie 并入命中站点的 ext
    private void applyPanCookie(com.github.tvbox.osc.bean.SourceBean sb) {
        try {
            String tag = ((sb.getName() == null ? "" : sb.getName()) + " "
                    + (sb.getKey() == null ? "" : sb.getKey())).toLowerCase();
            String cookie = null;
            if (tag.contains("quark") || tag.contains("夸克")) {
                cookie = String.valueOf(Hawk.get(HawkConfig.QUARK_COOKIE, ""));
            } else if (tag.contains("uc网盘") || tag.contains("uc盘")) {
                cookie = String.valueOf(Hawk.get(HawkConfig.UC_COOKIE, ""));
            } else if (tag.contains("baidu") || tag.contains("百度网盘")) {
                cookie = String.valueOf(Hawk.get(HawkConfig.BAIDU_COOKIE, ""));
            }
            if (cookie == null || cookie.isEmpty() || "null".equals(cookie)) return;
            com.google.gson.JsonObject ext;
            String old = sb.getExt() == null ? "" : sb.getExt().trim();
            if (old.startsWith("{")) {
                ext = com.google.gson.JsonParser.parseString(old).getAsJsonObject();
            } else {
                ext = new com.google.gson.JsonObject();
            }
            ext.addProperty("cookie", cookie);
            sb.setExt(ext.toString());
        } catch (Throwable th) {
            th.printStackTrace();
        }
    }

'''


JAVA_RETRY = """    // [TVB-CUSTOM:RETRY-M] 4xx/5xx 时自动换 UA / 换加速前缀重试，避免只报网络错误
    private void retryLoadConfig(final String apiUrl, final String configUrl, final String configKey,
                                 final File cache, final int attempt, final LoadConfigCallback callback) {
        final String ua = (attempt == 2) ? "okhttp/3.15" : userAgent;
        String target = configUrl;
        if (attempt >= 3) {
            String alt = alternateUrl(configUrl);
            if (alt == null || alt.equals(configUrl)) {
                callback.error("拉取配置失败：原始地址与加速地址都打不开（4xx/5xx）");
                return;
            }
            target = alt;
        }
        final String finalTarget = target;
        OkGo.<String>get(finalTarget)
                .headers("User-Agent", ua)
                .headers("Accept", requestAccept)
                .execute(new AbsCallback<String>() {
                    @Override
                    public String convertResponse(okhttp3.Response response) throws Throwable {
                        String result = response.body() == null ? "" : FindResult(response.body().string(), configKey);
                        return fixContentPath(apiUrl, result);
                    }

                    @Override
                    public void onSuccess(Response<String> response) {
                        try {
                            String json = response.body();
                            if (loadMultiRepo(apiUrl, json, callback)) return;
                            parseJson(apiUrl, json);
                            try {
                                File cacheDir = cache.getParentFile();
                                if (cacheDir != null && !cacheDir.exists()) cacheDir.mkdirs();
                                if (cache.exists()) cache.delete();
                                FileOutputStream fos = new FileOutputStream(cache);
                                fos.write(json.getBytes("UTF-8"));
                                fos.flush();
                                fos.close();
                            } catch (Throwable th) {
                                th.printStackTrace();
                            }
                            callback.success();
                        } catch (Throwable th) {
                            th.printStackTrace();
                            callback.error("解析配置失败");
                        }
                    }

                    @Override
                    public void onError(Response<String> response) {
                        super.onError(response);
                        if (attempt >= 3) {
                            loadBuiltinFallback(callback);
                        } else {
                            retryLoadConfig(apiUrl, configUrl, configKey, cache, attempt + 1, callback);
                        }
                    }
                });
    }

    // [TVB-CUSTOM:LOCK-FB] 云端全挂时回退到随 APK 打包的内置配置
    private void loadBuiltinFallback(final LoadConfigCallback callback) {
        try {
            java.io.InputStream in = App.getInstance().getAssets().open("builtin/tvbox.json");
            java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
            in.close();
            parseJson("assets://builtin/tvbox.json", new String(bos.toByteArray(), "UTF-8"));
            callback.success();
        } catch (Throwable th) {
            th.printStackTrace();
            callback.error("拉取配置失败：云端地址与内置配置都不可用");
        }
    }

    // 原始地址 <-> ghfast.top 加速地址互换 加速地址互换；非 GitHub 地址返回 null
    private String alternateUrl(String url) {
        final String accel = "https://ghfast.top/";
        if (url.startsWith(accel)) {
            return url.substring(accel.length());
        }
        if (url.startsWith("https://raw.githubusercontent.com/")
                || url.startsWith("https://github.com/")
                || url.startsWith("https://gist.githubusercontent.com/")) {
            return accel + url;
        }
        return null;
    }

"""


JAVA_MULTIREPO = """    // [TVB-CUSTOM:MULTIREPO-M] 多仓(urls)支持：依次尝试各子仓，首个可用即加载；子仓地址写入配置历史
    private boolean loadMultiRepo(final String apiUrl, final String json, final LoadConfigCallback callback) {
        com.google.gson.JsonObject root;
        try {
            root = com.google.gson.JsonParser.parseString(json).getAsJsonObject();
        } catch (Throwable th) {
            return false;
        }
        if (root == null || root.has("sites")) return false;
        com.google.gson.JsonArray urls = null;
        if (root.has("urls")) {
            urls = root.getAsJsonArray("urls");
        } else if (root.has("video") && root.getAsJsonObject("video").has("urls")) {
            urls = root.getAsJsonObject("video").getAsJsonArray("urls");
        }
        if (urls == null || urls.size() == 0) return false;
        final java.util.List<String> list = new java.util.ArrayList<String>();
        for (int i = 0; i < urls.size(); i++) {
            com.google.gson.JsonElement el = urls.get(i);
            if (el == null) continue;
            if (el.isJsonPrimitive()) {
                String u = el.getAsString().trim();
                if (!u.isEmpty()) list.add(u);
            } else if (el.isJsonObject()) {
                String u = DefaultConfig.safeJsonString(el.getAsJsonObject(), "url", "").trim();
                if (!u.isEmpty()) list.add(u);
            }
        }
        if (list.isEmpty()) return false;
        try {
            java.util.ArrayList<String> his = Hawk.get(HawkConfig.API_HISTORY, new java.util.ArrayList<String>());
            for (int i = 0; i < list.size(); i++) {
                if (!his.contains(list.get(i))) his.add(list.get(i));
            }
            while (his.size() > 30) his.remove(0);
            Hawk.put(HawkConfig.API_HISTORY, his);
        } catch (Throwable ignore) {
        }
        tryLoadMultiChild(list, 0, callback);
        return true;
    }

    private void tryLoadMultiChild(final java.util.List<String> list, final int idx, final LoadConfigCallback callback) {
        if (idx >= list.size()) {
            callback.error("多仓里的仓库都无法打开");
            return;
        }
        final String childUrl = list.get(idx);
        OkGo.<String>get(childUrl)
                .headers("User-Agent", userAgent)
                .headers("Accept", requestAccept)
                .execute(new AbsCallback<String>() {
                    @Override
                    public String convertResponse(okhttp3.Response response) throws Throwable {
                        return response.body() == null ? "" : response.body().string();
                    }

                    @Override
                    public void onSuccess(Response<String> response) {
                        try {
                            parseJson(childUrl, response.body());
                            callback.success();
                        } catch (Throwable th) {
                            th.printStackTrace();
                            tryLoadMultiChild(list, idx + 1, callback);
                        }
                    }

                    @Override
                    public void onError(Response<String> response) {
                        super.onError(response);
                        tryLoadMultiChild(list, idx + 1, callback);
                    }
                });
    }

"""



def read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def apply(path: str, old: str, new: str, desc: str, token: str, report: List[str]) -> bool:
    if not os.path.isfile(path):
        report.append(f"  ✗ 文件缺失：{path}")
        return False
    text = read(path)
    if token in text:
        report.append(f"  = 已应用：{desc}")
        return False
    if old not in text:
        report.append(f"  ✗ 锚点缺失（上游代码可能变了）：{desc}")
        return False
    write(path, text.replace(old, new, 1))
    report.append(f"  ✓ {desc}")
    return True


def jstr(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--app-info", default="custom/config/app_info.json")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    app = os.path.join(root, "app")
    report: List[str] = []

    info_path = args.app_info if os.path.isabs(args.app_info) else os.path.join(root, args.app_info)
    app_info = json.loads(read(info_path)) if os.path.isfile(info_path) else {}

    repo = os.environ.get("GITHUB_REPOSITORY", "OWNER/REPO")
    presets = [str(i.get("url", "")).replace("{REPO}", repo)
               for i in (app_info.get("presetConfigUrls") or []) if i.get("url")]
    # merge_assets.py 生成的预置清单优先（名字|地址）
    presets_file = os.path.join(root, "dist/presets.txt")
    if os.path.isfile(presets_file):
        from_file = []
        for line in open(presets_file, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            url = line.split("|", 1)[-1].strip()
            if url and url not in from_file:
                from_file.append(url)
        if from_file:
            presets = from_file
    if not presets:
        presets = ["assets://builtin/tvbox.json"]

    # 1) strings.xml
    for rel in ("app/src/main/res/values/strings.xml",
                "app/src/main/res/values-zh/strings.xml"):
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            continue
        text = read(p)
        new = re.sub(r'<string name="app_source">.*?</string>',
                     '<string name="app_source">assets://builtin/tvbox.json</string>', text)
        new = re.sub(r'\s*<string name="app_name">.*?</string>', "", new)
        if new != text:
            write(p, new)
            report.append(f"  ✓ {rel}：app_source→内置仓，app_name 交给构建")
        else:
            report.append(f"  = {rel}：已处理")

    # 2) ApiConfig：assets://
    tok = BN % "ASSET"
    block = f"""        // {tok} 支持 assets:// 内置配置（无需网络也能出内容）
        if (apiUrl.startsWith("assets://")) {{
            try {{
                java.io.InputStream in = App.getInstance().getAssets().open(apiUrl.substring(9));
                java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
                in.close();
                parseJson(apiUrl, new String(bos.toByteArray(), "UTF-8"));
                callback.success();
                return;
            }} catch (Throwable th) {{
                th.printStackTrace();
                callback.error("内置配置读取失败: " + th.getMessage());
                return;
            }}
        }}
"""
    anchor = ("        String apiUrl = Hawk.get(HawkConfig.API_URL, "
              "HomeActivity.getRes().getString(R.string.app_source));\n")
    apply(os.path.join(app, "src/main/java/com/github/tvbox/osc/api/ApiConfig.java"),
          anchor, anchor + block, "ApiConfig：assets:// 内置配置", tok, report)

    # 3) App：预置配置地址
    tok = BN % "PRESET"
    quoted = ",\n                ".join(f'"{jstr(u)}"' for u in presets)
    block = f"""        // {tok} 预置配置地址：App 内“配置地址→历史”可直接点选
        putDefault(HawkConfig.API_HISTORY, new java.util.ArrayList<String>(java.util.Arrays.asList(
                {quoted}
        )));
"""
    p = os.path.join(app, "src/main/java/com/github/tvbox/osc/base/App.java")
    if os.path.isfile(p):
        text = read(p)
        if tok in text:
            report.append("  = 已应用：App 预置配置地址")
        else:
            m = re.search(r"(private void initParams\(\)\s*\{\n)", text)
            line = re.search(r"(?m)^(\s*putDefault\(HawkConfig\.DOH_URL, 0\);.*\n)", text)
            if line:
                write(p, text[: line.end()] + block + text[line.end():])
                report.append("  ✓ App：预置配置地址")
            elif m:
                write(p, text[: m.end()] + block + text[m.end():])
                report.append("  ✓ App：预置配置地址（备用锚点）")
            else:
                report.append("  ✗ App：initParams 锚点缺失")
    else:
        report.append(f"  ✗ 文件缺失：{p}")

    # 4) Manifest：启动分类占位符
    tok = BN % "LAUNCHER"
    apply(os.path.join(app, "src/main/AndroidManifest.xml"),
          '<category android:name="android.intent.category.LAUNCHER" />\n'
          '                <category android:name="android.intent.category.LEANBACK_LAUNCHER" />',
          f'<category android:name="${{tvbLauncherCategory}}" /> <!-- {tok} -->',
          "Manifest：TV/手机启动分类切换", tok, report)

    # 5) build.gradle：版本/应用名/包名后缀/启动分类
    tok = BN % "VER"
    apply(os.path.join(app, "build.gradle"),
          '        versionCode 1\n        versionName "1.0.".concat(buildTime())',
          '        versionCode = (project.findProperty(\'tvbVersionCode\') ?: 1).toInteger()\n'
          '        versionName = (project.findProperty(\'tvbVersionName\') ?: ("1.0." + buildTime()))\n'
          f'        // {tok} 构建参数注入：应用名 / 包名后缀 / 启动分类\n'
          '        resValue "string", "app_name", (project.findProperty(\'tvbAppName\') ?: "TVBox")\n'
          '        manifestPlaceholders = [tvbLauncherCategory: (project.findProperty(\'tvbLauncherCategory\') ?: "android.intent.category.LAUNCHER")]\n'
          '        if (project.hasProperty(\'tvbAppIdSuffix\') && project.property(\'tvbAppIdSuffix\')) {\n'
          '            applicationIdSuffix project.property(\'tvbAppIdSuffix\')\n'
          '        }',
          "build.gradle：版本号/应用名/包名后缀参数化", tok, report)

    # 6) build.gradle：签名配置
    tok = BN % "SIGN"
    apply(os.path.join(app, "build.gradle"),
          '    buildTypes {\n        release {',
          '    signingConfigs {\n'
          f'        // {tok} 密钥只在 CI Secret 中，仓库里没有\n'
          '        create("tvbRelease") {\n'
          '            def ks = System.getenv("TVB_KEYSTORE_FILE")\n'
          '            if (ks != null && new File(ks).exists()) {\n'
          '                storeFile file(ks)\n'
          '                storePassword System.getenv("TVB_KEYSTORE_PASSWORD")\n'
          '                keyAlias System.getenv("TVB_KEY_ALIAS")\n'
          '                keyPassword System.getenv("TVB_KEY_PASSWORD")\n'
          '            }\n'
          '        }\n'
          '    }\n\n'
          '    buildTypes {\n        release {',
          "build.gradle：签名配置读环境变量", tok, report)

    tok = BN % "SIGNUSE"
    apply(os.path.join(app, "build.gradle"),
          '        release {\n            minifyEnabled true\n\n        }',
          '        release {\n            minifyEnabled true\n'
          f'            // {tok}\n'
          '            def ks = System.getenv("TVB_KEYSTORE_FILE")\n'
          '            if (ks != null && new File(ks).exists()) signingConfig signingConfigs.tvbRelease\n'
          '        }',
          "build.gradle：release 启用签名", tok, report)

    # 7) 裁掉 Python 源模块（上游 pyramid 模块写死了 Windows Python 路径且要联网装 pip 包，
    #    我们只构建 Java 播放内核，不需要它；避免 CI 因下载 Python 失败）
    tok = BN % "PYRAMID"
    apply(os.path.join(root, "settings.gradle"),
          "include ':pyramid'",
          f"// include ':pyramid'  // {tok} 不使用 Python 源",
          "settings.gradle：移除 pyramid（Python 源）模块", tok, report)
    apply(os.path.join(app, "build.gradle"),
          '    pythonImplementation project(":pyramid")',
          f'    // {tok} 不使用 Python 源',
          "build.gradle：移除 pyramid 依赖", tok, report)
    apply(os.path.join(root, "build.gradle"),
          '        classpath "com.chaquo.python:gradle:12.0.1"',
          f'        // {tok}\n'
          '        // classpath "com.chaquo.python:gradle:12.0.1"',
          "根 build.gradle：移除 chaquo python 插件", tok, report)

    # 7) 输出文件名带设备标识
    tok = BN % "NAME"
    apply(os.path.join(app, "build.gradle"),
          'def fileName = "TVBox_${variant.buildType.name}-${flavorNames}.apk"',
          'def fileName = "TVBox_${variant.buildType.name}-${flavorNames}-'
          '${project.findProperty(\'tvbTag\') ?: \'generic\'}.apk"  // ' + tok,
          "build.gradle：APK 文件名带设备标识", tok, report)

    # 8) Maven 仓库前置：官方仓库优先，阿里云镜像仅作后备
    #    阿里云 repository/central 对部分 androidx 构件返回 502，Gradle 遇 5xx 不回退，
    #    直接构建失败；把 google()/mavenCentral() 放到最前面即可规避。
    tok = BN % "REPO"
    root_gradle = os.path.join(root, "build.gradle")
    if not os.path.isfile(root_gradle):
        report.append(f"  ✗ 文件缺失：{root_gradle}")
    else:
        text = read(root_gradle)
        if tok in text:
            report.append("  = 已应用：根 build.gradle：官方仓库前置")
        else:
            anchor = '        maven { url "https://maven.aliyun.com/repository/public" }'
            count = text.count(anchor)
            if count == 0:
                report.append("  ✗ 锚点缺失（上游代码可能变了）：根 build.gradle：官方仓库前置")
            else:
                insert = ('        // ' + tok + ' 官方仓库前置，阿里云镜像仅作后备\n'
                          '        google()\n'
                          '        mavenCentral()\n')
                write(root_gradle, text.replace(anchor, insert + anchor))
                report.append(f"  ✓ 根 build.gradle：google/mavenCentral 前置仓库（{count} 处）")

    # 9) 原生多仓(urls)支持：ApiConfig 识别 urls 并异步挑可用子仓加载
    tok = BN % "MULTIREPO"
    api_java = os.path.join(app, "src/main/java/com/github/tvbox/osc/api/ApiConfig.java")
    apply(api_java,
          '                            String json = response.body();\n'
          '                            parseJson(apiUrl, json);',
          '                            String json = response.body();\n'
          '                            // ' + tok + ' 多仓(urls)：先识别并异步加载可用子仓\n'
          '                            if (loadMultiRepo(apiUrl, json, callback)) return;\n'
          '                            parseJson(apiUrl, json);',
          "ApiConfig：加载时识别多仓(urls)", tok, report)

    tok2 = BN % "MULTIREPO-M"
    apply(api_java,
          '    private void parseJson(String apiUrl, String jsonStr) {',
          JAVA_MULTIREPO + '    private void parseJson(String apiUrl, String jsonStr) {',
          "ApiConfig：新增多仓子仓加载方法", tok2, report)

    # 10) 默认 UA 换成浏览器 UA：okhttp/3.15 会被大量站点直接 503
    tok = BN % "UA"
    apply(api_java,
          '    private final String userAgent = "okhttp/3.15";',
          '    // ' + tok + ' 用浏览器 UA，避免被 CDN 以 503 拦截\n'
          '    private final String userAgent = "Mozilla/5.0 (Linux; Android 13; SmartTV) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36";',
          "ApiConfig：默认请求 UA 改为浏览器 UA", tok, report)

    # 11) 拉取失败时换 UA / 换加速前缀重试
    tok = BN % "RETRY"
    apply(api_java,
          '        System.out.println("API URL :" + configUrl);',
          '        System.out.println("API URL :" + configUrl);\n'
          '        final String finalConfigUrl = configUrl;  // ' + tok,
          "ApiConfig：固化 configUrl 供重试使用", tok, report)

    tok2 = BN % "RETRY-E"
    apply(api_java,
          '                        callback.error("拉取配置失败\\n" + (response.getException() != null ? response.getException().getMessage() : ""));',
          '                        retryLoadConfig(apiUrl, finalConfigUrl, configKey, cache, 2, callback);  // ' + tok2,
          "ApiConfig：4xx/5xx 自动重试", tok2, report)

    tok3 = BN % "RETRY-M"
    apply(api_java,
          '    public void loadJar(boolean useCache, String spider, LoadConfigCallback callback) {',
          JAVA_RETRY + '    public void loadJar(boolean useCache, String spider, LoadConfigCallback callback) {',
          "ApiConfig：新增重试与地址互换方法", tok3, report)

    # 12) 锁定配置地址：固定用云端校验仓，禁止用户修改
    lock_on = bool(app_info.get("lockConfig"))
    lock_url = str(app_info.get("lockedConfigUrl") or "").replace("{REPO}", repo)
    tok = BN % "LOCK"
    if lock_on and lock_url:
        for rel in ("app/src/main/res/values/strings.xml",
                    "app/src/main/res/values-zh/strings.xml"):
            lp = os.path.join(root, rel)
            if not os.path.isfile(lp):
                continue
            text = read(lp)
            new = re.sub(r'<string name="app_source">.*?</string>',
                         '<string name="app_source">' + lock_url + '</string>', text)
            if new != text:
                write(lp, new)
                report.append(f"  ✓ {rel}：app_source→锁定地址")
            else:
                report.append(f"  = {rel}：锁定地址已在位")

        # 忽略用户保存的 API_URL，只用 app_source
        tok_a = BN % "LOCK-A"
        apply(api_java,
              '        String apiUrl = Hawk.get(HawkConfig.API_URL, HomeActivity.getRes().getString(R.string.app_source));',
              '        // ' + tok_a + ' 配置地址已锁定：忽略用户保存值，只用 app_source\n'
              '        String apiUrl = HomeActivity.getRes().getString(R.string.app_source);',
              "ApiConfig：忽略用户保存的配置地址", tok_a, report)

        # 设置页隐藏“配置地址”入口
        tok_u = BN % "LOCK-UI"
        apply(os.path.join(app, "src/main/java/com/github/tvbox/osc/ui/fragment/ModelSettingFragment.java"),
              '        tvApi.setText(Hawk.get(HawkConfig.API_URL, ""));',
              '        tvApi.setText("已锁定");\n'
              '        findViewById(R.id.llApi).setVisibility(View.GONE);  // ' + tok_u,
              "设置页：隐藏配置地址入口", tok_u, report)

    # 13) 搜索防闪退：配置里已没有该源时不要空指针
    tok = BN % "SEARCH-GUARD"
    vm_java = os.path.join(app, "src/main/java/com/github/tvbox/osc/viewmodel/SourceViewModel.java")
    apply(vm_java,
          '        SourceBean sourceBean = ApiConfig.get().getSource(sourceKey);\n'
          '        int type = sourceBean.getType();',
          '        SourceBean sourceBean = ApiConfig.get().getSource(sourceKey);\n'
          '        if (sourceBean == null) {  // ' + tok + ' 源已不在当前配置中，避免 null.getType() 闪退\n'
          '            quickSearchResult.postValue(null);\n'
          '            return;\n'
          '        }\n'
          '        int type = sourceBean.getType();',
          "SourceViewModel：快捷搜索空源保护", tok, report)

    tok2 = BN % "SEARCH-GUARD2"
    apply(vm_java,
          '        SourceBean sourceBean = ApiConfig.get().getSource(sourceKey);\n'
          '        final int type = sourceBean.getType();',
          '        SourceBean sourceBean = ApiConfig.get().getSource(sourceKey);\n'
          '        if (sourceBean == null) {  // ' + tok2 + ' 首页分类/详情入口同一保护\n'
          '            sortResult.postValue(null);\n'
          '            return;\n'
          '        }\n'
          '        final int type = sourceBean.getType();',
          "SourceViewModel：首页分类空源保护", tok2, report)

    # 14) 网盘 Cookie：设置入口 + 站点 ext 注入
    tok = BN % "PAN"
    frag = os.path.join(app, "src/main/java/com/github/tvbox/osc/ui/fragment/ModelSettingFragment.java")
    apply(frag,
          '        findViewById(R.id.llApi).setVisibility(View.GONE);  // [TVB-CUSTOM:LOCK-UI]',
          '        findViewById(R.id.llApi).setVisibility(View.GONE);  // [TVB-CUSTOM:LOCK-UI]\n'
          '        // ' + tok + ' 该行改为网盘 Cookie 入口，配置地址仍锁定\n'
          '        tvApi.postDelayed(new Runnable() {\n'
          '            @Override\n'
          '            public void run() {\n'
          '                findViewById(R.id.llApi).setVisibility(View.VISIBLE);\n'
          '                tvApi.setText("网盘 Cookie");\n'
          '                findViewById(R.id.llApi).setOnClickListener(new View.OnClickListener() {\n'
          '                    @Override\n'
          '                    public void onClick(View v) {\n'
          '                        showPanCookieDialog();\n'
          '                    }\n'
          '                });\n'
          '            }\n'
          '        }, 300);',
          "设置页：配置行改为网盘 Cookie 入口", tok, report)

    tok2 = BN % "PAN-M"
    apply(frag,
          '    @Override\n    protected void init() {',
          JAVA_PAN_DIALOG + '    @Override\n    protected void init() {',
          "设置页：新增网盘 Cookie 对话框", tok2, report)

    tok3 = BN % "PAN-K"
    apply(os.path.join(app, "src/main/java/com/github/tvbox/osc/util/HawkConfig.java"),
          '    public static final String API_HISTORY = "api_history";',
          '    public static final String API_HISTORY = "api_history";\n'
          '    // ' + tok3 + ' 网盘 Cookie（仅本机）\n'
          '    public static final String QUARK_COOKIE = "quark_cookie";\n'
          '    public static final String UC_COOKIE = "uc_cookie";\n'
          '    public static final String BAIDU_COOKIE = "baidu_cookie";',
          "HawkConfig：新增三个网盘 Cookie 键", tok3, report)

    tok4 = BN % "PAN-INJ"
    apply(api_java,
          '    private void applyPanCookie0000',
          '    private void applyPanCookie0000',
          "占位", tok4, report) if False else None
    apply(api_java,
          '            sb.setExt(DefaultConfig.safeJsonString(obj, "ext", ""));',
          '            sb.setExt(DefaultConfig.safeJsonString(obj, "ext", ""));\n'
          '            applyPanCookie(sb);  // ' + tok4,
          "ApiConfig：站点读取时注入网盘 Cookie", tok4, report)

    tok5 = BN % "PAN-INJ-M"
    apply(api_java,
          '    private void parseJson(String apiUrl, String jsonStr) {',
          JAVA_PAN_INJ + '    private void parseJson(String apiUrl, String jsonStr) {',
          "ApiConfig：网盘 Cookie 注入方法", tok5, report)

    tok6 = BN % "PAN-SYNC"
    sync_dst = os.path.join(app, "src/main/java/com/github/tvbox/osc/util/PanCookieSyncServer.java")
    sync_src = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "patches", "PanCookieSyncServer.java"))
    if os.path.isfile(sync_dst) and tok6 in read(sync_dst):
        report.append("  = 已应用：局域网扫码录入服务类")
    elif not os.path.isfile(sync_src):
        report.append(f"  ✗ 补丁模板缺失：{sync_src}")
    else:
        write(sync_dst, read(sync_src))
        report.append("  ✓ 局域网扫码录入服务类（PanCookieSyncServer.java）")

    print("== 自用化补丁 ==")
    for line in report:
        print(line)
    if args.check:
        return 1 if any(l.strip().startswith("✗") for l in report) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
