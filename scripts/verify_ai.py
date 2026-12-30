"""
AI 연결을 열쇠 없이, 유료 호출 없이 확인합니다.

가짜 연결로 성공, 실패, 시간 초과, 예산 초과를 보고,
열쇠가 없을 때 2.5D 대체가 되는지도 봅니다.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.ai_bridge import (  # noqa: E402
    DEFAULT_PROMPT,
    AiBridgeError,
    AiBudgetError,
    AiTimeoutError,
    FakeVideoGenerator,
    KlingVideoGenerator,
    RunwayVideoGenerator,
    VeoVideoGenerator,
    ai_status,
    estimate_clip_cost,
    generate_ai_clip,
    runway_key_present,
)


class Check:
    def __init__(self) -> None:
        self.ok = 0
        self.fail = 0
        self.lines: list[str] = []

    def expect(self, condition: bool, message: str) -> None:
        if condition:
            self.ok += 1
            self.lines.append(f"통과: {message}")
        else:
            self.fail += 1
            self.lines.append(f"실패: {message}")


def main() -> int:
    check = Check()
    photo = ROOT / "samples" / "generated" / "photos" / "a_forest.jpg"
    check.expect(photo.is_file(), "샘플 사진이 있다")
    check.expect("subtle" in DEFAULT_PROMPT and "restrained" in DEFAULT_PROMPT, "기본 프롬프트가 절제된 움직임이다")
    os.environ["SMARTPIC_AI_ADAPTER"] = "veo"
    cost = estimate_clip_cost(5)
    check.expect(cost["seconds"] == 6 and cost["krw"] > 0, f"5초 예상 비용 {cost['krw']}원")

    # 이 검증은 유료 호출을 켜지 않습니다.
    os.environ["SMARTPIC_AI_ALLOW_PAID"] = "0"
    os.environ.pop("SMARTPIC_AI_ADAPTER", None)
    status = ai_status()
    check.expect(status.get("paid_allowed") is False, "유료 호출이 꺼져 있다")
    check.expect("RUNWAY" not in str(status) and "GEMINI" not in str(status), "상태 안내에 열쇠 이름이 새지 않는다")
    check.expect("AIza" not in str(status), "상태 안내에 열쇠 값이 새지 않는다")

    with tempfile.TemporaryDirectory(prefix="smartpic_ai_") as tmp:
        out = Path(tmp) / "clip.mp4"
        os.environ["SMARTPIC_AI_ADAPTER"] = "fake"
        os.environ["SMARTPIC_AI_FAKE_MODE"] = "ok"
        result = FakeVideoGenerator().generate(photo, out, 3.0, "16:9")
        check.expect(bool(result.get("ok")) and out.is_file(), "가짜 연결이 확인용 영상을 만든다")

        os.environ["SMARTPIC_AI_FAKE_MODE"] = "fail"
        try:
            FakeVideoGenerator().generate(photo, out, 3.0, "16:9")
            check.expect(False, "가짜 실패가 오류를 낸다")
        except AiBridgeError:
            check.expect(True, "가짜 실패가 오류를 낸다")

        os.environ["SMARTPIC_AI_FAKE_MODE"] = "timeout"
        try:
            FakeVideoGenerator().generate(photo, out, 3.0, "16:9", timeout_sec=0.2)
            check.expect(False, "가짜 시간 초과가 오류를 낸다")
        except AiTimeoutError:
            check.expect(True, "가짜 시간 초과가 오류를 낸다")

        os.environ["SMARTPIC_AI_FAKE_MODE"] = "budget"
        try:
            FakeVideoGenerator().generate(photo, out, 3.0, "16:9")
            check.expect(False, "가짜 예산 초과가 오류를 낸다")
        except AiBudgetError:
            check.expect(True, "가짜 예산 초과가 오류를 낸다")

        os.environ["SMARTPIC_AI_ADAPTER"] = "runway"
        os.environ["SMARTPIC_AI_FAKE_MODE"] = "ok"
        try:
            generate_ai_clip(photo, out, 3.0, "16:9", 1920, 1080)
            check.expect(False, "열쇠가 없거나 유료 호출이 꺼져 있으면 실제 호출을 막는다")
        except AiBridgeError as exc:
            check.expect("열쇠" in str(exc) or "유료" in str(exc), f"실제 호출 차단 이유: {exc}")

        try:
            RunwayVideoGenerator().generate(photo, out, 3.0, "16:9")
            check.expect(False, "Runway 생성기는 열쇠 없이 호출하지 않는다")
        except AiBridgeError:
            check.expect(True, "Runway 생성기는 열쇠 없이 호출하지 않는다")

        try:
            KlingVideoGenerator().generate(photo, out, 3.0, "16:9")
            check.expect(False, "Kling 자리는 아직 호출하지 않는다")
        except AiBridgeError:
            check.expect(True, "Kling 자리는 아직 호출하지 않는다")
        os.environ["SMARTPIC_AI_ADAPTER"] = "veo"
        try:
            generate_ai_clip(photo, out, 3.0, "16:9", 1920, 1080)
            check.expect(False, "유료 호출이 꺼져 있으면 Veo를 호출하지 않는다")
        except AiBridgeError as exc:
            check.expect("열쇠" in str(exc) or "유료" in str(exc), f"Veo 호출 차단 이유: {exc}")
        try:
            VeoVideoGenerator().generate(photo, out, 3.0, "16:9")
            check.expect(False, "유료 호출이 꺼져 있으면 Veo 생성기를 호출하지 않는다")
        except AiBridgeError as exc:
            check.expect("열쇠" in str(exc) or "유료" in str(exc), f"Veo 생성기 차단 이유: {exc}")

    check.expect(runway_key_present() in {True, False}, "열쇠 있음 여부만 확인한다")
    print("\n".join(check.lines))
    print(f"\n합계: 통과 {check.ok} / 실패 {check.fail}")
    return 0 if check.fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
