"""
명령줄에서 Smart-PIC 기능을 시험하는 입구입니다.

예시:
  python -m server.cli create --photos samples/generated/photos --audio samples/generated/beat.wav
  python -m server.cli preprocess --project 프로젝트폴더이름
  python -m server.cli analyze --project 프로젝트폴더이름
  python -m server.cli run --name 여행 --photos 사진폴더 --audio 음악.wav
  python -m server.cli video --project 프로젝트폴더이름 --preset "따뜻한 필름" --fit crop
  python -m server.cli motion --project 프로젝트폴더이름 --mode 25d --inpaint opencv
  python -m server.cli grade --project 프로젝트폴더이름
  python -m server.cli status --project 프로젝트폴더이름
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 저장소 루트를 모듈 검색 경로에 넣습니다.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.presets import list_preset_names
from server.pipeline import (
    run_analyze,
    run_assemble,
    run_full_pipeline,
    run_grade,
    run_motion,
    run_preprocess,
    run_video,
)
from server.project_store import (
    collect_images,
    create_project,
    list_projects,
    resolve_project,
)


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_create(args: argparse.Namespace) -> int:
    photos = collect_images(Path(args.photos)) if args.photos else []
    audio = Path(args.audio) if args.audio else None
    project_dir = create_project(args.name, photos, audio)
    print(f"프로젝트를 만들었습니다: {project_dir}")
    return 0


def cmd_preprocess(args: argparse.Namespace) -> int:
    project_dir = resolve_project(args.project)
    data = run_preprocess(project_dir)
    print(f"전처리가 끝났습니다: {project_dir}")
    _print_json(
        {
            "status": data.get("status"),
            "photo_count": len(data.get("photos") or []),
            "focus_detection": data.get("focus_detection"),
            "photos": data.get("photos"),
        }
    )
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    project_dir = resolve_project(args.project)
    data = run_analyze(project_dir)
    audio = data.get("audio") or {}
    print(f"음악 분석이 끝났습니다: {project_dir}")
    _print_json(
        {
            "status": data.get("status"),
            "bpm": audio.get("bpm"),
            "duration_sec": audio.get("duration_sec"),
            "downbeats_sec": audio.get("downbeats_sec"),
            "timing_constraints": audio.get("timing_constraints"),
            "cuts": audio.get("cuts"),
        }
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    photos = collect_images(Path(args.photos)) if args.photos else []
    audio = Path(args.audio) if args.audio else None
    data = run_full_pipeline(args.name, photos, audio)
    print(f"전체 실행이 끝났습니다: {data.get('project_dir')}")
    _print_json(
        {
            "project_id": data.get("project_id"),
            "name": data.get("name"),
            "status": data.get("status"),
            "photo_count": len(data.get("photos") or []),
            "focus_detection": data.get("focus_detection"),
            "bpm": (data.get("audio") or {}).get("bpm"),
            "duration_sec": (data.get("audio") or {}).get("duration_sec"),
            "timing_constraints": (data.get("audio") or {}).get("timing_constraints"),
            "cuts": (data.get("audio") or {}).get("cuts"),
            "notes": data.get("notes"),
        }
    )
    return 0


def cmd_motion(args: argparse.Namespace) -> int:
    project_dir = resolve_project(args.project)
    data = run_motion(
        project_dir,
        preset_name=args.preset,
        fit_mode=args.fit,
        cut_mode=args.mode,
        depth_model=args.depth_model,
        inpaint_mode=args.inpaint,
        virtual_focus=args.virtual_focus,
        reuse=not args.no_reuse,
    )
    video = data.get("video") or {}
    print(f"움직임 컷을 만들었습니다: {project_dir}")
    _print_json(
        {
            "status": data.get("status"),
            "cut_mode": video.get("cut_mode"),
            "depth": video.get("depth"),
            "clips": video.get("motion_clips"),
            "notes": data.get("notes"),
        }
    )
    return 0


def cmd_grade(args: argparse.Namespace) -> int:
    project_dir = resolve_project(args.project)
    data = run_grade(project_dir, preset_name=args.preset or None)
    pass1 = (data.get("video") or {}).get("pass1") or {}
    print(f"1차 색보정이 끝났습니다: {project_dir}")
    _print_json(
        {
            "status": data.get("status"),
            "processed": pass1.get("processed"),
            "skipped": pass1.get("skipped"),
            "done": pass1.get("done"),
        }
    )
    return 0


def cmd_assemble(args: argparse.Namespace) -> int:
    project_dir = resolve_project(args.project)
    data = run_assemble(project_dir, preset_name=args.preset or None)
    print(f"2차 연결과 최종 영상이 끝났습니다: {project_dir / 'output' / 'final.mp4'}")
    _print_json((data.get("video") or {}).get("pass2"))
    return 0


def cmd_video(args: argparse.Namespace) -> int:
    project_dir = resolve_project(args.project)
    data = run_video(
        project_dir,
        preset_name=args.preset,
        fit_mode=args.fit,
        cut_mode=args.mode,
        depth_model=args.depth_model,
        inpaint_mode=args.inpaint,
        virtual_focus=args.virtual_focus,
    )
    final_path = project_dir / "output" / "final.mp4"
    print(f"최종 영상을 만들었습니다: {final_path}")
    _print_json(
        {
            "status": data.get("status"),
            "preset": (data.get("video") or {}).get("preset"),
            "fit_mode": (data.get("video") or {}).get("fit_mode"),
            "cut_mode": (data.get("video") or {}).get("cut_mode"),
            "depth": (data.get("video") or {}).get("depth"),
            "pass1": (data.get("video") or {}).get("pass1"),
            "pass2": (data.get("video") or {}).get("pass2"),
            "final_mp4": str(final_path),
        }
    )
    return 0


def cmd_presets(args: argparse.Namespace) -> int:
    _print_json({"presets": list_preset_names()})
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    if args.project:
        project_dir = resolve_project(args.project)
        from server.project_store import load_project_json

        _print_json(load_project_json(project_dir))
        return 0
    _print_json(list_projects())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Smart-PIC: 프로젝트 생성, 전처리, 음악 분석, 영상 만들기"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="프로젝트 폴더만 만듭니다")
    create.add_argument("--name", default="", help="프로젝트 이름. 비우면 사진 파일명 또는 SmartPIC")
    create.add_argument("--photos", required=True, help="원본 사진이 들어 있는 폴더")
    create.add_argument("--audio", default="", help="음악 파일 경로")
    create.set_defaults(func=cmd_create)

    pre = sub.add_parser("preprocess", help="사진을 전처리합니다")
    pre.add_argument("--project", required=True, help="projects/ 안의 폴더 이름")
    pre.set_defaults(func=cmd_preprocess)

    analyze = sub.add_parser("analyze", help="음악을 분석하고 컷 길이를 나눕니다")
    analyze.add_argument("--project", required=True, help="projects/ 안의 폴더 이름")
    analyze.set_defaults(func=cmd_analyze)

    run = sub.add_parser("run", help="만들기부터 분석까지 한 번에 실행합니다")
    run.add_argument("--name", default="", help="프로젝트 이름. 비우면 사진 파일명 또는 SmartPIC")
    run.add_argument("--photos", required=True, help="원본 사진이 들어 있는 폴더")
    run.add_argument("--audio", required=True, help="음악 파일 경로")
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", help="프로젝트 상태를 봅니다")
    status.add_argument("--project", default="", help="비우면 전체 목록")
    status.set_defaults(func=cmd_status)

    motion = sub.add_parser("motion", help="사진으로 24fps 움직임 컷을 만듭니다")
    motion.add_argument("--project", required=True, help="projects/ 안의 폴더 이름")
    motion.add_argument("--preset", default="따뜻한 필름", help="프리셋 이름")
    motion.add_argument("--fit", default="crop", choices=["crop", "blur_pillar"], help="세로 사진 넣는 방법")
    motion.add_argument("--mode", default="", choices=["", "2d", "25d"], help="비우면 project.json 컷 모드. 처음은 2d")
    motion.add_argument("--depth-model", default="small", choices=["small", "medium"], help="깊이 모델 크기")
    motion.add_argument("--inpaint", default="opencv", choices=["opencv", "lama"], help="빈틈 메우기")
    motion.add_argument("--virtual-focus", action="store_true", help="깊이 기반 배경 흐림")
    motion.add_argument("--no-reuse", action="store_true", help="이미 만든 컷도 다시 만듦")
    motion.set_defaults(func=cmd_motion)

    grade = sub.add_parser("grade", help="1차 색보정. 이미 끝난 컷은 건너뜁니다")
    grade.add_argument("--project", required=True, help="projects/ 안의 폴더 이름")
    grade.add_argument("--preset", default="", help="비우면 project.json 프리셋")
    grade.set_defaults(func=cmd_grade)

    assemble = sub.add_parser("assemble", help="2차 연결과 최종 영상")
    assemble.add_argument("--project", required=True, help="projects/ 안의 폴더 이름")
    assemble.add_argument("--preset", default="", help="비우면 project.json 프리셋")
    assemble.set_defaults(func=cmd_assemble)

    video = sub.add_parser("video", help="움직임부터 final.mp4까지 한 번에")
    video.add_argument("--project", required=True, help="projects/ 안의 폴더 이름")
    video.add_argument("--preset", default="따뜻한 필름", help="프리셋 이름")
    video.add_argument("--fit", default="crop", choices=["crop", "blur_pillar"], help="세로 사진 넣는 방법")
    video.add_argument("--mode", default="", choices=["", "2d", "25d"], help="비우면 project.json 컷 모드. 처음은 2d")
    video.add_argument("--depth-model", default="small", choices=["small", "medium"], help="깊이 모델 크기")
    video.add_argument("--inpaint", default="opencv", choices=["opencv", "lama"], help="빈틈 메우기")
    video.add_argument("--virtual-focus", action="store_true", help="깊이 기반 배경 흐림")
    video.set_defaults(func=cmd_video)

    presets = sub.add_parser("presets", help="프리셋 이름 목록")
    presets.set_defaults(func=cmd_presets)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"실행 중 문제가 생겼습니다: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
