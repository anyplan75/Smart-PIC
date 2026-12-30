"""
사진 한 장을 짧은 영상으로 바꾸는 AI 연결 모듈.

공통 입구는 BaseVideoGenerator 입니다.
나중에 Kling, Veo 같은 다른 서비스를 같은 자리에 붙일 수 있습니다.
지금은 Runway 한 곳만 실제로 구현합니다.

열쇠는 코드에 넣지 않습니다. secrets/.env 또는 루트 .env 의
RUNWAY_API_KEY 만 읽습니다. 열쇠가 없으면 호출하지 않습니다.
검증용으로는 FakeVideoGenerator 만 씁니다. 돈이 나가는 호출을 하지 않습니다.
"""

from __future__ import annotations

import base64
import os
import subprocess
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from server.project_store import ROOT_DIR

# 비밀 값이 있으면 비밀 파일에서만 읽습니다. 코드에는 넣지 않습니다.
load_dotenv(ROOT_DIR / "secrets" / ".env")
load_dotenv(ROOT_DIR / ".env")

# 원본 사진의 얼굴·글자·구도를 바꾸지 않는 절제된 움직임만 요청합니다.
DEFAULT_PROMPT = (
    "Keep the original photograph unchanged. "
    "Add only subtle, restrained cinematic motion. "
    "Do not change faces, objects, text, colors, or composition. "
    "No morphing, no new objects, no camera shake."
)

RUNWAY_API_BASE = "https://api.dev.runwayml.com"
RUNWAY_VERSION = "2024-11-06"
RUNWAY_MODEL = "gen4_turbo"
# 공식 안내: gen4_turbo 는 1초당 5크레딧, 1크레딧은 0.01달러.
RUNWAY_USD_PER_SEC = 0.05
DEFAULT_USD_KRW = 1400.0
DEFAULT_BUDGET_KRW = 3000
DEFAULT_TIMEOUT_SEC = 120.0


class AiBridgeError(Exception):
    """AI 영상 만들기가 실패했을 때 올립니다."""


class AiTimeoutError(AiBridgeError):
    """AI 영상 만들기가 제한 시간을 넘겼을 때 올립니다."""


class AiBudgetError(AiBridgeError):
    """예상 비용이 예산 상한을 넘었을 때 올립니다."""


