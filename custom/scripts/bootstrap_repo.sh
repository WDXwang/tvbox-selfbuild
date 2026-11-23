#!/usr/bin/env bash
# 一键把本工程变成可构建的 GitHub 仓库：
#   上游 takagen99/Box + 我们的自定义目录(custom/.github/文档) → git init → push
#
# 用法：
#   gh auth login            # 只需一次
#   bash custom/scripts/bootstrap_repo.sh <你的GitHub用户名>/<仓库名> [工作目录] [--public]
#
# 示例：
#   bash custom/scripts/bootstrap_repo.sh myname/my-tvbox ~/my-tvbox
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "用法: bootstrap_repo.sh <owner/repo> [工作目录] [--public]" >&2
  exit 1
fi

REPO="$1"
WORK="${2:-tvbox-repo}"
VISIBILITY="--private"
[ "${3:-}" = "--public" ] && VISIBILITY="--public"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UPSTREAM="${UPSTREAM:-https://github.com/takagen99/Box.git}"

echo "== 1/5 拉取上游 Box =="
if [ -d "$WORK/.git" ]; then
  echo "  已存在 $WORK，跳过克隆"
else
  git clone --depth 1 "$UPSTREAM" "$WORK"
  rm -rf "$WORK/.git"
fi

echo "== 2/5 叠加自定义内容 =="
cp -r "$ROOT/custom" "$WORK/"
cp -r "$ROOT/.github" "$WORK/"
cp -f "$ROOT/BUILD-GUIDE.md" "$ROOT/README.md" "$ROOT/.gitignore" "$WORK/" 2>/dev/null || true
mkdir -p "$WORK/dist"
for f in tvbox.json warehouse.json report.md presets.txt collected.json; do
  [ -f "$ROOT/dist/$f" ] && cp -f "$ROOT/dist/$f" "$WORK/dist/" || true
done
[ -d "$ROOT/dist/history" ] && cp -r "$ROOT/dist/history" "$WORK/dist/" || true

echo "== 3/5 初始化 git =="
cd "$WORK"
git init -b main >/dev/null
git add -A
git -c user.name="${GIT_AUTHOR_NAME:-tvbox}" -c user.email="${GIT_AUTHOR_EMAIL:-tvbox@local}" \
    commit -m "chore: 自用 TVBox 构建工程初始化" >/dev/null

echo "== 4/5 创建远端仓库 =="
if command -v gh >/dev/null 2>&1; then
  gh repo create "$REPO" "$VISIBILITY" --source=. --remote=origin --push
  echo "  仓库已推送：https://github.com/$REPO"
else
  echo "  未检测到 gh，请手动执行："
  echo "    git remote add origin git@github.com:$REPO.git"
  echo "    git push -u origin main"
fi

echo "== 5/5 下一步（必须做） =="
cat <<'TIP'

1) 生成签名密钥（本机执行，一次即可）：
   keytool -genkeypair -v -keystore tvbox-release.jks -alias tvbox \
     -keyalg RSA -keysize 2048 -validity 10000 \
     -storepass 你的密码 -keypass 你的密码 \
     -dname "CN=TVBox, OU=Personal, O=Home, L=Wuhan, ST=Hubei, C=CN"
   base64 -w0 tvbox-release.jks > keystore.b64      # Windows: certutil -encode 或用 PowerShell 转 base64

2) 仓库 Settings → Secrets and variables → Actions，添加：
   TVB_KEYSTORE_BASE64     = keystore.b64 的全部内容
   TVB_KEYSTORE_PASSWORD   = 你的密码
   TVB_KEY_ALIAS           = tvbox
   TVB_KEY_PASSWORD        = 你的密码
   TVB_USER_CONFIG         = 你的自用源 JSON（可选，强烈建议，避免线路进仓库）

3) Actions → “构建 TVBox APK” → Run workflow，选 both + arm64 → 跑完在 Artifacts 下载。

TIP
