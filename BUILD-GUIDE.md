# TVBox 自用版：GitHub 云构建 + 自动采集线路 + 每日校验

基于 [takagen99/Box](https://github.com/takagen99/Box) 的二次构建工程。一个仓库，Actions 一次跑完，直接产出**电视版**和**手机版**两个 APK，内置你自己的线路，并且每天自动采集、校验共享线路。

---

## 一、它到底做了什么

| 能力 | 实现方式 | 产物 |
| --- | --- | --- |
| 内置自用线路 | 自用源 JSON → 打包进 APK 资产 `assets/builtin/tvbox.json`，首启离线可用 | 内置配置 |
| 自动采集共享线路 | `collect_sources.py` 抓 `aggregators.txt` + `discovered.txt`（单仓/多仓自动展开），剔除成人/违规关键字 | `dist/collected.json` |
| 每天定时校验 | `validate_sources.py` 逐站点实测，Actions cron 每天 03:00（北京时间）跑 | `dist/tvbox.json`、`dist/report.md` |
| 自动发现新源 | `discover_sources.py` 用 GitHub API 搜索近半年更新的 TVBox 配置仓，抽文件验证后写入清单 | `custom/sources/discovered.txt` |
| 双端 APK | 同一套代码，构建参数切换 TV/手机入口与包名 | `apk-tv` / `apk-phone` |
| 覆盖升级 | 签名密钥放 GitHub Secrets，versionCode 每构建自增 | Release/Artifacts |

### 线路可用性的三级判定（重要）

TVBox 的站点分三类，校验方式不同：

1. **直连采集型（type 0/1，`api.php/provide/vod` 这类）**：真正请求 `?ac=list`，看返回的分类和条目数 —— **实测可用**，最可靠。
2. **爬虫文件型（type 3 且 api 指向 `.js/.jar/.py`）**：探测文件能否下载 —— **资源可达**，能装能跑，内容质量取决于源站。
3. **内置爬虫类（`csp_xxx`）**：站点逻辑在所在配置的 `spider` 包里，脱离原仓无法执行 —— 标为 **未实测**。

所以内置配置只并入 1、2 两类（自包含，换哪个基座都能用）；第 3 类保留在各自的完整配置里，App 里用「完整仓」一键切换。这也是为什么单仓内置配置站点数不多，但每个都是活的。

---

## 二、目录结构

```
（仓库根 = Box 源码）
├── app/                         上游 Box 工程（不改结构，补丁运行时注入）
├── custom/
│   ├── scripts/
│   │   ├── tvbox_lib.py         公共库：请求、容错 JSON、站点分类
│   │   ├── collect_sources.py   采集（单仓/多仓展开、去重、过滤）
│   │   ├── discover_sources.py  自动发现新共享源（需 GitHub Token）
│   │   ├── validate_sources.py  逐站点校验 + 生成内置配置 + 报告
│   │   ├── merge_assets.py      写入 APK 资产、生成预置地址清单
│   │   ├── apply_custom.py      幂等打补丁（内置配置/双端/版本号/签名）
│   │   ├── bump_version.py      本地构建用版本自增
│   │   └── bootstrap_repo.sh    一键把本工程变成可构建的 GitHub 仓库
│   ├── sources/
│   │   ├── aggregators.txt      你认可的共享源清单（可手工维护）
│   │   └── discovered.txt       自动发现结果（机器人维护）
│   ├── config/
│   │   ├── user_sources.example.json  自用源模板
│   │   ├── app_info.json        应用名、包名后缀、预置地址
│   │   └── user_sources.json    你的自用源（.gitignore，只放 Secret 或本地）
│   └── version.json             versionCode 基数
├── dist/                        校验产物（提交进仓库，供 App 当云端仓）
│   ├── tvbox.json               单仓：自用 + 实测通过的线路
│   ├── warehouse.json           多仓清单（FongMi 系基座可用）
│   ├── report.md                人看的校验报告
│   └── history/                 每次校验的历史快照
└── .github/workflows/
    ├── build-apk.yml            构建两个 APK
    └── validate-sources.yml     每日校验
```

---

## 三、三步上手

### 第 1 步：建仓库

本机已装好 `gh` 但未登录。先登录：

```bash
gh auth login          # 选 GitHub.com → HTTPS → 浏览器授权
```

然后一条命令生成仓库并推送：

```bash
cd tvbox-build
bash custom/scripts/bootstrap_repo.sh <你的用户名>/<仓库名> ~/my-tvbox
```

> 没有 gh 也能做：手动 fork `takagen99/Box`，把本工程的 `custom/`、`.github/`、`.gitignore`、`BUILD-GUIDE.md` 拷进去，commit 后 push。

### 第 2 步：配 5 个 Secrets

仓库 → Settings → Secrets and variables → Actions → New repository secret：

| Secret | 内容 | 必需 |
| --- | --- | --- |
| `TVB_KEYSTORE_BASE64` | 签名密钥文件 base64（一行，无换行） | 是 |
| `TVB_KEYSTORE_PASSWORD` | keystore 密码 | 是 |
| `TVB_KEY_ALIAS` | 别名，如 `tvbox` | 是 |
| `TVB_KEY_PASSWORD` | 别名密码（通常同上） | 是 |
| `TVB_USER_CONFIG` | 你的自用源 JSON 全文 | 建议 |

生成密钥（任意装了 JDK 的机器执行一次，之后所有版本都用它）：

```bash
keytool -genkeypair -v -keystore tvbox-release.jks -alias tvbox \
  -keyalg RSA -keysize 2048 -validity 10000 \
  -storepass <密码> -keypass <密码> \
  -dname "CN=TVBox, OU=Personal, O=Home, L=Wuhan, ST=Hubei, C=CN"

# Linux/macOS
base64 -w0 tvbox-release.jks > keystore.b64
# Windows PowerShell
# [Convert]::ToBase64String([IO.File]::ReadAllBytes("tvbox-release.jks")) | Set-Content keystore.b64 -NoNewline
```

> 密钥文件别 commit、别丢。它决定后续版本能不能覆盖安装；丢了就只能卸载重装。

### 第 3 步：跑构建

Actions → **构建 TVBox APK** → Run workflow：

- `device`：`both`（电视 + 手机各一个包）
- `abi`：`arm64`（绝大多数电视盒子/手机）；很老的盒子选 `armeabi`
- `refresh_sources`：勾上（构建前重跑采集+校验，内置的就是最新活线路）

跑完在本次 run 的 **Artifacts** 里下载 `apk-tv` 和 `apk-phone`。打 tag 推送（`git tag v1.0 && git push --tags`）会自动发 Release。

---

## 四、自用源怎么填

`custom/config/user_sources.example.json` 是模板，两种填法任选：

**A. 远程地址（会每天重拉，源站更新自动跟上）**

```json
{
  "config_url": "https://你的域名/tvbox/self.json"
}
```

**B. 内联配置（离线最稳，跟着 APK 走）**

```json
{
  "config": {
    "name": "我的自用线路",
    "spider": "http://xxx/spider.jar;md5;xxxx",
    "sites": [
      { "key": "我的影视", "name": "我的影视", "type": 1, "api": "http://xxx/api.php/provide/vod" },
      { "key": "我的CMS", "name": "我的CMS", "type": 3, "api": "csp_MySpider" }
    ],
    "lives": [
      { "name": "默认直播", "type": 0, "url": "http://xxx/live.m3u", "playerType": 1 }
    ],
    "parses": [
      { "name": "聚合", "type": 1, "url": "https://xxx/parse?url=" }
    ]
  }
}
```

把这段 JSON 整篇贴进 `TVB_USER_CONFIG` 这个 Secret 即可（不要提交文件）。

**合并规则：**

- 你的站点：除“明确探测失败”外全保留，`spider`、`lives`、`parses` 原样带入；
- 采集来的站点：只并入实测通过的直连/文件型，名字前加 `[备] `；
- 相对路径 `./lib/x.js` 自动补成绝对地址，避免合并后失效；
- 同名 key 自动去重。

---

## 五、App 内的配置入口

首次启动默认读**内置配置**（`assets://builtin/tvbox.json`），无网也能出内容。

设置 → 配置地址 → 右侧「历史」按钮，可直接点选预置的几条（`merge_assets.py` 生成）：

| 预置项 | 说明 |
| --- | --- |
| 内置自用仓（离线） | 随 APK 打包，不联网 |
| 完整仓 XXX（内置 N 站） | 上游完整配置连 `spider` 一起塞进 APK，整仓切换，内容最全 |
| 云端每日校验仓 | `dist/tvbox.json` 的 raw 地址，每天自动更新，永远只有活线路 |

> 云端仓走 `raw.githubusercontent.com`。如果你在墙内直连不稳，可把仓库同步到 Gitee 或自建静态托管，改 `app_info.json` 里的地址。

---

## 六、每日校验怎么工作

- 触发：`schedule` 每天 19:00 UTC（03:00 北京时间），也可手动 Run workflow。
- 流程：自动发现新源 → 采集 `aggregators.txt` + `discovered.txt` → 逐站点校验 → 写 `dist/` → 提交回仓库（commit 带 `[skip ci]`，不会触发重复构建）。
- 结果在哪：
  - 本次运行页面底部 **Summary**（直接嵌了 `dist/report.md`）
  - 仓库 `dist/report.md`（历史可 diff）
  - Artifacts `tvbox-dist`
- 报告怎么看：`✅ 可用` = 实测返回分类/条目；`✅ 资源可达` = 爬虫文件能下；`⚠️ 未实测` = `csp_` 类，依赖原仓 spider；`❌ 失效` = 已从内置配置剔除。

**公开仓 / 私有仓选择**

- 私有仓（推荐）：云端仓需要 token，App 直接访问不了；所以云端仓方案更适合公开仓。
- 公开仓：`dist/` 里不含你的自用源（校验工作流默认不注入 `TVB_USER_CONFIG`），只含公开采集结果，安全。
- 你的自用线路只在构建时注入 APK，不进仓库。
- 想让每日校验也带上自用源：手动跑 validate 工作流时勾 `include_user_sources`（仅私有仓用）。

---

## 七、维护线路

- **加源**：`custom/sources/aggregators.txt` 追加一行 `备注 | 地址`（支持多仓，自动展开一层）。
- **减源**：把那行 `#` 掉，或从 `dist/report.md` 找到长期失效的直接删。
- **自动发现太杂**：`custom/sources/discovered.txt` 手工删行即可，脚本只追加不覆盖已有行。
- **发现完全关掉**：validate 工作流里删掉 `discover_sources.py` 那一步。

---

## 八、版本号规则

```
versionCode = 1000 + GITHUB_RUN_NUMBER      # 每次构建必增
versionName = 1.0.<yyyymmdd>.<RUN_NUMBER>
```

本地构建用 `bump_version.py`（写入 `custom/version.json` 并自增）。

---

## 九、本地构建（不想等 Actions 时）

```bash
# Linux / macOS（需要 JDK 17 与 Android SDK 34）
export JAVA_HOME=/path/to/jdk17
export ANDROID_HOME=/path/to/android-sdk
echo "sdk.dir=$ANDROID_HOME" > local.properties

python3 custom/scripts/collect_sources.py
python3 custom/scripts/validate_sources.py
python3 custom/scripts/merge_assets.py --root .
python3 custom/scripts/apply_custom.py --root .

./gradlew :app:assembleArm64GenericNormalRelease \
  -PtvbVersionCode=1001 -PtvbVersionName=1.0.20261123.1 \
  -PtvbAppName="TVBox 电视版" \
  -PtvbLauncherCategory=android.intent.category.LEANBACK_LAUNCHER \
  -PtvbTag=tv-arm64
```

产物：`app/build/outputs/apk/arm64GenericNormal/release/TVBox_release-arm64-generic-java-tv-arm64.apk`

手机版把 `-PtvbLauncherCategory` 换成 `android.intent.category.LAUNCHER`，`-PtvbAppName` 换成手机版名，
并加 `-PtvbAppIdSuffix=.phone`（两者可同时安装）。

---

## 十、常见问题

**1. 构建报 `Could not find method versionCode()`**
上游改了 `defaultConfig` 写法。打开 `custom/scripts/apply_custom.py`，按报错行调整锚点字符串即可（补丁是幂等的，改完重跑）。

**2. 装不上 / 覆盖安装失败**
签名不一致。确认四个签名 Secret 都填了、且用的是第一次构建时的那个 keystore。换过密钥就必须先卸载旧版。

**3. 只有 8 个站点，感觉太少**
正常。Box 不支持多仓（`urls`），`csp_` 站点离不开原仓的 `spider`，所以单仓配置只能是自包含线路。要内容多，用「完整仓」预置项整仓切换，或把上游配置地址直接粘进配置框。

**4. 首启提示配置为空**
说明 `app/src/main/assets/builtin/tvbox.json` 是空 sites。检查 `TVB_USER_CONFIG` 是否填了、`refresh_sources` 是否开启；也可在本地跑 `collect/validate/merge_assets` 看日志。

**5. Actions 免费额度**
公开仓 2000 分钟/月，私有仓 2000 分钟/月（含校验任务，校验每次约 1 分钟，构建约 6~10 分钟）。够用；不必每次构建都勾 `refresh_sources`。

**6. 校验很慢 / 超时**
默认并发 16、单站 8 秒。站点多时把 `--concurrency` 调到 24，或 `--max-auto` 限制并入数量。

**7. 想去掉 Python 源支持**
补丁已自动移除 `pyramid` 模块（上游写死了 Windows Python 路径，CI 上必失败）。因此 `python` 变体不再构建，只用 `normal`（java）变体。
**8. App 里"云端每日校验仓"打不开**
两个原因：仓库默认分支不是 `main`（改 `custom/config/app_info.json` 或 `merge_assets.py` 里的 `main` 为你的分支名）；或仓库是私有的（raw 地址需要 token，App 取不到）。公开仓 + `main` 分支即可正常工作。

**9. 想换应用名/包名**
改 `custom/config/app_info.json` 的 `appNameTv`/`appNamePhone`、`applicationIdSuffixPhone`；包名主体在 `app/build.gradle` 的 `applicationId`（补丁不动它）。