class BaseVideoGenerator(ABC):
    """사진→영상 서비스가 지켜야 하는 공통 입구입니다."""

    name = "base"

    @abstractmethod
    def generate(
        self,
        image_path: Path,
        output_path: Path,
        duration_sec: float,
        aspect: str,
        prompt: str = DEFAULT_PROMPT,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        """사진을 영상으로 만들고, 결과 정보를 돌려줍니다."""


def usd_krw_rate() -> float:
    """예상 비용을 원화로 바꿀 때 쓰는 환율. 비밀 값이 아닙니다."""
    try:
        return max(1.0, float(os.getenv("SMARTPIC_USD_KRW") or DEFAULT_USD_KRW))
    except ValueError:
        return DEFAULT_USD_KRW


def billed_seconds(duration_sec: float) -> int:
    """Runway gen4_turbo 는 2초에서 10초 사이만 받습니다."""
    return max(2, min(10, int(round(float(duration_sec) or 2.0))))


def estimate_clip_cost(duration_sec: float) -> dict[str, Any]:
    """컷 하나의 예상 비용을 달러와 원화로 계산합니다."""
    seconds = billed_seconds(duration_sec)
    usd = round(seconds * RUNWAY_USD_PER_SEC, 4)
    krw = int(round(usd * usd_krw_rate()))
    return {
        "seconds": seconds,
        "usd": usd,
        "krw": krw,
        "usd_per_sec": RUNWAY_USD_PER_SEC,
        "usd_krw": usd_krw_rate(),
    }


def estimate_storyboard_cost(cards: list[dict[str, Any]], cuts: list[dict[str, Any]]) -> dict[str, Any]:
    """스토리보드에서 AI로 고른 컷 수와 예상 비용을 합칩니다."""
    cut_by_photo = {str(cut.get("photo") or ""): cut for cut in cuts}
    items = []
    total_krw = 0
    total_usd = 0.0
    for card in cards:
        if str(card.get("mode") or "") != "ai":
            continue
        photo = str(card.get("photo") or "")
        cut = cut_by_photo.get(photo) or {}
        duration = float(cut.get("duration") or 4.0)
        cost = estimate_clip_cost(duration)
        total_krw += int(cost["krw"])
        total_usd += float(cost["usd"])
        items.append({"photo": photo, "duration_sec": duration, **cost})
    return {
        "ai_count": len(items),
        "estimated_usd": round(total_usd, 4),
        "estimated_krw": total_krw,
        "items": items,
        "prompt": DEFAULT_PROMPT,
        "service": "runway",
        "model": RUNWAY_MODEL,
    }


def runway_key_present() -> bool:
    """열쇠가 있는지만 확인합니다. 값은 돌려주지 않습니다."""
    return bool((os.getenv("RUNWAY_API_KEY") or "").strip())


def adapter_name() -> str:
    """지금 쓸 연결 이름. 검증 때는 fake 를 씁니다."""
    return (os.getenv("SMARTPIC_AI_ADAPTER") or "runway").strip().lower() or "runway"


def fake_mode() -> str:
    return (os.getenv("SMARTPIC_AI_FAKE_MODE") or "ok").strip().lower() or "ok"


def paid_calls_allowed() -> bool:
    """유료 호출은 따로 켜야만 합니다. 기본값은 꺼짐입니다."""
    return (os.getenv("SMARTPIC_AI_ALLOW_PAID") or "").strip() in {"1", "true", "yes", "on"}


def ai_status() -> dict[str, Any]:
    """화면에 보여 줄 AI 연결 상태. 열쇠 값은 넣지 않습니다."""
    adapter = adapter_name()
    key_ok = runway_key_present()
    if adapter == "fake":
        note = "검증용 가짜 연결입니다. 유료 호출을 하지 않습니다."
        ready = True
    elif not key_ok:
        note = "Runway 열쇠가 없어 AI 컷은 2.5D로 바꿉니다."
        ready = False
    elif not paid_calls_allowed():
        note = "유료 호출이 꺼져 있어 AI 컷은 2.5D로 바꿉니다."
        ready = False
    else:
        note = "Runway로 AI 컷을 만들 수 있습니다."
        ready = True
    return {
        "adapter": adapter,
        "service": "runway",
        "key_present": key_ok,
        "paid_allowed": paid_calls_allowed(),
        "ready": ready,
        "note": note,
        "prompt": DEFAULT_PROMPT,
        "default_budget_krw": DEFAULT_BUDGET_KRW,
    }


def _runway_ratio(aspect: str) -> str:
    if str(aspect) == "9:16":
        return "720:1280"
    return "1280:720"


def _image_data_uri(image_path: Path) -> str:
    raw = Path(image_path).read_bytes()
    suffix = Path(image_path).suffix.lower()
    mime = "image/png" if suffix == ".png" else "image/jpeg"
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def normalize_ai_clip(src: Path, dst: Path, duration_sec: float, width: int, height: int) -> None:
    """받은 영상을 우리 타임라인 크기와 24fps로 맞춥니다."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p",
        "-t",
        f"{max(0.5, float(duration_sec)):.3f}",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(dst),
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0 or not dst.is_file():
        raise AiBridgeError("AI 영상을 우리 화면 크기에 맞추지 못했습니다.")


def _write_local_preview_clip(image_path: Path, output_path: Path, duration_sec: float, width: int, height: int) -> None:
    """가짜 연결이 돈 없이 짧은 확인용 영상을 만듭니다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(24, int(round(float(duration_sec) * 24)))
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(image_path),
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        f"zoompan=z='min(zoom+0.0008,1.04)':d={frames}:s={width}x{height}:fps=24,"
        "format=yuv420p",
        "-t",
        f"{max(0.5, float(duration_sec)):.3f}",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0 or not output_path.is_file():
        raise AiBridgeError("가짜 AI 영상을 만들지 못했습니다.")


class RunwayVideoGenerator(BaseVideoGenerator):
    """Runway 사진→영상 연결. 열쇠가 있을 때만 부릅니다."""

    name = "runway"

    def generate(
        self,
        image_path: Path,
        output_path: Path,
        duration_sec: float,
        aspect: str,
        prompt: str = DEFAULT_PROMPT,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        key = (os.getenv("RUNWAY_API_KEY") or "").strip()
        if not key:
            raise AiBridgeError("Runway 열쇠가 없습니다.")
        if not paid_calls_allowed():
            raise AiBridgeError("유료 호출이 꺼져 있습니다.")

        headers = {
            "Authorization": f"Bearer {key}",
            "X-Runway-Version": RUNWAY_VERSION,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        body = {
            "model": RUNWAY_MODEL,
            "promptImage": _image_data_uri(image_path),
            "promptText": prompt or DEFAULT_PROMPT,
            "ratio": _runway_ratio(aspect),
            "duration": billed_seconds(duration_sec),
        }
        started = time.time()
        try:
            with httpx.Client(timeout=30.0) as client:
                created = client.post(f"{RUNWAY_API_BASE}/v1/image_to_video", headers=headers, json=body)
                if created.status_code >= 400:
                    raise AiBridgeError("Runway가 요청을 받지 않았습니다.")
                task_id = str((created.json() or {}).get("id") or "")
                if not task_id:
                    raise AiBridgeError("Runway 작업 번호를 받지 못했습니다.")
                video_url = ""
                while True:
                    if time.time() - started > float(timeout_sec):
                        raise AiTimeoutError("Runway 응답이 제한 시간을 넘겼습니다.")
                    polled = client.get(f"{RUNWAY_API_BASE}/v1/tasks/{task_id}", headers=headers)
                    if polled.status_code >= 400:
                        raise AiBridgeError("Runway 작업 상태를 읽지 못했습니다.")
                    info = polled.json() or {}
                    status = str(info.get("status") or "")
                    if status == "SUCCEEDED":
                        outputs = info.get("output") or []
                        video_url = str(outputs[0] if outputs else "")
                        break
                    if status in {"FAILED", "CANCELLED"}:
                        raise AiBridgeError("Runway 영상 만들기가 실패했습니다.")
                    time.sleep(2.0)
                if not video_url:
                    raise AiBridgeError("Runway 영상 주소가 없습니다.")
                downloaded = client.get(video_url, timeout=60.0)
                if downloaded.status_code >= 400:
                    raise AiBridgeError("Runway 영상을 내려받지 못했습니다.")
        except httpx.TimeoutException as exc:
            raise AiTimeoutError("Runway 연결이 제한 시간을 넘겼습니다.") from exc
        except httpx.HTTPError as exc:
            raise AiBridgeError("Runway에 연결하지 못했습니다.") from exc

        raw_path = Path(output_path).with_suffix(".runway.mp4")
        raw_path.write_bytes(downloaded.content)
        return {
            "ok": True,
            "service": self.name,
            "model": RUNWAY_MODEL,
            "raw_path": str(raw_path),
            "task_id": task_id,
        }


class FakeVideoGenerator(BaseVideoGenerator):
    """돈이 나가지 않는 검증용 연결. 실패·시간 초과·예산 초과를 흉내 냅니다."""

    name = "fake"

    def generate(
        self,
        image_path: Path,
        output_path: Path,
        duration_sec: float,
        aspect: str,
        prompt: str = DEFAULT_PROMPT,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        mode = fake_mode()
        if mode == "fail":
            raise AiBridgeError("가짜 연결이 실패를 흉내 냈습니다.")
        if mode == "timeout":
            time.sleep(min(float(timeout_sec) + 0.2, 3.0))
            raise AiTimeoutError("가짜 연결이 시간 초과를 흉내 냈습니다.")
        if mode == "budget":
            raise AiBudgetError("가짜 연결이 예산 초과를 흉내 냈습니다.")
        width, height = (1080, 1920) if str(aspect) == "9:16" else (1920, 1080)
        _write_local_preview_clip(image_path, output_path, duration_sec, width, height)
        return {
            "ok": True,
            "service": self.name,
            "model": "fake",
            "raw_path": str(output_path),
            "prompt": prompt or DEFAULT_PROMPT,
        }


class KlingVideoGenerator(BaseVideoGenerator):
    """나중에 Kling을 붙일 자리입니다. 지금은 호출하지 않습니다."""

    name = "kling"

    def generate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AiBridgeError("Kling 연결은 아직 준비되지 않았습니다.")


class VeoVideoGenerator(BaseVideoGenerator):
    """나중에 Veo를 붙일 자리입니다. 지금은 호출하지 않습니다."""

    name = "veo"

    def generate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AiBridgeError("Veo 연결은 아직 준비되지 않았습니다.")


def get_generator(name: str | None = None) -> BaseVideoGenerator:
    """이름에 맞는 생성기를 고릅니다."""
    chosen = (name or adapter_name()).strip().lower()
    if chosen == "fake":
        return FakeVideoGenerator()
    if chosen == "kling":
        return KlingVideoGenerator()
    if chosen == "veo":
        return VeoVideoGenerator()
    return RunwayVideoGenerator()


def generate_ai_clip(
    image_path: Path,
    output_path: Path,
    duration_sec: float,
    aspect: str,
    width: int,
    height: int,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
) -> dict[str, Any]:
    """
    AI 컷을 만듭니다.
    열쇠가 없거나 유료 호출이 꺼져 있으면 호출하지 않고 실패로 알려 줍니다.
    """
    adapter = adapter_name()
    if adapter != "fake":
        if not runway_key_present():
            raise AiBridgeError("Runway 열쇠가 없어 AI 컷을 만들지 못했습니다.")
        if not paid_calls_allowed():
            raise AiBridgeError("유료 호출이 꺼져 있어 AI 컷을 만들지 않았습니다.")
    generator = get_generator(adapter)
    result = generator.generate(
        image_path,
        output_path,
        duration_sec,
        aspect,
        DEFAULT_PROMPT,
        timeout_sec,
    )
    raw = Path(str(result.get("raw_path") or output_path))
    if raw.resolve() != Path(output_path).resolve() or adapter != "fake":
        normalize_ai_clip(raw, output_path, duration_sec, width, height)
        if raw != output_path and raw.is_file() and raw.suffix == ".mp4" and raw.name.endswith(".runway.mp4"):
            raw.unlink(missing_ok=True)
    elif adapter == "fake":
        # 가짜 영상도 최종 크기를 한 번 더 맞춥니다.
        if (width, height) != ((1080, 1920) if aspect == "9:16" else (1920, 1080)):
            tmp = Path(output_path).with_suffix(".norm.mp4")
            Path(output_path).replace(tmp)
            normalize_ai_clip(tmp, output_path, duration_sec, width, height)
            tmp.unlink(missing_ok=True)
    result["path"] = str(output_path)
    result["prompt"] = DEFAULT_PROMPT
    return result
