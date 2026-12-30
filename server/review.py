"""
AI 컷 검수 화면이 읽을 목록을 만듭니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from server.project_store import load_project_json


def review_payload(project_id: str, project_dir: Path) -> dict[str, Any]:
    data = load_project_json(project_dir)
    clips = []
    for item in (data.get("video") or {}).get("motion_clips") or []:
        if str(item.get("requested_mode") or "") != "ai":
            continue
        name = str(item.get("file") or "")
        clips.append(
            {
                "index": item.get("index"),
                "photo": item.get("photo"),
                "file": name,
                "mode": item.get("mode"),
                "fallback": bool(item.get("fallback")),
                "fallback_reason": item.get("fallback_reason") or "",
                "url": f"/projects/{project_id}/media/clips/{name}",
            }
        )
    notes = [line for line in (data.get("notes") or []) if "AI" in str(line) or "2.5D" in str(line)]
    return {
        "project_id": project_id,
        "clips": clips,
        "notes": notes,
        "ai_log": str((project_dir / "ai.log").resolve()) if (project_dir / "ai.log").is_file() else "",
    }
