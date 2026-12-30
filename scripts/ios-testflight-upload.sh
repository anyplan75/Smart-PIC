#!/bin/zsh
# Smart-PIC 아이폰 앱을 App Store용으로 내보내고, 성공하면 TestFlight에 올립니다.
# 비밀 값은 화면에 찍지 않습니다. 열쇠는 ~/.appstoreconnect/private_keys 만 읽습니다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

TEAM_ID="ZJYZ656BL8"
BUNDLE_ID="com.anyplan75.smartpic"
BUILD_DIR="$ROOT/app/ios/build"
ARCHIVE_PATH="$BUILD_DIR/Smart-PIC.xcarchive"
EXPORT_DIR="$BUILD_DIR/export"
SKIP_UPLOAD="${SKIP_UPLOAD:-0}"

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

KEY_PATH="$KEY_DIR/AuthKey_${ASC_KEY_ID}.p8"
if [[ ! -f "$KEY_PATH" ]]; then
  echo "App Store Connect 비공개 열쇠 파일이 없습니다." >&2
  exit 1
fi

redact_log() {
  python3 -c 'import sys,re
text=sys.stdin.read()
text=re.sub(r"AuthKey_[A-Za-z0-9]+\.p8","AuthKey_[redacted].p8",text)
text=re.sub(r"(authenticationKeyID|authenticationKeyIssuerID|apiKey|apiIssuer|issuer|identifier)[^\n]*", r"\1 [redacted]", text, flags=re.I)
text=re.sub(r"ASC_(KEY|ISSUER)_ID=\S+", r"ASC_\1_ID=[redacted]", text)
print(text, end="")'
}

mkdir -p "$BUILD_DIR"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"

echo "== 화면 파일 넣기 =="
(cd "$ROOT/app" && npm run build && npx cap sync ios)

echo "== 묶음 아이디와 앱 확인 =="
set +e
python3 "$ROOT/scripts/asc_ensure_app.py" ensure
ENSURE_STATUS=$?
set -e
if [[ "$ENSURE_STATUS" -ne 0 && "$ENSURE_STATUS" -ne 2 ]]; then
  echo "묶음 아이디 확인 실패" >&2
  exit 1
fi
if [[ "$ENSURE_STATUS" -eq 2 ]]; then
  echo "앱 기록은 아직 없습니다. 내보내기는 계속하고, 업로드는 앱 기록이 있을 때만 합니다."
fi

echo "== 배포용 아카이브 =="
rm -rf "$ARCHIVE_PATH"
xcodebuild -project "$ROOT/app/ios/App/App.xcodeproj" -scheme App -configuration Release \
  -destination 'generic/platform=iOS' \
  -archivePath "$ARCHIVE_PATH" \
  -allowProvisioningUpdates \
  -authenticationKeyPath "$KEY_PATH" \
  -authenticationKeyID "$ASC_KEY_ID" \
  -authenticationKeyIssuerID "$ASC_ISSUER_ID" \
  DEVELOPMENT_TEAM="$TEAM_ID" \
  PRODUCT_BUNDLE_IDENTIFIER="$BUNDLE_ID" \
  archive 2>&1 | redact_log

if [[ ! -d "$ARCHIVE_PATH" ]]; then
  echo "아카이브 실패" >&2
  exit 1
fi

echo "== App Store 내보내기 =="
rm -rf "$EXPORT_DIR"
mkdir -p "$EXPORT_DIR"
xcodebuild -exportArchive \
  -archivePath "$ARCHIVE_PATH" \
  -exportPath "$EXPORT_DIR" \
  -exportOptionsPlist "$ROOT/app/ios/ExportOptions-appstore.plist" \
  -allowProvisioningUpdates \
  -authenticationKeyPath "$KEY_PATH" \
  -authenticationKeyID "$ASC_KEY_ID" \
  -authenticationKeyIssuerID "$ASC_ISSUER_ID" \
  2>&1 | redact_log

IPA="$(find "$EXPORT_DIR" -name '*.ipa' -print -quit)"
if [[ -z "$IPA" ]]; then
  echo "App Store 설치 파일을 만들지 못했습니다." >&2
  python3 "$ROOT/scripts/asc_ensure_app.py" status || true
  exit 1
fi
echo "EXPORT_OK"

python3 "$ROOT/scripts/asc_ensure_app.py" status

if [[ "$SKIP_UPLOAD" == "1" ]]; then
  echo "SKIP_UPLOAD=1 — 업로드 생략"
  exit 0
fi

APP_READY="$(python3 "$ROOT/scripts/asc_ensure_app.py" status | awk '/^APP / {print $2}')"
if [[ "$APP_READY" != "yes" ]]; then
  echo "App Store Connect에 앱 기록이 없어 업로드를 멈춥니다." >&2
  exit 3
fi

echo "== TestFlight 업로드 =="
xcrun altool --upload-app -f "$IPA" -t ios --apiKey "$ASC_KEY_ID" --apiIssuer "$ASC_ISSUER_ID" \
  | redact_log
echo "업로드 요청을 보냈습니다. 번들: ${BUNDLE_ID}"
