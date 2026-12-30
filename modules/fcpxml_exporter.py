"""
clips/ 와 배경음악을 Final Cut 타임라인(FCPXML 1.10)으로 만듭니다.

미디어 파일은 절대 경로로 적습니다.
만든 뒤에는 XML 구조와 파일 존재 여부를 검사합니다.
"""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote
from xml.sax.saxutils import escape

from modules.presets import final_canvas, project_aspect, get_preset
from server.project_store import find_audio, load_project_json, save_project_json

FPS = 24
FCPXML_VERSION = "1.10"


def _file_url(path: Path) -> str:
    """맥 절대 경로를 Final Cut이 읽는 file:// 주소로 바꿉니다."""
    resolved = path.resolve()
    return "file://" + quote(str(resolved), safe="/:")


def _probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        return max(0.0, float((result.stdout or "0").strip()))
    except ValueError:
        return 0.0


def _frames(seconds: float) -> int:
    return max(1, int(round(float(seconds) * FPS)))


def _time(seconds: float) -> str:
    """초를 24fps 분수 시간으로 적습니다. 예: 48/24s"""
    return f"{_frames(seconds)}/{FPS}s"


def _clip_path(project_dir: Path, item: dict[str, Any]) -> Path | None:
    name = str(item.get("file") or "")
    graded = project_dir / "clips" / "graded" / name
    raw = project_dir / "clips" / name
    if graded.is_file():
        return graded
    if raw.is_file():
        return raw
    return None


def build_fcpxml(project_dir: Path) -> str:
    """프로젝트 컷과 음악을 FCPXML 문자열로 만듭니다."""
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    preset = get_preset((data.get("video") or {}).get("preset") or (data.get("storyboard") or {}).get("preset"))
    aspect = project_aspect(data, preset)
    width, height = final_canvas(aspect)
    clips = list((data.get("video") or {}).get("motion_clips") or [])
    cuts = list((data.get("audio") or {}).get("cuts") or [])
    audio_path = find_audio(project_dir)
    if not clips:
        raise RuntimeError("내보낼 컷이 없습니다. 먼저 영상을 만들어 주세요.")

    resources = [
        f'    <format id="r1" name="SmartPIC_{width}x{height}p24" frameDuration="1/{FPS}s" width="{width}" height="{height}"/>'
    ]
    spine = []
    timeline_frames = 0
    asset_index = 2

    for index, item in enumerate(clips):
        path = _clip_path(project_dir, item)
        if path is None:
            continue
        cut = cuts[index] if index < len(cuts) else {}
        duration_sec = float(cut.get("duration") or item.get("duration") or _probe_duration(path) or 3.0)
        media_sec = _probe_duration(path) or duration_sec
        asset_id = f"r{asset_index}"
        asset_index += 1
        resources.append(
            "    "
            + (
                f'<asset id="{asset_id}" name="{escape(path.name)}" start="0s" duration="{_time(media_sec)}" '
                f'hasVideo="1" format="r1" hasAudio="0">'
                f'<media-rep kind="original-media" src="{escape(_file_url(path))}"/>'
                f"</asset>"
            )
        )
        offset = f"{timeline_frames}/{FPS}s"
        spine.append(
            f'            <asset-clip ref="{asset_id}" offset="{offset}" name="{escape(path.stem)}" '
            f'duration="{_time(duration_sec)}" start="0s" tcFormat="NDF"/>'
        )
        timeline_frames += _frames(duration_sec)

    if audio_path and audio_path.is_file():
        audio_sec = float((data.get("audio") or {}).get("duration_sec") or _probe_duration(audio_path) or 0.0)
        if audio_sec <= 0:
            audio_sec = timeline_frames / float(FPS)
        asset_id = f"r{asset_index}"
        resources.append(
            "    "
            + (
                f'<asset id="{asset_id}" name="{escape(audio_path.name)}" start="0s" duration="{_time(audio_sec)}" '
                f'hasVideo="0" hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000">'
                f'<media-rep kind="original-media" src="{escape(_file_url(audio_path))}"/>'
                f"</asset>"
            )
        )
        spine.append(
            f'            <asset-clip ref="{asset_id}" lane="-1" offset="0s" name="{escape(audio_path.stem)}" '
            f'duration="{_time(min(audio_sec, timeline_frames / float(FPS)))}" start="0s"/>'
        )

    project_name = escape(str(data.get("name") or project_dir.name))
    duration_text = f"{max(1, timeline_frames)}/{FPS}s"
    xml = "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            "<!DOCTYPE fcpxml>",
            f'<fcpxml version="{FCPXML_VERSION}">',
            "  <resources>",
            *resources,
            "  </resources>",
            "  <library>",
            '    <event name="Smart-PIC">',
            f'      <project name="{project_name}">',
            f'        <sequence format="r1" duration="{duration_text}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">',
            "          <spine>",
            *spine,
            "          </spine>",
            "        </sequence>",
            "      </project>",
            "    </event>",
            "  </library>",
            "</fcpxml>",
            "",
        ]
    )
    return xml


