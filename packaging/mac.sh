#!/bin/bash
# 打出 Mac 安装包：packaging/mac.sh，结果是 dist/知数回测-版本-芯片.dmg
# 签名和公证可选，证书和密码都在钥匙串里，不写在这里：
#   ZSBT_SIGN_ID="Developer ID Application: 名字 (编号)"   有就签名
#   ZSBT_NOTARY_PROFILE=notarytool 存在钥匙串里的名字      有就公证（要先签名）
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
VERSION=$("$PY" -c "import zsbt; print(zsbt.__version__)")
APP="dist/知数回测.app"
DMG="dist/知数回测-$VERSION-$(uname -m | sed 's/x86_64/intel/;s/arm64/apple/').dmg"
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT

"$PY" -m PyInstaller --noconfirm --workpath "$WORK/build" --distpath dist zsbt.spec
if [ -n "${ZSBT_SIGN_ID:-}" ]; then codesign --verify --deep --strict "$APP"; fi

mkdir "$WORK/dmg"
cp -R "$APP" "$WORK/dmg/"
ln -s /Applications "$WORK/dmg/应用程序"
hdiutil create -quiet -ov -volname "知数回测" -srcfolder "$WORK/dmg" -fs HFS+ -format UDZO "$DMG"

if [ -n "${ZSBT_NOTARY_PROFILE:-}" ]; then
  [ -n "${ZSBT_SIGN_ID:-}" ] || { echo "公证以前要先签名"; exit 1; }
  codesign --sign "$ZSBT_SIGN_ID" --timestamp "$DMG"
  xcrun notarytool submit "$DMG" --keychain-profile "$ZSBT_NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi
du -h "$DMG"
