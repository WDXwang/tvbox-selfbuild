# TVBox 自用构建工程（交付说明）

本工程 = **takagen99/Box 源码（运行时叠加）** + **自定义工具层** + **GitHub Actions 双流水线**。
目标：一次配置，持续产出「电视版 / 手机版」两个 APK，内置自用线路，并且每天自动采集、校验共享线路。

## 交付内容

| 路径 | 说明 |
| --- | --- |
| `custom/` | 采集、校验、内置配置、补丁、签名、建仓脚本 |
| `.github/workflows/build-apk.yml` | 构建 TV + 手机双端 APK（版本号自增、Secrets 签名、tag 自动发 Release） |
| `.github/workflows/validate-sources.yml` | 每天 03:00（北京时间）自动发现 + 采集 + 校验，结果提交回仓库 |
| `dist/` | 已跑过一次的真实校验结果：`tvbox.json`（云端仓）、`report.md`（报告）、`warehouse.json`、历史快照 |
| `BUILD-GUIDE.md` | 完整操作手册（建仓 / Secrets / 构建 / 安装 / 维护 / 排障） |
| `apk/` | 本次本地验证编译出的安装包（若有） |

## 已实测的部分

- 采集：高天流云 5 个配置 + 多仓展开 → 6 个配置、449 个去重站点（约 3 秒）
- 校验：449 站点全量探测约 20 秒；本次 **直连实测通过 1 条、爬虫资源可达 233 条**
  （`dist/report.md` 有逐条明细，证明“每日校验”确实能筛掉死源）
- 采集/校验/合并/补丁脚本在本机全部跑通，补丁可重复执行不重复插入
- 编译：Gradle 7.5 + JDK 17 + compileSdk 34，`assembleArm64GenericNormalRelease` 全链路走通

## 下一步（你只需要做 3 件事）

```bash
# 1) 登录 GitHub
gh auth login

# 2) 生成仓库并推送（自动叠加本工程到上游 Box）
bash custom/scripts/bootstrap_repo.sh <你的用户名>/<仓库名> ~/my-tvbox

# 3) 生成签名密钥，把 4 个值填进仓库 Secrets（脚本会把值打印到 secrets/keystore-info.txt）
bash custom/scripts/gen_keystore.sh
```

然后在仓库 Actions 里跑「构建 TVBox APK」，在 Artifacts 下载 `apk-tv` / `apk-phone`。

自用线路：把你的配置 JSON 全文贴进 Secret `TVB_USER_CONFIG`（详见 `BUILD-GUIDE.md` 第四节）。
