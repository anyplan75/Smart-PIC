"""
2.5D 컷을 실제로 만들고, 두 번째 실행에서 재사용하는지 확인합니다.
샘플 사진 1장으로도 끝까지 도는지 봅니다.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.depth_25d import lama_status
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


def _latest(prefix: str) -> Path:
    folders = sorted(
        [p for p in PROJECTS_DIR.iterdir() if p.is_dir() and p.name.startswith(prefix)],
        key=lambda p: p.name,
    )
    if not folders:
        raise FileNotFoundError(prefix)
    return folders[-1]


def _probe(path: Path) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,avg_frame_rate",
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


def main() -> int:
    check = Check()
    if not PHOTOS.is_dir() or not (SAMPLES / "beat.wav").is_file():
        made = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_samples.py")], cwd=str(ROOT))
        check.expect(made.returncode == 0, "샘플을 만든다")

    # 사진 1장만 써서 메모리 부담을 줄입니다.
    one_dir = SAMPLES / "one_photo"
    if one_dir.exists():
        shutil.rmtree(one_dir)
    one_dir.mkdir(parents=True)
    src = PHOTOS / "g_portrait.jpg"
    if not src.is_file():
        src = next(PHOTOS.glob("*.jpg"))
    shutil.copy2(src, one_dir / src.name)

    code = cli_main(
        ["run", "--name", "깊이시험", "--photos", str(one_dir), "--audio", str(SAMPLES / "beat.wav")]
    )
    check.expect(code == 0, "1장 프로젝트 생성")
    project_dir = _latest("깊이시험_")

    # LaMa 를 요청해도 앱이 죽지 않아야 합니다.
    code = cli_main(
        [
            "motion",
            "--project",
            project_dir.name,
            "--mode",
            "25d",
            "--depth-model",
            "small",
            "--inpaint",
            "lama",
            "--virtual-focus",
        ]
    )
    check.expect(code == 0, "2.5D motion CLI가 메모리 오류 없이 끝난다")

    data = load_project_json(project_dir)
    video = data.get("video") or {}
    depth = video.get("depth") or {}
    clips = list(video.get("motion_clips") or [])
    check.expect(video.get("cut_mode") == "25d", "project.json cut_mode가 25d이다")
    check.expect(depth.get("model_size") == "small", f"기본 모델은 소형이다 (실제 {depth.get('model_size')})")
    check.expect(len(clips) >= 1, "2.5D 컷이 1개 이상이다")
    lama_ok, lama_note = lama_status()
    check.expect(depth.get("lama_available") is lama_ok, "LaMa 사용 가능 여부가 기록된다")
    if not lama_ok:
        check.expect(
            any("OpenCV" in str(note) or "LaMa" in str(note) for note in (data.get("notes") or [])),
            "LaMa 실패 이유가 notes에 남는다",
        )
        if clips:
            check.expect(clips[0].get("inpaint") == "opencv", "LaMa 실패 시 OpenCV로 되돌린다")
    elif clips:
        check.expect(clips[0].get("inpaint") == "lama", "LaMa가 실제로 빈틈을 메운다")

    clip_path = project_dir / "clips" / str(clips[0]["file"]) if clips else project_dir / "clips" / "clip_000.mp4"
    check.expect(clip_path.is_file() and clip_path.stat().st_size > 1000, f"컷 파일: {clip_path}")
    probe = _probe(clip_path)
    streams = [s for s in (probe.get("streams") or []) if s.get("codec_type") == "video"]
    if streams:
        check.expect(str(streams[0].get("avg_frame_rate") or "").startswith("24"), "컷이 24fps이다")

    # 두 번째 실행: --mode 를 비워 project.json 의 25d 를 따르고, 컷을 재사용합니다.
    code = cli_main(["motion", "--project", project_dir.name, "--inpaint", "lama", "--virtual-focus"])
    check.expect(code == 0, "2.5D motion을 한 번 더 실행한다")
    data2 = load_project_json(project_dir)
    depth2 = (data2.get("video") or {}).get("depth") or {}
    clips2 = (data2.get("video") or {}).get("motion_clips") or []
    check.expect(int(depth2.get("reused") or 0) >= 1, f"두 번째 실행에서 컷을 재사용한다 (reused={depth2.get('reused')})")
    check.expect(int(depth2.get("processed") or 0) == 0, "두 번째 실행에서 새로 만든 컷이 없다")
    check.expect(all(item.get("reused") for item in clips2), "모든 컷에 reused 표시가 있다")

    # API로도 재사용 실행
    last_error = None
    for _ in range(20):
        try:
            health = httpx.get(f"{API}/health", timeout=1.0)
            if health.status_code == 200:
                break
        except Exception as exc:
            last_error = exc
            time.sleep(0.2)
    else:
        check.expect(False, f"API 서버에 연결하지 못했다: {last_error}")
        health = None

    if health is not None:
        response = httpx.post(
            f"{API}/projects/{project_dir.name}/motion",
            data={
                "mode": "25d",
                "preset": "따뜻한 필름",
                "fit": "crop",
                "inpaint": "lama",
                "virtual_focus": "true",
            },
            timeout=300.0,
        )
        check.expect(response.status_code == 200, f"POST motion 25d 상태 {response.status_code}")
        if response.status_code == 200:
            reused = ((response.json().get("video") or {}).get("depth") or {}).get("reused")
            check.expect(int(reused or 0) >= 1, f"API에서도 컷을 재사용한다 (reused={reused})")

    print("\n".join(check.lines))
    print(f"\n합계: 통과 {check.ok} / 실패 {check.fail}")
    print(f"clip: {clip_path.resolve()}")
    print(f"lama_available: {lama_ok}")
    print(f"lama_note: {lama_note}")
    out = SAMPLES / "verify_25d.json"
    out.write_text(
        json.dumps(
            {
                "passed": check.ok,
                "failed": check.fail,
                "clip": str(clip_path.resolve()),
                "model_size": depth.get("model_size"),
                "lama_available": lama_ok,
                "lines": check.lines,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0 if check.fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
