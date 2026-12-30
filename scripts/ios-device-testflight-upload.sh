#!/bin/zsh
# Smart-PIC 폰 또는 패드 앱을 App Store용으로 내보내고, 앱 기록이 있으면 TestFlight에 올립니다.
# 비밀 값은 화면에 찍지 않습니다. 열쇠는 ~/.appstoreconnect/private_keys 만 읽습니다.
# 예전 Smart PIC 기록(com.anyplan75.smartpic)에는 올리지 않습니다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEVICE="${1:-}"
if [[ "$DEVICE" != "phone" && "$DEVICE" != "pad" ]]; then
  echo "사용법: ios-device-testflight-upload.sh phone|pad" >&2
  exit 1
fi

if [[ "$DEVICE" == "phone" ]]; then
  BUNDLE_ID="com.anyplan75.smartpic.phone"
  APP_LABEL="Smart-PIC 폰"
else
  BUNDLE_ID="com.anyplan75.smartpic.pad"
  APP_LABEL="Smart-PIC 패드"
fi

TEAM_ID="ZJYZ656BL8"
APP_DIR="$ROOT/$DEVICE"
BUILD_DIR="$APP_DIR/ios/build"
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

echo "== ${APP_LABEL} 앱 기록 확인 =="
APP_READY="$(python3 - "$BUNDLE_ID" <<'PY'
import json, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path
import jwt

bundle = sys.argv[1]
key_dir = Path.home() / ".appstoreconnect" / "private_keys"
vals = {}
for line in next(key_dir.glob("*.txt")).read_text().splitlines():
    if "=" not in line or line.strip().startswith("#"):
        continue
    key, value = line.split("=", 1)
    vals[key.strip()] = value.strip().strip('"').strip("'")
now = int(time.time())
token = jwt.encode(
    {"iss": vals["ASC_ISSUER_ID"], "iat": now, "exp": now + 1100, "aud": "appstoreconnect-v1"},
    (key_dir / f"AuthKey_{vals['ASC_KEY_ID']}.p8").read_text(),
    algorithm="ES256",
    headers={"kid": vals["ASC_KEY_ID"], "typ": "JWT"},
)
if isinstance(token, bytes):
    token = token.decode()
query = urllib.parse.quote(bundle)
req = urllib.request.Request(
    "https://api.appstoreconnect.apple.com/v1/apps?filter[bundleId]=" + query + "&limit=10",
    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
)
with urllib.request.urlopen(req, timeout=45) as response:
    data = json.loads(response.read().decode())
for item in data.get("data") or []:
    attrs = item.get("attributes") or {}
    if attrs.get("bundleId") == bundle:
        print("yes")
        print(attrs.get("name") or "", file=sys.stderr)
        raise SystemExit(0)
print("no")
PY
)"

if [[ "$APP_READY" != "yes" ]]; then
  echo "App Store Connect에 ${APP_LABEL} 앱 기록이 없어 업로드를 멈춥니다." >&2
  exit 3
fi
echo "APP_RECORD_OK ${BUNDLE_ID}"

mkdir -p "$BUILD_DIR"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"

echo "== 화면 파일 넣기 =="
(cd "$APP_DIR" && npm run build && npx cap sync ios)

echo "== 배포용 아카이브 =="
rm -rf "$ARCHIVE_PATH"
xcodebuild -project "$APP_DIR/ios/App/App.xcodeproj" -scheme App -configuration Release \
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
  -exportOptionsPlist "$APP_DIR/ios/ExportOptions-appstore.plist" \
  -allowProvisioningUpdates \
  -authenticationKeyPath "$KEY_PATH" \
  -authenticationKeyID "$ASC_KEY_ID" \
  -authenticationKeyIssuerID "$ASC_ISSUER_ID" \
  2>&1 | redact_log

IPA="$(find "$EXPORT_DIR" -name '*.ipa' -print -quit)"
if [[ -z "$IPA" ]]; then
  echo "App Store 설치 파일을 만들지 못했습니다." >&2
  exit 1
fi
echo "EXPORT_OK"

python3 - "$IPA" "$BUNDLE_ID" <<'PY'
import plistlib, sys, zipfile
ipa, expect = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(ipa) as zf:
    names = [n for n in zf.namelist() if n.startswith("Payload/") and n.endswith(".app/Info.plist") and n.count("/") == 2]
    if not names:
        raise SystemExit("설치 파일 안의 Info.plist를 찾지 못했습니다.")
    info = plistlib.loads(zf.read(names[0]))
print("IPA_BUNDLE", info.get("CFBundleIdentifier"))
print("IPA_VERSION", info.get("CFBundleShortVersionString"), info.get("CFBundleVersion"))
if info.get("CFBundleIdentifier") != expect:
    raise SystemExit("설치 파일의 묶음 아이디가 기대한 값과 다릅니다.")
if info.get("CFBundleIdentifier") == "com.anyplan75.smartpic":
    raise SystemExit("예전 Smart PIC 묶음 아이디입니다. 올리지 않습니다.")
PY

if [[ "$SKIP_UPLOAD" == "1" ]]; then
  echo "SKIP_UPLOAD=1 — 업로드 생략"
  exit 0
fi

echo "== TestFlight 업로드 =="
xcrun altool --upload-app -f "$IPA" -t ios --apiKey "$ASC_KEY_ID" --apiIssuer "$ASC_ISSUER_ID" \
  | redact_log
echo "업로드 요청을 보냈습니다. 번들: ${BUNDLE_ID}"
