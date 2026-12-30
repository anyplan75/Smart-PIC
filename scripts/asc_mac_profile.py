#!/usr/bin/env python3
"""Smart-PIC 맥 App Store 프로파일을 확인하고, 없으면 만듭니다.
비밀 값은 출력하지 않습니다. 열쇠는 ~/.appstoreconnect/private_keys 만 읽습니다.
예전 Smart PIC 기록(com.anyplan75.smartpic)은 쓰지 않습니다.
"""

from __future__ import annotations

import base64
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import jwt

BUNDLE_ID = "com.anyplan75.smartpic.mac"
OLD_BUNDLE_ID = "com.anyplan75.smartpic"
PROFILE_NAME = "SmartPIC Mac App Store"
OUT_PATH = Path(__file__).resolve().parents[1] / "mac" / "build" / "SmartPIC_Mac_App_Store.provisionprofile"


def load_token() -> str:
    key_dir = Path.home() / ".appstoreconnect" / "private_keys"
    metas = list(key_dir.glob("*.txt"))
    if not metas:
        raise SystemExit("이름 파일이 없습니다.")
    vals: dict[str, str] = {}
    for line in metas[0].read_text().splitlines():
        if "=" not in line or line.strip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        vals[key.strip()] = value.strip().strip('"').strip("'")
    key_id = vals.get("ASC_KEY_ID")
    issuer = vals.get("ASC_ISSUER_ID")
    if not key_id or not issuer:
        raise SystemExit("열쇠 이름 항목이 없습니다.")
    key_path = key_dir / f"AuthKey_{key_id}.p8"
    if not key_path.is_file():
        raise SystemExit("비공개 열쇠 파일이 없습니다.")
    now = int(time.time())
    token = jwt.encode(
        {"iss": issuer, "iat": now, "exp": now + 1100, "aud": "appstoreconnect-v1"},
        key_path.read_text(),
        algorithm="ES256",
        headers={"kid": key_id, "typ": "JWT"},
    )
    return token.decode() if isinstance(token, bytes) else token


TOKEN = load_token()


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        "https://api.appstoreconnect.apple.com" + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raw = error.read().decode(errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"errors": [{"title": "unparsed", "detail": "응답을 읽지 못했습니다."}]}
        return error.code, parsed


def err_titles(payload: dict) -> str:
    errors = payload.get("errors") or []
    parts = []
    for item in errors:
        parts.append(f"{item.get('status')}:{item.get('code')}:{item.get('title')}")
    return "; ".join(parts) or "이유 없음"


def find_app() -> dict | None:
    query = urllib.parse.quote(BUNDLE_ID)
    status, data = call("GET", f"/v1/apps?filter[bundleId]={query}&limit=20")
    if status != 200:
        raise SystemExit(f"앱 조회 실패 HTTP {status} {err_titles(data)}")
    for item in data.get("data") or []:
        attrs = item.get("attributes") or {}
        bundle = attrs.get("bundleId")
        if bundle == OLD_BUNDLE_ID:
            continue
        if bundle == BUNDLE_ID:
            return item
    return None


def find_bundle() -> dict | None:
    query = urllib.parse.quote(BUNDLE_ID)
    status, data = call("GET", f"/v1/bundleIds?filter[identifier]={query}&limit=10")
    if status != 200:
        raise SystemExit(f"묶음 아이디 조회 실패 HTTP {status} {err_titles(data)}")
    for item in data.get("data") or []:
        if (item.get("attributes") or {}).get("identifier") == BUNDLE_ID:
            return item
    return None


def find_mac_distribution_cert() -> dict | None:
    status, data = call("GET", "/v1/certificates?limit=50")
    if status != 200:
        raise SystemExit(f"인증서 조회 실패 HTTP {status} {err_titles(data)}")
    chosen = None
    for item in data.get("data") or []:
        attrs = item.get("attributes") or {}
        if attrs.get("certificateType") == "MAC_APP_DISTRIBUTION":
            chosen = item
    return chosen


def write_profile(content_b64: str) -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_bytes(base64.b64decode(content_b64))
    print(f"PROFILE_WRITTEN {OUT_PATH.name}")


def find_existing_profile(bundle_res_id: str) -> dict | None:
    status, data = call("GET", f"/v1/bundleIds/{bundle_res_id}/profiles?limit=50")
    if status != 200:
        raise SystemExit(f"프로파일 조회 실패 HTTP {status} {err_titles(data)}")
    for item in data.get("data") or []:
        attrs = item.get("attributes") or {}
        if attrs.get("profileType") == "MAC_APP_STORE" and attrs.get("profileState") == "ACTIVE":
            return item
    return None


def ensure() -> None:
    app = find_app()
    if not app:
        print(f"APP_NONE {BUNDLE_ID}")
        raise SystemExit(3)
    attrs = app.get("attributes") or {}
    print(f"APP_OK {attrs.get('name')} {BUNDLE_ID}")

    bundle = find_bundle()
    if not bundle:
        print(f"BUNDLE_NONE {BUNDLE_ID}")
        raise SystemExit(4)
    bundle_res_id = bundle.get("id")

    existing = find_existing_profile(bundle_res_id)
    if existing:
        content = (existing.get("attributes") or {}).get("profileContent")
        if content:
            write_profile(content)
            print("PROFILE_EXISTS")
            return
        status, data = call("GET", f"/v1/profiles/{existing.get('id')}")
        if status != 200:
            raise SystemExit(f"프로파일 내용 조회 실패 HTTP {status} {err_titles(data)}")
        content = ((data.get("data") or {}).get("attributes") or {}).get("profileContent")
        if not content:
            raise SystemExit("프로파일 내용이 없습니다.")
        write_profile(content)
        print("PROFILE_EXISTS")
        return

    cert = find_mac_distribution_cert()
    if not cert:
        print("CERT_NONE MAC_APP_DISTRIBUTION")
        raise SystemExit(5)

    body = {
        "data": {
            "type": "profiles",
            "attributes": {
                "name": PROFILE_NAME,
                "profileType": "MAC_APP_STORE",
            },
            "relationships": {
                "bundleId": {"data": {"type": "bundleIds", "id": bundle_res_id}},
                "certificates": {"data": [{"type": "certificates", "id": cert.get("id")}]},
            },
        }
    }
    status, data = call("POST", "/v1/profiles", body)
    if status not in (200, 201):
        print(f"PROFILE_FAIL HTTP {status} {err_titles(data)}")
        raise SystemExit(6)
    content = ((data.get("data") or {}).get("attributes") or {}).get("profileContent")
    if not content:
        raise SystemExit("만든 프로파일 내용이 없습니다.")
    write_profile(content)
    print("PROFILE_CREATED")


def status_only() -> None:
    app = find_app()
    if not app:
        print(f"APP_NONE {BUNDLE_ID}")
        raise SystemExit(3)
    attrs = app.get("attributes") or {}
    print(f"APP_OK {attrs.get('name')} {BUNDLE_ID}")


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "ensure"
    if action == "status":
        status_only()
        return
    if action == "ensure":
        ensure()
        return
    raise SystemExit("사용법: asc_mac_profile.py [ensure|status]")


if __name__ == "__main__":
    main()
