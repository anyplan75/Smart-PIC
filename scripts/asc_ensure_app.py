#!/usr/bin/env python3
"""Smart-PIC 묶음 아이디와 App Store Connect 앱이 없으면 등록합니다.
비밀 값은 출력하지 않습니다. 열쇠는 저장소 밖 ~/.appstoreconnect/private_keys 만 읽습니다.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import jwt

BUNDLE_ID = "com.anyplan75.smartpic"
APP_NAME = "Smart-PIC"
SKU = "smartpic-ios"
LOCALE = "ko"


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


def find_bundle() -> dict | None:
    query = urllib.parse.quote(BUNDLE_ID)
    status, data = call("GET", f"/v1/bundleIds?filter[identifier]={query}&limit=5")
    if status != 200:
        raise SystemExit(f"묶음 아이디 조회 실패 HTTP {status} {err_titles(data)}")
    for item in data.get("data") or []:
        if (item.get("attributes") or {}).get("identifier") == BUNDLE_ID:
            return item
    return None


def find_app() -> dict | None:
    query = urllib.parse.quote(BUNDLE_ID)
    status, data = call("GET", f"/v1/apps?filter[bundleId]={query}&limit=5")
    if status != 200:
        raise SystemExit(f"앱 조회 실패 HTTP {status} {err_titles(data)}")
    for item in data.get("data") or []:
        if (item.get("attributes") or {}).get("bundleId") == BUNDLE_ID:
            return item
    return None


def ensure_bundle() -> None:
    if find_bundle():
        print(f"BUNDLE_EXISTS {BUNDLE_ID}")
        return
    status, data = call(
        "POST",
        "/v1/bundleIds",
        {
            "data": {
                "type": "bundleIds",
                "attributes": {
                    "identifier": BUNDLE_ID,
                    "name": "SmartPIC",
                    "platform": "IOS",
                },
            }
        },
    )
    if status in (200, 201):
        print(f"BUNDLE_CREATED {BUNDLE_ID}")
        return
    print(f"BUNDLE_FAIL {BUNDLE_ID} HTTP {status} {err_titles(data)}")
    raise SystemExit(1)


def ensure_app() -> None:
    if find_app():
        print(f"APP_EXISTS {BUNDLE_ID}")
        return
    body = {
        "data": {
            "type": "apps",
            "attributes": {
                "bundleId": BUNDLE_ID,
                "name": APP_NAME,
                "primaryLocale": LOCALE,
                "sku": SKU,
                "platforms": ["IOS"],
            },
        }
    }
    status, data = call("POST", "/v1/apps", body)
    if status in (200, 201):
        print(f"APP_CREATED {BUNDLE_ID}")
        return
    print(f"APP_FAIL {BUNDLE_ID} HTTP {status} {err_titles(data)}")
    raise SystemExit(2)


def profile_status() -> None:
    bundle = find_bundle()
    if not bundle:
        print("PROFILE_NONE bundle missing")
        return
    bundle_res_id = bundle.get("id")
    status, data = call("GET", f"/v1/bundleIds/{bundle_res_id}/profiles?limit=50")
    if status != 200:
        print(f"PROFILE_QUERY_FAIL HTTP {status} {err_titles(data)}")
        return
    store = 0
    total = 0
    for item in data.get("data") or []:
        total += 1
        attrs = item.get("attributes") or {}
        kind = attrs.get("profileType") or ""
        state = attrs.get("profileState") or ""
        if kind == "IOS_APP_STORE" and state == "ACTIVE":
            store += 1
            print(f"PROFILE_STORE {attrs.get('name') or 'unnamed'}")
    print(f"PROFILE_COUNT total={total} appstore_active={store}")


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "ensure"
    if action == "ensure":
        ensure_bundle()
        ensure_app()
        profile_status()
        return
    if action == "status":
        print("BUNDLE", "yes" if find_bundle() else "no")
        print("APP", "yes" if find_app() else "no")
        profile_status()
        return
    raise SystemExit("사용법: asc_ensure_app.py [ensure|status]")


if __name__ == "__main__":
    main()
