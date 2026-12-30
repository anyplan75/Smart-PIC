#!/bin/zsh
# Smart-PIC 맥 앱을 만듭니다. 비밀 값은 쓰지 않습니다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/Smart-PIC.app"
BIN="$APP/Contents/MacOS/Smart-PIC"

export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/mac/Info.plist" "$APP/Contents/Info.plist"
if [[ -f "$ROOT/mac/AppIcon.icns" ]]; then
  cp "$ROOT/mac/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
fi
printf 'APPL????' > "$APP/Contents/PkgInfo"

swiftc -O -parse-as-library \
  -target arm64-apple-macosx13.0 \
  -framework Cocoa -framework WebKit \
  -o "$BIN" \
  "$ROOT/mac/AppMain.swift"

chmod +x "$BIN"
codesign --force --deep -s - "$APP" >/dev/null
echo "MAC_APP $APP"
