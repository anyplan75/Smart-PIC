"""개인 맥 서버의 연결 암호와 와이파이 주소를 다룹니다.

암호 값은 코드에 넣지 않습니다. 사용자가 secrets/.env 에 적거나,
서버를 켤 때마다 새로 만들어 맥 화면에만 보여 줍니다.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
from pathlib import Path

from server.project_store import ROOT_DIR

STATUS_PATH = ROOT_DIR / "secrets" / "connect-status.json"
CODE_ENV = "SMARTPIC_CONNECT_CODE"
HEADER_NAME = "x-smartpic-code"

_ACTIVE_CODE = ""
_CODE_SOURCE = "generated"


def _read_env_code() -> str:
    return (os.getenv(CODE_ENV) or "").strip()


def _new_code() -> str:
    return f"{secrets.randbelow(1000000):06d}"


def lan_addresses(port: int) -> list[str]:
    """같은 와이파이의 폰·패드가 넣을 주소 목록을 만듭니다."""
    found: list[str] = []
    for iface in ("en0", "en1", "en2", "bridge0"):
        try:
            ip = subprocess.check_output(["ipconfig", "getifaddr", iface], text=True, stderr=subprocess.DEVNULL).strip()
        except Exception:
            ip = ""
        if ip and not ip.startswith("127.") and ip not in found:
            found.append(ip)
    if not found:
        try:
            hostname = socket.gethostname()
            for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
                ip = info[4][0]
                if ip and not ip.startswith("127.") and ip not in found:
                    found.append(ip)
        except Exception:
            pass
    return [f"http://{ip}:{port}" for ip in found]


def prepare_connect_code() -> str:
    """서버가 켜질 때 연결 암호를 정합니다. 값은 반환만 하고 기록하지 않습니다."""
    global _ACTIVE_CODE, _CODE_SOURCE
    chosen = _read_env_code()
    if chosen:
        _ACTIVE_CODE = chosen
        _CODE_SOURCE = "user"
    else:
        _ACTIVE_CODE = _new_code()
        _CODE_SOURCE = "generated"
    return _ACTIVE_CODE


def current_code() -> str:
    if not _ACTIVE_CODE:
        prepare_connect_code()
    return _ACTIVE_CODE


def code_source() -> str:
    return _CODE_SOURCE


def codes_match(given: str | None) -> bool:
    expected = current_code()
    got = (given or "").strip()
    if not expected or not got:
        return False
    return secrets.compare_digest(got, expected)


def is_loopback(host: str | None) -> bool:
    value = (host or "").strip().lower()
    return value in {"127.0.0.1", "::1", "localhost"}


def write_status(port: int) -> None:
    """맥 안내 화면이 읽을 상태 파일입니다. git에는 올리지 않습니다."""
    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "port": port,
        "code_source": code_source(),
        "lan_urls": lan_addresses(port),
        "local_url": f"http://127.0.0.1:{port}",
        "mac_page": f"http://127.0.0.1:{port}/mac",
    }
    STATUS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(STATUS_PATH, 0o600)
    except OSError:
        pass


def mac_status(port: int) -> dict:
    return {
        "service": "Smart-PIC",
        "port": port,
        "code": current_code(),
        "code_source": code_source(),
        "code_source_label": "직접 정한 암호" if code_source() == "user" else "이번에 새로 만든 암호",
        "lan_urls": lan_addresses(port),
        "local_url": f"http://127.0.0.1:{port}",
        "note_localhost": "127.0.0.1은 이 맥에서만 됩니다. 실제 아이폰과 아이패드에는 아래 와이파이 주소를 넣으세요.",
    }
