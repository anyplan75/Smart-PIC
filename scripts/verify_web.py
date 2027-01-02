"""
웹 화면 연동과 FCPXML, 9:16 출력을 짧게 확인합니다.
브라우저 확인은 따로 합니다.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.fcpxml_exporter import validate_fcpxml
from modules.presets import output_size

API = "http://127.0.0.1:43300"
PHOTOS = ROOT / "samples" / "generated" / "photos"
AUDIO = ROOT / "samples" / "generated" / "beat.wav"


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
    check.expect(output_size("9:16") == (1080, 1920), "9:16 출력 크기는 1080x1920이다")
    check.expect(output_size("16:9") == (1920, 1080), "16:9 출력 크기는 1920x1080이다")

    health = httpx.get(f"{API}/health", timeout=5.0)
    check.expect(health.status_code == 200, "서버가 켜져 있다")

    with (PHOTOS / "a_forest.jpg").open("rb") as photo_a, (PHOTOS / "b_lake.jpg").open("rb") as photo_b, AUDIO.open("rb") as audio:
        files = [
            ("photos", ("a_forest.jpg", photo_a, "image/jpeg")),
            ("photos", ("b_lake.jpg", photo_b, "image/jpeg")),
            ("audio", ("beat.wav", audio, "audio/wav")),
        ]
        created = httpx.post(
            f"{API}/ui/projects",
            data={"name": "화면시험", "preset": "따뜻한 필름", "aspect": "9:16"},
            files=files,
            timeout=120.0,
        )
    check.expect(created.status_code == 200, f"화면 프로젝트 생성 {created.status_code}")
    if created.status_code != 200:
        print("\n".join(check.lines))
        return 1
    project_id = created.json()["project_id"]
    preview = httpx.get(f"{API}/projects/{project_id}/preview", timeout=30.0)
    check.expect(preview.status_code == 200, "미리보기 자료를 받는다")
    body = preview.json()
    check.expect(len(body.get("waveform") or []) > 10, "음악 파형이 있다")
    check.expect(len(body.get("cuts") or []) >= 2, "사진별 길이 블록이 있다")

    started = httpx.post(f"{API}/projects/{project_id}/render", timeout=10.0)
    check.expect(started.status_code == 200, "영상 만들기를 시작한다")

    # 작업이 끝날 때까지 기다립니다.
    status = {}
    for _ in range(180):
        status = httpx.get(f"{API}/projects/{project_id}/job", timeout=5.0).json()
        if status.get("status") in {"done", "error", "cancelled"}:
            break
        import time

        time.sleep(1.0)
    check.expect(status.get("status") == "done", f"작업 상태 {status.get('status')} {status.get('message')}")

    project_dir = ROOT / "projects" / project_id
    final_path = project_dir / "output" / "final.mp4"
    xml_path = project_dir / "output" / "timeline.fcpxml"
    check.expect(final_path.is_file(), f"완성 영상 {final_path}")
    check.expect(xml_path.is_file(), f"FCPXML {xml_path}")

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(final_path),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    streams = (json.loads(probe.stdout or "{}").get("streams") or [{}])[0]
    check.expect(int(streams.get("width") or 0) == 1080, f"9:16 가로 {streams.get('width')}")
    check.expect(int(streams.get("height") or 0) == 1920, f"9:16 세로 {streams.get('height')}")

    xml_text = xml_path.read_text(encoding="utf-8")
    validation = validate_fcpxml(xml_text)
    check.expect(bool(validation.get("ok")), f"FCPXML 검사 {validation.get('errors')}")
    check.expect("file://" in xml_text, "미디어가 절대 경로이다")
    check.expect('version="1.10"' in xml_text, "FCPXML 1.10이다")

    print("\n".join(check.lines))
    print(f"\n합계: 통과 {check.ok} / 실패 {check.fail}")
    print(f"project: {project_dir.resolve()}")
    print(f"final: {final_path.resolve()}")
    print(f"fcpxml: {xml_path.resolve()}")
    return 0 if check.fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
