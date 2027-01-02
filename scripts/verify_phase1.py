"""
CLI와 FastAPI로 1단계 기능을 실제로 검증합니다.
결과는 화면에 요약해서 보여 줍니다.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.preprocessor import read_datetime_original
from server.cli import main as cli_main
from server.project_store import PROJECTS_DIR, load_project_json

SAMPLES = ROOT / "samples" / "generated"
PHOTOS = SAMPLES / "photos"
API = "http://127.0.0.1:43300"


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


def _latest_project(prefix: str) -> Path:
    folders = sorted(
        [p for p in PROJECTS_DIR.iterdir() if p.is_dir() and p.name.startswith(prefix)],
        key=lambda p: p.name,
    )
    if not folders:
        raise FileNotFoundError(prefix)
    return folders[-1]


def verify_cli(check: Check) -> Path:
    # 이름을 비워 기본 이름이 쓰이는지 봅니다.
    code = cli_main(
        [
            "run",
            "--name",
            "",
            "--photos",
            str(PHOTOS),
            "--audio",
            str(SAMPLES / "beat.wav"),
        ]
    )
    check.expect(code == 0, "CLI run 이 성공한다")

    # 기본 이름은 정렬 전 첫 사진이 아니라, 복사된 사진 중 파일명 첫 항목 기준.
    # create_project 는 전달된 목록의 첫 파일을 쓰므로 collect_images 정렬(파일명)을 따릅니다.
    project_dir = _latest_project("a_forest_")
    check.expect(project_dir.is_dir(), f"기본 이름 프로젝트 폴더가 있다: {project_dir.name}")
    check.expect("제목없음" not in project_dir.name, "폴더 이름에 제목없음을 쓰지 않는다")

    for sub in ("raw", "preprocessed", "clips", "output"):
        check.expect((project_dir / sub).is_dir(), f"{sub}/ 폴더가 있다")
    check.expect((project_dir / "project.json").is_file(), "project.json 이 있다")

    data = load_project_json(project_dir)
    photos = data.get("photos") or []
    check.expect(len(photos) >= 6, f"전처리된 사진이 6장 이상이다 ({len(photos)})")

    dated = [p for p in photos if p.get("datetime_original")]
    undated = [p for p in photos if not p.get("datetime_original")]
    times = [p["datetime_original"] for p in dated]
    check.expect(times == sorted(times), "DateTimeOriginal 순으로 정렬된다")
    if undated:
        check.expect(
            photos.index(undated[0]) >= len(dated),
            "촬영 시각이 없는 사진은 뒤에 온다",
        )

    # 정렬 확인: a_forest 가 10:00:01 이라 첫 장이어야 합니다.
    if photos:
        check.expect(
            photos[0]["raw_name"] == "a_forest.jpg",
            f"첫 사진이 촬영 시각이 가장 빠른 a_forest.jpg 이다 (실제 {photos[0]['raw_name']})",
        )

    huge = next((p for p in photos if p["raw_name"] == "e_huge.jpg"), None)
    if huge:
        check.expect(max(huge["width"], huge["height"]) <= 2560, "큰 사진의 긴 변이 2560 이하이다")
        check.expect(huge.get("resized") is True, "큰 사진은 리사이즈되었다고 기록된다")

    rotated = next((p for p in photos if p["raw_name"] == "f_rotated.jpg"), None)
    if rotated:
        check.expect(
            rotated["width"] > rotated["height"],
            f"회전 EXIF 사진이 정방향(가로)으로 저장된다 ({rotated['width']}x{rotated['height']})",
        )
        pre = project_dir / "preprocessed" / rotated["preprocessed_name"]
        with Image.open(pre) as image:
            check.expect(image.size[0] > image.size[1], "전처리 파일도 가로가 더 길다")

    for photo in photos:
        check.expect("focus_x" in photo and "focus_y" in photo, f"{photo['raw_name']} 초점이 기록된다")
        check.expect(0 <= photo["focus_x"] <= 1 and 0 <= photo["focus_y"] <= 1, "초점 좌표가 0~1이다")

    focus_info = data.get("focus_detection") or {}
    check.expect("face_detector_available" in focus_info, "얼굴 검출 가능 여부가 기록된다")
    if not focus_info.get("face_detector_available"):
        check.expect(
            any("주요 피사체" in note for note in (data.get("notes") or [])),
            "얼굴 검출 대체 사실이 notes에 남는다",
        )

    audio = data.get("audio") or {}
    check.expect(audio.get("ok") is True, "오디오 분석이 성공한다")
    check.expect(20 <= float(audio.get("duration_sec") or 0) <= 26, "음악 길이가 약 24초이다")
    check.expect(float(audio.get("bpm") or 0) > 0, "BPM이 기록된다")
    check.expect(len(audio.get("downbeats_sec") or []) >= 4, "강한 마디 시점이 여러 개 있다")
    check.expect(len(audio.get("energy_curve") or []) >= 10, "에너지 곡선이 있다")
    cuts = audio.get("cuts") or []
    check.expect(len(cuts) == len(photos), "사진 수와 컷 수가 같다")
    if cuts:
        check.expect(abs(cuts[0]["start"] - 0) < 0.05, "첫 컷은 0초에서 시작한다")
        check.expect(
            abs(cuts[-1]["end"] - float(audio["duration_sec"])) < 0.15,
            "마지막 컷이 음악 끝과 맞다",
        )
        durations = [c["duration"] for c in cuts]
        constraints = audio.get("timing_constraints") or {}
        if constraints.get("feasible"):
            check.expect(
                all(2.4 <= d <= 6.2 for d in durations),
                f"가능한 경우 컷 길이가 2.5~6초 근처이다: {durations}",
            )
        sections = {c["section"] for c in cuts}
        check.expect("intro" in sections and "climax" in sections, "도입과 절정 구간이 나뉜다")

    check.expect((project_dir / "output" / "timeline.json").is_file(), "output/timeline.json 이 있다")
    return project_dir


def verify_infeasible(check: Check) -> None:
    code = cli_main(
        [
            "run",
            "--name",
            "제약확인",
            "--photos",
            str(PHOTOS),
            "--audio",
            str(SAMPLES / "short.wav"),
        ]
    )
    check.expect(code == 0, "사진이 많고 음악이 짧아도 CLI가 죽지 않는다")
    project_dir = _latest_project("제약확인_")
    data = load_project_json(project_dir)
    constraints = (data.get("audio") or {}).get("timing_constraints") or {}
    check.expect(constraints.get("feasible") is False, "지킬 수 없는 제약을 feasible=false로 기록한다")
    check.expect(bool(constraints.get("reason")), "지킬 수 없는 이유를 기록한다")
    check.expect(bool(data.get("notes")), "안내 notes에 이유가 남는다")


def verify_api(check: Check) -> None:
    # 서버가 켜질 때까지 잠시 기다립니다.
    last_error = None
    for _ in range(30):
        try:
            response = httpx.get(f"{API}/health", timeout=1.0)
            if response.status_code == 200:
                break
        except Exception as exc:
            last_error = exc
            time.sleep(0.2)
    else:
        check.expect(False, f"API 서버에 연결하지 못했다: {last_error}")
        return

    health = httpx.get(f"{API}/health", timeout=5.0)
    check.expect(health.status_code == 200 and health.json().get("status") == "ok", "GET /health")

    photo_files = sorted(PHOTOS.glob("*.jpg"))
    files = [("photos", (path.name, path.read_bytes(), "image/jpeg")) for path in photo_files]
    files.append(("audio", ("beat.wav", (SAMPLES / "beat.wav").read_bytes(), "audio/wav")))
    response = httpx.post(
        f"{API}/pipeline",
        data={"name": "API시험"},
        files=files,
        timeout=60.0,
    )
    check.expect(response.status_code == 200, f"POST /pipeline 상태코드 {response.status_code}")
    payload = response.json() if response.status_code == 200 else {}
    check.expect(payload.get("status") == "analyzed", "API 파이프라인이 analyzed 상태이다")
    check.expect(payload.get("name") == "API시험", "API로 준 이름이 저장된다")
    project_id = payload.get("project_id")
    if project_id:
        got = httpx.get(f"{API}/projects/{project_id}", timeout=10.0)
        check.expect(got.status_code == 200, "GET /projects/{id}")
        pre = httpx.post(f"{API}/projects/{project_id}/preprocess", timeout=60.0)
        check.expect(pre.status_code == 200, "POST preprocess")
        ana = httpx.post(f"{API}/projects/{project_id}/analyze", timeout=60.0)
        check.expect(ana.status_code == 200, "POST analyze")

    # 빈 이름 API
    files2 = [("photos", (photo_files[0].name, photo_files[0].read_bytes(), "image/jpeg"))]
    files2.append(("audio", ("beat.wav", (SAMPLES / "beat.wav").read_bytes(), "audio/wav")))
    empty = httpx.post(f"{API}/projects", data={"name": ""}, files=files2, timeout=30.0)
    check.expect(empty.status_code == 200, "빈 이름으로 프로젝트 생성")
    if empty.status_code == 200:
        created = empty.json()
        pid = created.get("project_id", "")
        check.expect("제목없음" not in pid, "API 빈 이름에도 제목없음을 쓰지 않는다")
        check.expect(pid.startswith("a_forest_") or pid.startswith("SmartPIC_"), f"기본 이름 사용: {pid}")


def main() -> int:
    check = Check()
    if not PHOTOS.is_dir() or not (SAMPLES / "beat.wav").is_file():
        print("샘플이 없습니다. 먼저 scripts/make_samples.py 를 실행하세요.")
        return 1

    # 샘플 EXIF가 실제로 읽히는지 먼저 확인
    forest = PHOTOS / "a_forest.jpg"
    check.expect(
        read_datetime_original(forest) == "2026:12:30 10:00:01",
        f"샘플 EXIF DateTimeOriginal 읽기: {read_datetime_original(forest)}",
    )

    verify_cli(check)
    verify_infeasible(check)
    verify_api(check)

    print("\n".join(check.lines))
    print(f"\n합계: 통과 {check.ok} / 실패 {check.fail}")
    summary = {"passed": check.ok, "failed": check.fail, "lines": check.lines}
    out = ROOT / "samples" / "generated" / "verify_result.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if check.fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
