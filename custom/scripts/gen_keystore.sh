#!/usr/bin/env bash
# 生成一次性的 release 签名密钥，并输出可直接贴进 GitHub Secrets 的 base64。
#
# 用法：
#   bash custom/scripts/gen_keystore.sh [输出目录]
#
# 特点：
# - 密钥文件与 base64 都落盘在输出目录（默认 ./secrets），该目录已被 .gitignore 排除
# - 密码随机生成，写在 keystore-info.txt 里；务必妥善保存，丢了无法再覆盖升级
set -euo pipefail

OUT="${1:-./secrets}"
mkdir -p "$OUT"

if [ -f "$OUT/tvbox-release.jks" ]; then
  echo "已存在 $OUT/tvbox-release.jks，先备份再删除后再跑" >&2
  exit 1
fi

PASS="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 20)"
ALIAS="tvbox"

keytool -genkeypair -v \
  -keystore "$OUT/tvbox-release.jks" \
  -alias "$ALIAS" -keyalg RSA -keysize 2048 -validity 10000 \
  -storepass "$PASS" -keypass "$PASS" \
  -dname "CN=TVBox, OU=Personal, O=Home, L=Wuhan, ST=Hubei, C=CN" >/dev/null

if command -v base64 >/dev/null 2>&1; then
  base64 -w0 "$OUT/tvbox-release.jks" > "$OUT/keystore.b64" 2>/dev/null \
    || base64 "$OUT/tvbox-release.jks" | tr -d '\n' > "$OUT/keystore.b64"
else
  echo "请在 PowerShell 中执行：" >&2
  echo "  [Convert]::ToBase64String([IO.File]::ReadAllBytes('$OUT/tvbox-release.jks')) | Set-Content '$OUT/keystore.b64' -NoNewline" >&2
  exit 1
fi

cat > "$OUT/keystore-info.txt" <<EOF
# TVBox 签名信息（勿提交、勿公开）
keystore 文件 : $OUT/tvbox-release.jks
base64 文件   : $OUT/keystore.b64

GitHub Secrets 需要填 4 项：
  TVB_KEYSTORE_BASE64   = keystore.b64 的全部内容
  TVB_KEYSTORE_PASSWORD = $PASS
  TVB_KEY_ALIAS         = $ALIAS
  TVB_KEY_PASSWORD      = $PASS
EOF

echo "已生成："
echo "  $OUT/tvbox-release.jks"
echo "  $OUT/keystore.b64"
echo "  $OUT/keystore-info.txt  ← 里面是 4 个 Secret 的值"
