# custom/ —— 自用化工具层

这里所有脚本都可以独立运行，只依赖 Python 3.8+ 标准库（不需要 pip 装任何东西）。

| 文件 | 作用 |
| --- | --- |
| `scripts/collect_sources.py` | 采集 `sources/*.txt` 里的配置（单仓直读、多仓展开、去重、过滤成人内容） |
| `scripts/validate_sources.py` | 逐站点校验并合并出 `dist/tvbox.json`，同时写报告与历史快照 |
| `scripts/discover_sources.py` | 用 GitHub API 自动发现新的共享配置仓（需 `GITHUB_TOKEN`） |
| `scripts/merge_assets.py` | 把校验结果写入 `app/src/main/assets/builtin/`，并生成预置地址 |
| `scripts/apply_custom.py` | 幂等打补丁：内置配置读取、TV/手机入口、版本号、签名、裁掉 Python 模块 |
| `scripts/bump_version.py` | 本地构建时自增 versionCode/versionName |
| `scripts/gen_keystore.sh` | 生成签名密钥 + base64（供 GitHub Secrets） |
| `scripts/bootstrap_repo.sh` | 一键把本工程变成可构建的 GitHub 仓库 |
| `sources/aggregators.txt` | 你认可的共享源清单，手工维护 |
| `sources/discovered.txt` | 自动发现结果，机器人维护，手工删行即可排除 |
| `config/user_sources.example.json` | 自用源模板 |
| `config/user_sources.json` | 真正的自用源（已 gitignore，建议放 Secret） |
| `config/app_info.json` | 应用名、包名后缀、预置地址 |
| `version.json` | versionCode 基数 |

完整操作手册见仓库根目录 `BUILD-GUIDE.md`。

常用命令：

```bash
python3 custom/scripts/collect_sources.py
python3 custom/scripts/validate_sources.py --timeout 8 --concurrency 16
python3 custom/scripts/merge_assets.py --root .
python3 custom/scripts/apply_custom.py --root . --check   # 只检查补丁是否在位
```
