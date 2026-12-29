"""
명령줄에서 Smart-PIC 1단계 기능을 시험하는 입구입니다.

예시:
  python -m server.cli create --photos samples/generated/photos --audio samples/generated/beat.wav
  python -m server.cli preprocess --project 프로젝트폴더이름
  python -m server.cli analyze --project 프로젝트폴더이름
  python -m server.cli run --name 여행 --photos 사진폴더 --audio 음악.wav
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

from server.pipeline import run_analyze, run_full_pipeline, run_preprocess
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
        description="Smart-PIC 1단계: 프로젝트 생성, 사진 전처리, 음악 분석"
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
