"""
1단계 샘플로 2단계 영상을 만들고, final.mp4와 체크포인트 건너뛰기를 확인합니다.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.presets import list_preset_names, load_presets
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


def _probe(path: Path) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,color_space,color_primaries,color_transfer",
            "-of",
            "json",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0:
        return {}
    return json.loads(result.stdout or "{}")


def _latest(prefix: str) -> Path:
    folders = sorted(
        [p for p in PROJECTS_DIR.iterdir() if p.is_dir() and p.name.startswith(prefix)],
        key=lambda p: p.name,
    )
    if not folders:
        raise FileNotFoundError(prefix)
    return folders[-1]


def verify_presets(check: Check) -> None:
    names = list_preset_names()
    check.expect(names == ["따뜻한 필름", "웅장한 회고", "차분한 다큐"] or set(names) == {"따뜻한 필름", "웅장한 회고", "차분한 다큐"}, f"프리셋 3종: {names}")
    data = load_presets()
    for name, preset in (data.get("presets") or {}).items():
        lut = ROOT / preset["lut"]
        check.expect(lut.is_file(), f"{name} LUT 파일이 있다: {lut}")
        check.expect(preset.get("aspect") in {"16:9", "21:9"}, f"{name} 화면 비율")
        check.expect("grain" in preset and "vignette" in preset and "transition" in preset, f"{name} 입자·비네팅·전환")


def verify_cli_video(check: Check) -> Path:
    if not PHOTOS.is_dir():
        cli_code = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_samples.py")], cwd=str(ROOT))
        check.expect(cli_code.returncode == 0, "샘플을 다시 만든다")

    code = cli_main(
        [
            "run",
            "--name",
            "영상시험",
            "--photos",
            str(PHOTOS),
            "--audio",
            str(SAMPLES / "beat.wav"),
        ]
    )
    check.expect(code == 0, "1단계 CLI run")
    project_dir = _latest("영상시험_")

    code = cli_main(
        ["video", "--project", project_dir.name, "--preset", "따뜻한 필름", "--fit", "blur_pillar"]
    )
    check.expect(code == 0, "2단계 CLI video")

    final_path = project_dir / "output" / "final.mp4"
    check.expect(final_path.is_file() and final_path.stat().st_size > 10000, f"final.mp4 생성: {final_path}")

    probe = _probe(final_path)
    streams = probe.get("streams") or []
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    check.expect(bool(video_streams), "final.mp4에 영상 트랙이 있다")
    check.expect(bool(audio_streams), "final.mp4에 소리 트랙이 있다")
    if video_streams:
        vs = video_streams[0]
        check.expect(int(vs.get("width") or 0) == 1920, f"가로 1920 (실제 {vs.get('width')})")
        check.expect(int(vs.get("height") or 0) == 1080, f"세로 1080 (실제 {vs.get('height')})")
        rate = str(vs.get("avg_frame_rate") or "")
        check.expect(rate.startswith("24"), f"24fps (실제 {rate})")
    duration = float((probe.get("format") or {}).get("duration") or 0)
    check.expect(20 <= duration <= 26, f"최종 길이가 음악과 비슷하다 ({duration:.2f}초)")
    loud = subprocess.run(
        ["ffmpeg", "-i", str(final_path), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    text = loud.stderr or ""
    start = text.rfind("{")
    end = text.rfind("}")
    input_i = None
    if start >= 0 and end > start:
        try:
            input_i = float(json.loads(text[start : end + 1]).get("input_i"))
        except (TypeError, ValueError, json.JSONDecodeError):
            input_i = None
    check.expect(input_i is not None and -16.0 <= input_i <= -12.0, f"최종 소리 크기가 -14 LUFS 근처이다 (실제 {input_i})")

    clips = list((project_dir / "clips").glob("clip_*.mp4"))
    graded = list((project_dir / "clips" / "graded").glob("clip_*.mp4"))
    check.expect(len(clips) >= 6, f"clips/ 조각 {len(clips)}개")
    check.expect(len(graded) == len(clips), "1차 색보정 컷 수가 같다")

    data = load_project_json(project_dir)
    video = data.get("video") or {}
    motions = {item.get("motion") for item in (video.get("motion_clips") or [])}
    cameras = {item.get("camera") or item.get("motion") for item in (video.get("motion_clips") or [])}
    families = set()
    for name in cameras:
        text = str(name or "")
        if text.startswith("dolly") or text in {"zoom_in", "zoom_out"}:
            families.add("dolly")
        elif text.startswith("truck") or text in {"ken_left", "ken_right"}:
            families.add("truck")
        elif text.startswith("crane"):
            families.add("crane")
        elif text in {"pan", "tilt", "arc"}:
            families.add(text)
    check.expect(len(families) >= 2, f"촬영 기법이 두 가지 이상이다: {cameras}")
    check.expect("dolly" in families or "pan" in families or "truck" in families, "돌리·팬·트럭 중 하나가 있다")
    portrait = next((item for item in (video.get("motion_clips") or []) if item.get("photo") == "007_g_portrait.jpg"), None)
    if portrait:
        check.expect(portrait.get("fit_mode") == "blur_pillar", "세로 사진에 Blur Pillar를 적용한다")

    # 체크포인트를 한 번 더 돌려 건너뛰는지 봅니다.
    code = cli_main(["grade", "--project", project_dir.name])
    check.expect(code == 0, "1차 색보정을 다시 실행한다")
    data2 = load_project_json(project_dir)
    pass1 = (data2.get("video") or {}).get("pass1") or {}
    check.expect(int(pass1.get("skipped") or 0) == len(graded), f"두 번째 1차에서 모두 건너뛴다 (skipped={pass1.get('skipped')})")
    check.expect(int(pass1.get("processed") or 0) == 0, "두 번째 1차에서 새로 처리한 컷이 없다")
    return project_dir


def _frame_at(video: Path, seconds: float, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{seconds:.2f}", "-i", str(video), "-frames:v", "1", str(dest)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return dest


def _dark_bar_heights(image_path: Path, threshold: float = 12.0) -> tuple[int, int, int, int]:
    arr = np.array(Image.open(image_path).convert("RGB"))
    height, width = arr.shape[:2]
    row_mean = arr.mean(axis=(1, 2))
    dark_top = 0
    for value in row_mean:
        if value < threshold:
            dark_top += 1
        else:
            break
    dark_bot = 0
    for value in row_mean[::-1]:
        if value < threshold:
            dark_bot += 1
        else:
            break
    return width, height, dark_top, dark_bot


def verify_219_letterbox(check: Check) -> Path:
    """21:9 프리셋으로 final.mp4를 만들고 위아래 영화 여백을 확인합니다."""
    code = cli_main(
        [
            "run",
            "--name",
            "이일구검증",
            "--photos",
            str(PHOTOS),
            "--audio",
            str(SAMPLES / "beat.wav"),
        ]
    )
    check.expect(code == 0, "21:9용 1단계 프로젝트 생성")
    project_dir = _latest("이일구검증_")
    code = cli_main(
        ["video", "--project", project_dir.name, "--preset", "웅장한 회고", "--fit", "blur_pillar"]
    )
    check.expect(code == 0, "21:9 프리셋 video 실행")
    final_path = project_dir / "output" / "final.mp4"
    assembled = project_dir / "output" / "assembled.mp4"
    check.expect(final_path.is_file(), f"21:9 final.mp4 생성: {final_path}")

    assembled_probe = _probe(assembled)
    assembled_streams = [s for s in (assembled_probe.get("streams") or []) if s.get("codec_type") == "video"]
    if assembled_streams:
        check.expect(int(assembled_streams[0].get("width") or 0) == 1920, "21:9 연결 영상 가로 1920")
        check.expect(int(assembled_streams[0].get("height") or 0) == 822, f"21:9 연결 영상 세로 822 (실제 {assembled_streams[0].get('height')})")

    probe = _probe(final_path)
    video_streams = [s for s in (probe.get("streams") or []) if s.get("codec_type") == "video"]
    check.expect(bool(video_streams), "21:9 final.mp4에 영상 트랙이 있다")
    if video_streams:
        check.expect(int(video_streams[0].get("width") or 0) == 1920, "21:9 최종 가로 1920")
        check.expect(int(video_streams[0].get("height") or 0) == 1080, "21:9 최종은 여백 포함 1080")

    frame = _frame_at(final_path, 8.0, SAMPLES / "frame_219.jpg")
    width, height, dark_top, dark_bot = _dark_bar_heights(frame)
    check.expect(width == 1920 and height == 1080, f"21:9 프레임 크기 {width}x{height}")
    # 1080-822=258, 위아래 약 129픽셀. 인코딩 오차를 조금 허용합니다.
    check.expect(110 <= dark_top <= 145, f"위쪽 영화 여백이 보인다 (dark_top={dark_top})")
    check.expect(110 <= dark_bot <= 145, f"아래쪽 영화 여백이 보인다 (dark_bot={dark_bot})")
    return project_dir


def verify_portrait_crop(check: Check) -> Path:
    """세로 사진을 피사체 중심 크롭으로 넣을 수 있는지 확인합니다."""
    code = cli_main(
        [
            "run",
            "--name",
            "크롭검증",
            "--photos",
            str(PHOTOS),
            "--audio",
            str(SAMPLES / "beat.wav"),
        ]
    )
    check.expect(code == 0, "크롭용 1단계 프로젝트 생성")
    project_dir = _latest("크롭검증_")
    code = cli_main(["video", "--project", project_dir.name, "--preset", "따뜻한 필름", "--fit", "crop"])
    check.expect(code == 0, "crop 모드 video 실행")
    data = load_project_json(project_dir)
    video = data.get("video") or {}
    check.expect(video.get("fit_mode") == "crop", "project.json fit_mode가 crop이다")
    portrait = next(
        (item for item in (video.get("motion_clips") or []) if item.get("photo") == "007_g_portrait.jpg"),
        None,
    )
    check.expect(portrait is not None and portrait.get("fit_mode") == "crop", "세로 사진 컷이 crop으로 기록된다")
    check.expect(portrait is not None and portrait.get("portrait") is True, "세로 사진으로 인식된다")

    frame = _frame_at(project_dir / "output" / "final.mp4", 22.2, SAMPLES / "frame_crop.jpg")
    arr = np.array(Image.open(frame).convert("RGB"))
    height, width = arr.shape[:2]
    left = float(arr[:, :40].mean())
    right = float(arr[:, -40:].mean())
    # 크롭이면 좌우에도 사진이 가득 찬다. 블러 기둥보다 가운데만 밝은 형태가 아니다.
    check.expect(width == 1920 and height == 1080, "크롭 최종 해상도 1920x1080")
    check.expect(left > 8 and right > 8, f"크롭 화면 좌우에도 사진이 있다 (left={left:.1f}, right={right:.1f})")
    return project_dir


def verify_api(check: Check, project_dir: Path) -> None:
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

    presets = httpx.get(f"{API}/presets", timeout=10.0)
    check.expect(presets.status_code == 200, "GET /presets")
    if presets.status_code == 200:
        names = presets.json().get("names") or []
        check.expect(len(names) == 3, "API 프리셋 3종")

    grade = httpx.post(f"{API}/projects/{project_dir.name}/grade", data={"preset": ""}, timeout=120.0)
    check.expect(grade.status_code == 200, f"POST grade 상태 {grade.status_code}")
    if grade.status_code == 200:
        skipped = ((grade.json().get("video") or {}).get("pass1") or {}).get("skipped")
        check.expect(int(skipped or 0) >= 1, f"API grade도 체크포인트로 건너뛴다 (skipped={skipped})")

    status = httpx.get(f"{API}/projects/{project_dir.name}", timeout=10.0)
    check.expect(status.status_code == 200, "GET project after video")
    if status.status_code == 200:
        check.expect((status.json().get("video") or {}).get("final_mp4") == "output/final.mp4", "project.json에 final.mp4 경로")


def main() -> int:
    check = Check()
    verify_presets(check)
    project_dir = verify_cli_video(check)
    project_219 = verify_219_letterbox(check)
    verify_portrait_crop(check)
    verify_api(check, project_dir)
    print("\n".join(check.lines))
    print(f"\n합계: 통과 {check.ok} / 실패 {check.fail}")
    print(f"final.mp4: {project_dir / 'output' / 'final.mp4'}")
    print(f"21:9 final.mp4: {project_219 / 'output' / 'final.mp4'}")
    out = ROOT / "samples" / "generated" / "verify_phase2.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "passed": check.ok,
                "failed": check.fail,
                "lines": check.lines,
                "final": str(project_dir / "output" / "final.mp4"),
                "final_219": str(project_219 / "output" / "final.mp4"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0 if check.fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