def validate_fcpxml(xml_text: str) -> dict[str, Any]:
    """기본 XML 유효성과 Final Cut이 읽는 뼈대를 확인합니다."""
    errors: list[str] = []
    try:
        root = ET.fromstring(xml_text.encode("utf-8"))
    except ET.ParseError as exc:
        return {"ok": False, "errors": [f"XML을 읽지 못했습니다: {exc}"]}

    if root.tag != "fcpxml":
        errors.append("맨 바깥 태그가 fcpxml이 아닙니다.")
    version = str(root.attrib.get("version") or "")
    try:
        if float(version) < 1.10:
            errors.append(f"FCPXML 버전이 1.10보다 낮습니다: {version}")
    except ValueError:
        errors.append(f"FCPXML 버전을 읽지 못했습니다: {version}")

    if root.find("resources") is None:
        errors.append("resources 칸이 없습니다.")
    if root.find("library/event/project/sequence/spine") is None:
        errors.append("Final Cut 타임라인(spine)이 없습니다.")

    media_paths: list[str] = []
    for media in root.findall(".//media-rep"):
        src = str(media.attrib.get("src") or "")
        media_paths.append(src)
        if not src.startswith("file://"):
            errors.append(f"미디어 주소가 절대 경로가 아닙니다: {src}")
            continue
        local = unquote(src[7:])
        if not Path(local).is_file():
            errors.append(f"미디어 파일이 없습니다: {local}")

    clips = root.findall(".//spine/asset-clip")
    if not clips:
        errors.append("타임라인에 컷이 없습니다.")

    lint = subprocess.run(
        ["xmllint", "--noout", "-"],
        input=xml_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if lint.returncode != 0:
        errors.append("xmllint 검사에 실패했습니다: " + (lint.stderr or "").strip())

    return {
        "ok": not errors,
        "version": version,
        "clip_count": len(clips),
        "media_count": len(media_paths),
        "errors": errors,
    }


def export_fcpxml(project_dir: Path) -> dict[str, Any]:
    """FCPXML 파일을 쓰고 검사 결과를 project.json에 남깁니다."""
    project_dir = Path(project_dir)
    xml_text = build_fcpxml(project_dir)
    output_dir = project_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    xml_path = output_dir / "timeline.fcpxml"
    xml_path.write_text(xml_text, encoding="utf-8")
    check = validate_fcpxml(xml_text)
    data = load_project_json(project_dir)
    video = dict(data.get("video") or {})
    video["fcpxml"] = {
        "path": str(xml_path.resolve()),
        "ok": check.get("ok"),
        "version": check.get("version"),
        "errors": check.get("errors"),
    }
    data["video"] = video
    save_project_json(project_dir, data)
    return {
        "path": str(xml_path.resolve()),
        "xml": xml_text,
        "validation": check,
    }
