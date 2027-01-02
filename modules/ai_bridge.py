"""
사진 한 장을 짧은 영상으로 바꾸는 AI 연결 모듈.

공통 입구는 BaseVideoGenerator 입니다.
나중에 Kling, Veo 같은 다른 서비스를 같은 자리에 붙일 수 있습니다.
지금은 Runway 한 곳만 실제로 구현합니다.

열쇠는 코드에 넣지 않습니다. 제미나이·Veo 열쇠는 ~/Dev/.pass 를 먼저 읽고,
없으면 앱 설정의 secrets/gemini.secret 을 씁니다.
Runway 열쇠는 secrets/.env 또는 루트 .env 의 RUNWAY_API_KEY 만 읽습니다.
열쇠가 없으면 호출하지 않습니다.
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

from modules.config import gemini_key_present, load_gemini_key
from server.project_store import ROOT_DIR

# 비밀 값이 있으면 비밀 파일에서만 읽습니다. 코드에는 넣지 않습니다.
load_dotenv(ROOT_DIR / "secrets" / ".env")
load_dotenv(ROOT_DIR / ".env")
load_gemini_key()

# 원본 사진의 얼굴·글자·구도를 바꾸지 않는 절제된 움직임만 요청합니다.
DEFAULT_PROMPT = (
    "Keep the original photograph and subject unchanged. "
    "Add only very subtle, restrained cinematic motion. "
    "Do not change faces, objects, text, colors, or composition. "
    "No morphing, no new objects, no camera shake."
)

RUNWAY_API_BASE = "https://api.dev.runwayml.com"
RUNWAY_VERSION = "2024-11-06"
RUNWAY_MODEL = "gen4_turbo"
# 공식 안내: gen4_turbo 는 1초당 5크레딧, 1크레딧은 0.01달러.
RUNWAY_USD_PER_SEC = 0.05
# Veo 3.1 Fast, 소리 없는 1080p 영상. 공식 안내 1초당 0.10달러.
VEO_MODEL = "veo-3.1-fast-generate-001"
VEO_USD_PER_SEC = 0.10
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


def veo_seconds(duration_sec: float) -> int:
    """Veo 3.1 은 4초, 6초, 8초만 받습니다."""
    value = float(duration_sec) or 4.0
    if value <= 4:
        return 4
    if value <= 6:
        return 6
    return 8


def estimate_clip_cost(duration_sec: float) -> dict[str, Any]:
    """컷 하나의 예상 비용을 달러와 원화로 계산합니다."""
    if adapter_name() == "veo":
        seconds = veo_seconds(duration_sec)
        rate = VEO_USD_PER_SEC
    else:
        seconds = billed_seconds(duration_sec)
        rate = RUNWAY_USD_PER_SEC
    usd = round(seconds * rate, 4)
    krw = int(round(usd * usd_krw_rate()))
    return {
        "seconds": seconds,
        "usd": usd,
        "krw": krw,
        "usd_per_sec": rate,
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
        duration = float(card.get("duration") or cut.get("duration") or 3.0)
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
        "service": "veo" if adapter_name() == "veo" else "runway",
        "model": VEO_MODEL if adapter_name() == "veo" else RUNWAY_MODEL,
    }


def runway_key_present() -> bool:
    """열쇠가 있는지만 확인합니다. 값은 돌려주지 않습니다."""
    return bool((os.getenv("RUNWAY_API_KEY") or "").strip())


def adapter_name() -> str:
    """지금 쓸 연결 이름. 검증 때는 fake 를 씁니다."""
    return (os.getenv("SMARTPIC_AI_ADAPTER") or "veo").strip().lower() or "veo"


def fake_mode() -> str:
    return (os.getenv("SMARTPIC_AI_FAKE_MODE") or "ok").strip().lower() or "ok"


def paid_calls_allowed() -> bool:
    """유료 호출은 따로 켜야만 합니다. 기본값은 꺼짐입니다."""
    return (os.getenv("SMARTPIC_AI_ALLOW_PAID") or "").strip() in {"1", "true", "yes", "on"}


def service_key_present() -> bool:
    """지금 연결에 필요한 열쇠가 있는지만 봅니다. 값은 돌려주지 않습니다."""
    if adapter_name() == "runway":
        return runway_key_present()
    if adapter_name() == "fake":
        return True
    load_gemini_key()
    return gemini_key_present()


def ai_status() -> dict[str, Any]:
    """화면에 보여 줄 AI 연결 상태. 열쇠 값은 넣지 않습니다."""
    adapter = adapter_name()
    key_ok = service_key_present()
    if adapter == "fake":
        note = "검증용 가짜 연결입니다. 유료 호출을 하지 않습니다."
        ready = True
    elif not key_ok:
        note = "AI 열쇠가 없어 AI 컷은 2.5D로 바꿉니다."
        ready = False
    elif not paid_calls_allowed():
        note = "유료 호출이 꺼져 있어 AI 컷은 2.5D로 바꿉니다."
        ready = False
    elif adapter == "veo":
        note = "Veo로 AI 컷을 만들 수 있습니다."
        ready = True
    else:
        note = "Runway로 AI 컷을 만들 수 있습니다."
        ready = True
    return {
        "adapter": adapter,
        "service": adapter if adapter in {"veo", "runway", "fake"} else "veo",
        "key_present": key_ok,
        "paid_allowed": paid_calls_allowed(),
        "ready": ready,
        "note": note,
        "prompt": DEFAULT_PROMPT,
        "default_budget_krw": DEFAULT_BUDGET_KRW,
        "model": VEO_MODEL if adapter == "veo" else RUNWAY_MODEL,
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
    """Google Veo 사진→영상 연결. 제미나이 열쇠가 있을 때만 부릅니다."""

    name = "veo"

    def generate(
        self,
        image_path: Path,
        output_path: Path,
        duration_sec: float,
        aspect: str,
        prompt: str = DEFAULT_PROMPT,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        load_gemini_key()
        if not gemini_key_present():
            raise AiBridgeError("제미나이 열쇠가 없습니다.")
        try:
            from google import genai  # noqa: F401
        except ImportError as exc:
            raise AiBridgeError("제미나이 연결 모듈이 없습니다.") from exc
        if not paid_calls_allowed():
            raise AiBridgeError("유료 호출이 꺼져 있습니다.")

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
        image = types.Image.from_file(location=str(image_path))
        started = time.time()
        try:
            operation = client.models.generate_videos(
                model=VEO_MODEL,
                prompt=prompt or DEFAULT_PROMPT,
                image=image,
                config=types.GenerateVideosConfig(
                    aspect_ratio="9:16" if str(aspect) == "9:16" else "16:9",
                    duration_seconds=veo_seconds(duration_sec),
                    number_of_videos=1,
                    generate_audio=False,
                ),
            )
            while not operation.done:
                if time.time() - started > float(timeout_sec):
                    raise AiTimeoutError("Veo 응답이 제한 시간을 넘겼습니다.")
                time.sleep(5.0)
                operation = client.operations.get(operation)
        except AiTimeoutError:
            raise
        except Exception as exc:
            raise AiBridgeError("Veo 영상 만들기가 실패했습니다.") from exc

        videos = list(getattr(getattr(operation, "response", None), "generated_videos", None) or [])
        if not videos:
            videos = list(getattr(getattr(operation, "result", None), "generated_videos", None) or [])
        if not videos:
            raise AiBridgeError("Veo 영상을 받지 못했습니다.")
        raw_path = Path(output_path).with_suffix(".veo.mp4")
        video = getattr(videos[0], "video", videos[0])
        try:
            client.files.download(file=video, destination=str(raw_path))
        except Exception as exc:
            raise AiBridgeError("Veo 영상을 저장하지 못했습니다.") from exc
        if not raw_path.is_file() or raw_path.stat().st_size <= 0:
            raise AiBridgeError("Veo 영상 파일이 비어 있습니다.")
        return {
            "ok": True,
            "service": self.name,
            "model": VEO_MODEL,
            "raw_path": str(raw_path),
        }


def get_generator(name: str | None = None) -> BaseVideoGenerator:
    """이름에 맞는 생성기를 고릅니다."""
    chosen = (name or adapter_name()).strip().lower()
    if chosen == "fake":
        return FakeVideoGenerator()
    if chosen == "kling":
        return KlingVideoGenerator()
    if chosen == "runway":
        return RunwayVideoGenerator()
    return VeoVideoGenerator()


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
        if adapter == "runway" and not runway_key_present():
            raise AiBridgeError("Runway 열쇠가 없어 AI 컷을 만들지 못했습니다.")
        if adapter != "runway":
            load_gemini_key()
            if not gemini_key_present():
                raise AiBridgeError("제미나이 열쇠가 없어 AI 컷을 만들지 못했습니다.")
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
        if raw != output_path and raw.is_file() and raw.suffix == ".mp4" and (
            raw.name.endswith(".runway.mp4") or raw.name.endswith(".veo.mp4")
        ):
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
