#!/bin/zsh
# Smart-PIC 맥 앱을 Mac App Store 묶음으로 만들어 TestFlight에 올립니다.
# 비밀 값은 화면에 찍지 않습니다. 열쇠는 ~/.appstoreconnect/private_keys 만 읽습니다.
# 예전 Smart PIC 기록(com.anyplan75.smartpic)에는 올리지 않습니다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUNDLE_ID="com.anyplan75.smartpic.mac"
OLD_BUNDLE_ID="com.anyplan75.smartpic"
TEAM_ID="ZJYZ656BL8"
VERSION="1.0"
BUILD_VERSION="${MAS_BUILD_VERSION:-10}"
APP="$ROOT/mac/build/Smart-PIC-mas.app"
PROFILE="$ROOT/mac/build/SmartPIC_Mac_App_Store.provisionprofile"
PKG="$ROOT/mac/build/Smart-PIC-mac-${VERSION}-${BUILD_VERSION}.pkg"
ENTITLEMENTS="$ROOT/mac/SmartPIC.entitlements"
APP_IDENTITY="3rd Party Mac Developer Application: JUN CHO (${TEAM_ID})"
INSTALLER_IDENTITY="3rd Party Mac Developer Installer: JUN CHO (${TEAM_ID})"

if [[ "$BUNDLE_ID" == "$OLD_BUNDLE_ID" ]]; then
  echo "예전 Smart PIC 묶음 아이디입니다. 올리지 않습니다." >&2
  exit 1
fi

KEY_DIR="${HOME}/.appstoreconnect/private_keys"
META_FILE="$(find "$KEY_DIR" -maxdepth 1 -name '*.txt' -print -quit)"
if [[ -z "$META_FILE" ]]; then
  echo "App Store Connect 열쇠 폴더에 이름 파일이 없습니다." >&2
  exit 1
fi

eval "$(python3 - "$META_FILE" <<'PY'
import shlex, sys
from pathlib import Path
vals = {}
for line in Path(sys.argv[1]).read_text().splitlines():
    if "=" not in line or line.strip().startswith("#"):
        continue
    key, value = line.split("=", 1)
    vals[key.strip()] = value.strip().strip('"').strip("'")
need = ("ASC_KEY_ID", "ASC_ISSUER_ID")
missing = [name for name in need if not vals.get(name)]
if missing:
    sys.stderr.write("열쇠 이름 파일에 필요한 항목이 없습니다.\n")
    sys.exit(1)
print(f"ASC_KEY_ID={shlex.quote(vals['ASC_KEY_ID'])}")
print(f"ASC_ISSUER_ID={shlex.quote(vals['ASC_ISSUER_ID'])}")
PY
)"

redact_log() {
  python3 -c 'import sys,re
text=sys.stdin.read()
text=re.sub(r"AuthKey_[A-Za-z0-9]+\.p8","AuthKey_[redacted].p8",text)
text=re.sub(r"identifier:\s*[A-Za-z0-9]+","identifier: [redacted]",text)
text=re.sub(r"issuer:\s*[0-9a-fA-F-]{8,}","issuer: [redacted]",text)
text=re.sub(r"(authenticationKeyID\s+)\S+",r"\1[redacted]",text)
text=re.sub(r"(authenticationKeyIssuerID\s+)\S+",r"\1[redacted]",text)
text=re.sub(r"(apiKey\s+)\S+",r"\1[redacted]",text)
text=re.sub(r"(apiIssuer\s+)\S+",r"\1[redacted]",text)
text=re.sub(r"ASC_(KEY|ISSUER)_ID=\S+", r"ASC_\1_ID=[redacted]", text)
print(text, end="")'
}

echo "== 맥 앱 기록과 프로파일 확인 =="
python3 "$ROOT/scripts/asc_mac_profile.py" ensure

if [[ ! -f "$PROFILE" ]]; then
  echo "맥 App Store 프로파일이 없습니다." >&2
  exit 1
fi

echo "== 맥 화면 파일 =="
if [[ ! -f "$ROOT/app/dist/index.html" ]]; then
  (cd "$ROOT/app" && npm run build)
fi

echo "== 맥 App Store 앱 묶음 =="
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/mac/Info.plist" "$APP/Contents/Info.plist"
cp "$ROOT/mac/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
printf 'APPL????' > "$APP/Contents/PkgInfo"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD_VERSION}" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Delete :ITSAppUsesNonExemptEncryption' "$APP/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :ITSAppUsesNonExemptEncryption bool false' "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Delete :LSApplicationCategoryType' "$APP/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :LSApplicationCategoryType string public.app-category.photography' "$APP/Contents/Info.plist"

swiftc -O -parse-as-library \
  -target arm64-apple-macosx13.0 \
  -framework Cocoa -framework WebKit \
  -o "$APP/Contents/MacOS/Smart-PIC" \
  "$ROOT/mac/AppMain.swift"
chmod +x "$APP/Contents/MacOS/Smart-PIC"
cp "$PROFILE" "$APP/Contents/embedded.provisionprofile"

echo "== 맥 앱 서명 =="
codesign --force \
  --sign "$APP_IDENTITY" \
  --entitlements "$ENTITLEMENTS" \
  --options runtime \
  --timestamp \
  "$APP" 2>&1 | redact_log

SIGN_INFO="$(codesign -dv --verbose=2 "$APP" 2>&1 || true)"
if [[ "$SIGN_INFO" != *"3rd Party Mac Developer Application"* && "$SIGN_INFO" != *"Mac App Distribution"* ]]; then
  echo "맥 앱이 Mac App Distribution 신원으로 서명되지 않았습니다." >&2
  exit 1
fi
BUNDLE_IN_APP="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist")"
VERSION_IN_APP="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")"
BUILD_IN_APP="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$APP/Contents/Info.plist")"
echo "MAC_BUNDLE ${BUNDLE_IN_APP}"
echo "MAC_VERSION ${VERSION_IN_APP} ${BUILD_IN_APP}"
if [[ "$BUNDLE_IN_APP" != "$BUNDLE_ID" ]]; then
  echo "맥 앱 묶음 아이디가 기대한 값과 다릅니다." >&2
  exit 1
fi
if [[ "$BUNDLE_IN_APP" == "$OLD_BUNDLE_ID" ]]; then
  echo "예전 Smart PIC 묶음 아이디입니다. 올리지 않습니다." >&2
  exit 1
fi

echo "== 맥 설치 묶음 =="
rm -f "$PKG"
productbuild --component "$APP" /Applications \
  --sign "$INSTALLER_IDENTITY" \
  "$PKG"

if [[ ! -f "$PKG" ]]; then
  echo "맥 설치 파일을 만들지 못했습니다." >&2
  exit 1
fi
echo "PKG_OK"

if [[ "${SKIP_UPLOAD:-0}" == "1" ]]; then
  echo "SKIP_UPLOAD=1 — 업로드 생략"
  exit 0
fi

echo "== TestFlight 업로드 =="
xcrun altool --upload-app \
  --type macos \
  --file "$PKG" \
  --apiKey "$ASC_KEY_ID" \
  --apiIssuer "$ASC_ISSUER_ID" \
  2>&1 | redact_log
echo "업로드 요청을 보냈습니다. 번들: ${BUNDLE_ID}"
