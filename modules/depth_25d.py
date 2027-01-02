"""
깊이 지도로 2.5D 카메라 이동을 만드는 모듈.

하는 일:
1. Depth Anything V2 로 사진의 앞뒤를 숫자로 된 깊이 지도로 바꿉니다.
2. 앞쪽(가까운 곳)과 뒤쪽(먼 곳)을 다른 속도로 움직여 입체감을 냅니다.
3. 앞쪽이 움직이며 생기는 빈틈은 기본으로 OpenCV 인페인팅으로 메웁니다.
4. 고품질 옵션 LaMa 가 이 맥에서 안 되면 앱을 멈추지 않고 OpenCV 로 되돌립니다.

16GB 맥에서는 소형 모델을 기본으로 씁니다.
사진 한 장이 끝날 때마다 메모리를 비웁니다.
"""

from __future__ import annotations

import gc
import os
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from modules.camera_moves import motion_state, normalize_camera, pick_auto_camera
from modules.motion_2d import FPS, ease_in_out
from modules.presets import get_preset, output_size, project_aspect
from server.project_store import ROOT_DIR, load_project_json, save_project_json

# 예전 2.5D 이동 폭의 20~30%만 씁니다.
PARALLAX_SCALE = 0.25
# 인페인트 마스크를 3~5픽셀 넓힙니다.
INPAINT_EXPAND_PX = 4

# 모델 가중치는 git 에 넣지 않고 이 캐시 폴더에만 둡니다.
CACHE_DIR = ROOT_DIR / "cache" / "hf"
LAMA_DIR = ROOT_DIR / "cache" / "lama"
LAMA_MODEL_PATH = LAMA_DIR / "big-lama.pt"
os.environ.setdefault("HF_HOME", str(CACHE_DIR))
os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(CACHE_DIR / "hub"))

MODEL_IDS = {
    "small": "depth-anything/Depth-Anything-V2-Small-hf",
    # Depth Anything V2 에는 Medium 이라는 이름이 없고, 중간 크기는 Base 입니다.
    "medium": "depth-anything/Depth-Anything-V2-Base-hf",
}


def _available_memory_gb() -> float:
    """맥에서 지금 쓸 수 있는 대략의 메모리(GB)를 읽습니다."""
    try:
        raw = subprocess.check_output(["vm_stat"], text=True)
    except Exception:
        return 0.0
    page_size = 16384
    pages = {"free": 0, "inactive": 0, "speculative": 0}
    for line in raw.splitlines():
        if "page size of" in line:
            digits = "".join(ch for ch in line if ch.isdigit())
            if digits:
                page_size = int(digits)
        for key in pages:
            if line.lower().startswith(f"pages {key}"):
                number = "".join(ch for ch in line.split(":")[-1] if ch.isdigit())
                if number:
                    pages[key] = int(number)
    free_bytes = (pages["free"] + pages["inactive"] + pages["speculative"]) * page_size
    return free_bytes / (1024 ** 3)


def choose_depth_model(requested: str | None) -> tuple[str, str]:
    """
    기본은 소형입니다.
    중형은 사용자가 요청했고, 남은 메모리가 충분할 때만 씁니다.
    """
    want = (requested or "small").strip().lower()
    if want in {"base", "중형", "medium"}:
        free_gb = _available_memory_gb()
        # 16GB 기계에서 중형은 여유가 있을 때만 올립니다.
        if free_gb >= 6.0:
            return "medium", f"남은 메모리 약 {free_gb:.1f}GB 이라 중형(Base) 모델을 씁니다."
        return "small", (
            f"중형을 요청했지만 남은 메모리가 약 {free_gb:.1f}GB 이라 소형 모델로 되돌립니다."
        )
    return "small", "16GB 맥의 기본값으로 소형 모델을 씁니다."


def _lama_model_path() -> Path:
    """LaMa 가중치 위치. 환경 변수 LAMA_MODEL 이 있으면 그 경로를 씁니다."""
    override = os.environ.get("LAMA_MODEL", "").strip()
    if override:
        return Path(override)
    return LAMA_MODEL_PATH


def _jit_load(model_path: Path, map_location: str):
    """
    TorchScript 모델을 불러옵니다.
    PyTorch 2.16 은 공개 torch.jit.load 를 없앴지만, 내부 불러오기는 남아 있습니다.
    """
    import torch

    load_fn = getattr(torch.jit, "load", None)
    if load_fn is None:
        from torch.jit._serialization import load as load_fn
    return load_fn(str(model_path), map_location=map_location)


def lama_status() -> tuple[bool, str]:
    """LaMa 를 불러올 수 있는지 확인합니다. 실패해도 예외를 밖으로 던지지 않습니다."""
    model_path = _lama_model_path()
    if not model_path.is_file() or model_path.stat().st_size < 1_000_000:
        return False, (
            "LaMa 가중치 파일이 없습니다. "
            f"필요한 위치: {model_path}. OpenCV 인페인팅으로 되돌립니다."
        )
    try:
        import torch

        if getattr(torch.jit, "load", None) is None:
            from torch.jit._serialization import load as _unused  # noqa: F401
    except Exception as exc:
        return False, (
            "LaMa 를 이 맥에서 불러오지 못했습니다. "
            f"이유: {type(exc).__name__}. OpenCV 인페인팅으로 되돌립니다."
        )
    return True, "LaMa 를 사용할 수 있습니다."


def _release_memory() -> None:
    """사진 한 장 처리 뒤 파이썬·MPS 메모리를 비웁니다."""
    gc.collect()
    try:
        import torch

        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass


class DepthEstimator:
    """Depth Anything V2 모델을 한 번 올려 여러 장에 재사용합니다."""

    def __init__(self, size: str) -> None:
        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation

        self.size = size
        self.model_id = MODEL_IDS[size]
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.processor = AutoImageProcessor.from_pretrained(self.model_id)
        self.model = AutoModelForDepthEstimation.from_pretrained(self.model_id)
        self.model.to(self.device)
        self.model.eval()
        self._torch = torch

    def predict(self, image_bgr: np.ndarray) -> np.ndarray:
        """0~1 깊이 지도. 1에 가까울수록 카메라에 가깝습니다."""
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        inputs = self.processor(images=pil, return_tensors="pt")
        inputs = {key: value.to(self.device) for key, value in inputs.items()}
        with self._torch.no_grad():
            output = self.model(**inputs)
            depth = output.predicted_depth
        depth = depth.squeeze().detach().float().cpu().numpy()
        depth = cv2.resize(depth, (image_bgr.shape[1], image_bgr.shape[0]), interpolation=cv2.INTER_CUBIC)
        d_min = float(depth.min())
        d_max = float(depth.max())
        if d_max - d_min < 1e-6:
            return np.full(depth.shape, 0.5, dtype=np.float32)
        # Depth Anything 은 값이 클수록 가까운 편입니다.
        norm = (depth - d_min) / (d_max - d_min)
        return norm.astype(np.float32)

    def close(self) -> None:
        try:
            del self.model
            del self.processor
        except Exception:
            pass
        _release_memory()


def _prepare_canvas(image: np.ndarray, width: int, height: int, focus_x: float, focus_y: float) -> np.ndarray:
    """사진을 출력 화면 크기에 맞게 피사체 중심으로 채웁니다."""
    src_h, src_w = image.shape[:2]
    scale = max(width / float(src_w), height / float(src_h))
    new_w = max(width, int(round(src_w * scale)))
    new_h = max(height, int(round(src_h * scale)))
    resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    cx = int(round(focus_x * new_w))
    cy = int(round(focus_y * new_h))
    x = max(0, min(new_w - width, cx - width // 2))
    y = max(0, min(new_h - height, cy - height // 2))
    return resized[y : y + height, x : x + width].copy()


def _inpaint_opencv(image: np.ndarray, hole_mask: np.ndarray) -> np.ndarray:
    """작은 빈틈을 OpenCV 로 메웁니다. 움직임이 작을 때 충분합니다."""
    mask = (hole_mask > 0).astype(np.uint8) * 255
    if int(mask.max()) == 0:
        return image
    return cv2.inpaint(image, mask, 3, cv2.INPAINT_TELEA)


def _ceil_modulo(value: int, mod: int) -> int:
    if value % mod == 0:
        return value
    return (value // mod + 1) * mod


def _pad_chw(image: np.ndarray, mod: int = 8) -> np.ndarray:
    """LaMa 가 요구하는 8의 배수 크기로 가장자리를 늘립니다."""
    _channels, height, width = image.shape
    out_h = _ceil_modulo(height, mod)
    out_w = _ceil_modulo(width, mod)
    return np.pad(image, ((0, 0), (0, out_h - height), (0, out_w - width)), mode="symmetric")


def _inpaint_lama(image: np.ndarray, hole_mask: np.ndarray) -> np.ndarray:
    """
    LaMa 고품질 인페인팅. 실패하면 호출한 쪽에서 OpenCV 로 되돌립니다.
    메인 가상환경의 numpy/pillow/torch 버전은 바꾸지 않습니다.
    """
    import torch

    model_path = _lama_model_path()
    if not model_path.is_file():
        raise FileNotFoundError(str(model_path))

    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    mask = (hole_mask > 0).astype(np.uint8) * 255
    height, width = rgb.shape[:2]

    chw = np.transpose(rgb, (2, 0, 1)).astype(np.float32) / 255.0
    mask_chw = mask[np.newaxis, ...].astype(np.float32) / 255.0
    chw = _pad_chw(chw, 8)
    mask_chw = _pad_chw(mask_chw, 8)

    # 맥에서는 CUDA 가 없으므로 CPU 로 돌려 MPS 깊이 모델과 메모리를 나눕니다.
    device = torch.device("cpu")
    model = _jit_load(model_path, "cpu")
    model.eval()
    try:
        image_t = torch.from_numpy(chw).unsqueeze(0).to(device)
        mask_t = torch.from_numpy(mask_chw).unsqueeze(0).to(device)
        mask_t = (mask_t > 0).to(dtype=image_t.dtype)
        with torch.inference_mode():
            inpainted = model(image_t, mask_t)
        out = inpainted[0].permute(1, 2, 0).detach().cpu().numpy()
        out = np.clip(out * 255, 0, 255).astype(np.uint8)
        out = out[:height, :width]
    finally:
        del model
        _release_memory()
    return cv2.cvtColor(out, cv2.COLOR_RGB2BGR)


def _shift_image(image: np.ndarray, dx: float, dy: float) -> np.ndarray:
    height, width = image.shape[:2]
    matrix = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    )


def _zoom_image(image: np.ndarray, zoom: float) -> np.ndarray:
    """화면 가운데를 기준으로 살짝 확대하거나 되돌립니다."""
    if abs(float(zoom) - 1.0) < 0.001:
        return image
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), 0.0, float(zoom))
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    )


def _soft_depth_edges(frame: np.ndarray, depth: np.ndarray) -> np.ndarray:
    """깊이 경계에만 아주 약한 가우시안 블러를 섞어 잘라 붙인 티를 줄입니다."""
    depth_u8 = np.clip(depth * 255.0, 0, 255).astype(np.uint8)
    edges = cv2.Laplacian(depth_u8, cv2.CV_32F)
    edges = np.abs(edges)
    peak = float(edges.max()) or 1.0
    weight = np.clip(edges / peak, 0.0, 1.0)
    weight = cv2.GaussianBlur(weight, (0, 0), sigmaX=1.1)
    blurred = cv2.GaussianBlur(frame, (0, 0), sigmaX=0.9)
    mix = weight[..., None] * 0.45
    out = frame.astype(np.float32) * (1.0 - mix) + blurred.astype(np.float32) * mix
    return np.clip(out, 0, 255).astype(np.uint8)


def _apply_preset_look(frame: np.ndarray, grain: int, vignette: float, frame_index: int) -> np.ndarray:
    """프리셋의 필름 입자와 비네팅을 2.5D 장면에 입힙니다."""
    height, width = frame.shape[:2]
    out = frame.astype(np.float32)
    if vignette > 0:
        ys = np.linspace(-1.0, 1.0, height, dtype=np.float32)
        xs = np.linspace(-1.0, 1.0, width, dtype=np.float32)
        grid_x, grid_y = np.meshgrid(xs, ys)
        radius = np.sqrt(grid_x * grid_x + grid_y * grid_y)
        dark = np.clip(1.0 - vignette * np.clip(radius - 0.25, 0.0, 1.0) ** 1.4, 0.35, 1.0)
        out *= dark[..., None]
    if grain > 0:
        rng = np.random.default_rng(frame_index + 17)
        noise = rng.normal(0.0, float(grain) * 0.35, out.shape).astype(np.float32)
        out += noise
    return np.clip(out, 0, 255).astype(np.uint8)


def _foreground_mask(depth: np.ndarray) -> np.ndarray:
    """가까운 쪽을 앞쪽(전경)으로 봅니다."""
    thresh = float(np.quantile(depth, 0.55))
    mask = (depth >= thresh).astype(np.uint8) * 255
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    # 경계는 부드럽게 두되, 뒤에서 깊이 경계 블러를 한 번 더 합니다.
    mask = cv2.GaussianBlur(mask, (7, 7), 0)
    return mask


def render_25d_clip(
    photo_path: Path,
    out_path: Path,
    duration: float,
    focus_x: float,
    focus_y: float,
    width: int,
    height: int,
    estimator: DepthEstimator,
    inpaint_mode: str,
    virtual_focus: bool,
    intensity: str = "보통",
    camera: str = "dolly_in",
    handheld: bool = False,
    grain: int = 8,
    vignette: float = 0.35,
    depth_strength: float = 50.0,
    focus_blur: float = 0.0,
) -> dict[str, Any]:
    """사진 한 장으로 2.5D 컷을 만들고, 끝나면 메모리를 비웁니다."""
    with Image.open(photo_path) as pil:
        rgb = np.array(pil.convert("RGB"))
    image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    canvas = _prepare_canvas(image, width, height, focus_x, focus_y)
    depth = estimator.predict(canvas)
    fg_mask = _foreground_mask(depth)
    expand = max(3, min(5, int(INPAINT_EXPAND_PX)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (expand * 2 + 1, expand * 2 + 1))
    hole = cv2.dilate((fg_mask > 80).astype(np.uint8) * 255, kernel)
    camera_name = normalize_camera(camera)

    used_inpaint = "opencv"
    inpaint_note = "기본 OpenCV 인페인팅을 사용했습니다."
    try:
        if inpaint_mode == "lama":
            ok, reason = lama_status()
            if ok:
                background = _inpaint_lama(canvas, hole)
                used_inpaint = "lama"
                inpaint_note = "LaMa 고품질 인페인팅을 사용했습니다."
            else:
                background = _inpaint_opencv(canvas, hole)
                inpaint_note = reason
        else:
            background = _inpaint_opencv(canvas, hole)
    except Exception as exc:
        background = _inpaint_opencv(canvas, hole)
        used_inpaint = "opencv"
        inpaint_note = (
            "LaMa 실행이 실패해 OpenCV 인페인팅으로 되돌렸습니다. "
            f"이유: {type(exc).__name__}"
        )

    # 초점 위치의 깊이. 가상 초점 흐림에 씁니다.
    fx = int(np.clip(focus_x, 0, 1) * (width - 1))
    fy = int(np.clip(focus_y, 0, 1) * (height - 1))
    focus_depth = float(depth[fy, fx])

    frame_count = max(2, int(round(duration * FPS)))
    # 장면을 한꺼번에 쌓지 않고 한 장씩 만들어 바로 저장합니다.
    # 16GB 맥에서 여러 장의 큰 사진을 동시에 올리지 않기 위함입니다.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(frame_count):
            t = i / float(frame_count - 1)
            eased = float(ease_in_out(t))
            state = motion_state(camera_name, eased, intensity, focus_x, focus_y, handheld, i)
            # 깊이 강도 50이면 기본 이동 폭입니다. 0에 가까우면 거의 멈추고, 100이면 두 배로 움직입니다.
            strength = max(0.0, min(100.0, float(depth_strength))) / 50.0
            scale = PARALLAX_SCALE * strength
            bg_dx = state["bg_dx"] * scale
            bg_dy = state["bg_dy"] * scale
            fg_dx = state["fg_dx"] * scale
            fg_dy = state["fg_dy"] * scale
            bg = _zoom_image(background, state["bg_zoom"])
            bg = _shift_image(bg, dx=bg_dx, dy=bg_dy)
            fg = _zoom_image(canvas, state["fg_zoom"])
            fg = _shift_image(fg, dx=fg_dx, dy=fg_dy)
            mask = _zoom_image(fg_mask, state["fg_zoom"])
            mask = _shift_image(mask, dx=fg_dx, dy=fg_dy)
            a = (mask.astype(np.float32) / 255.0)[..., None]
            blur_amount = max(0.0, min(100.0, float(focus_blur)))
            if virtual_focus or blur_amount > 0:
                sigma = 1.2 + (blur_amount / 100.0) * 6.0 if blur_amount > 0 else 3.5
                blur = cv2.GaussianBlur(bg, (0, 0), sigmaX=sigma)
                depth_shift = _shift_image(depth, dx=bg_dx, dy=bg_dy)
                far = np.clip(np.abs(depth_shift - focus_depth) * 1.6, 0.0, 1.0)[..., None]
                bg = (bg.astype(np.float32) * (1.0 - far) + blur.astype(np.float32) * far).astype(np.uint8)
            frame = (fg.astype(np.float32) * a + bg.astype(np.float32) * (1.0 - a)).astype(np.uint8)
            frame = _soft_depth_edges(frame, depth)
            frame = _apply_preset_look(frame, int(grain), float(vignette), i)
            if frame.shape[1] != width or frame.shape[0] != height:
                frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_LINEAR)
            proc.stdin.write(np.ascontiguousarray(frame).tobytes())
            del frame, bg, fg, mask, a
    finally:
        proc.stdin.close()
        stderr = proc.stderr.read() if proc.stderr else b""
        code = proc.wait()
    if code != 0:
        tail = (stderr or b"").decode("utf-8", errors="replace").strip().splitlines()[-4:]
        extra = (" " + " | ".join(tail)) if tail else ""
        raise RuntimeError(f"2.5D 컷 영상을 저장하지 못했습니다: {out_path.name}.{extra}")

    info = {
        "file": out_path.name,
        "frames": frame_count,
        "duration": round(frame_count / float(FPS), 3),
        "motion": "parallax_25d",
        "camera": camera_name,
        "inpaint": used_inpaint,
        "inpaint_note": inpaint_note,
        "virtual_focus": bool(virtual_focus) or float(focus_blur) > 0,
        "depth_strength": float(depth_strength),
        "focus_blur": float(focus_blur),
        "intensity": intensity or "보통",
        "handheld": bool(handheld),
        "look_applied": True,
        "reused": False,
    }
    # 사진 한 장이 끝날 때마다 메모리를 비웁니다.
    del canvas, depth, background, fg_mask, image, rgb
    _release_memory()
    return info


def _clip_reusable(
    clip_path: Path,
    previous: dict[str, Any] | None,
    photo_name: str,
    width: int,
    height: int,
    virtual_focus: bool,
    inpaint_mode: str,
) -> bool:
    """이미 만든 2.5D 컷이 있고 설정이 같으면 다시 만들지 않습니다."""
    if previous is None or not clip_path.is_file():
        return False
    if previous.get("photo") != photo_name:
        return False
    if previous.get("motion") != "parallax_25d":
        return False
    if int(previous.get("width") or 0) not in {0, width}:
        return False
    if int(previous.get("height") or 0) not in {0, height}:
        return False
    if bool(previous.get("virtual_focus")) != bool(virtual_focus):
        return False
    if str(previous.get("inpaint") or "") != str(inpaint_mode):
        return False
    return clip_path.stat().st_size > 1000


def render_project_clips_25d(
    project_dir: Path,
    preset_name: str | None = None,
    fit_mode: str = "crop",
    depth_model: str | None = None,
    inpaint_mode: str = "opencv",
    virtual_focus: bool = False,
    reuse: bool = True,
) -> dict[str, Any]:
    """project.json 컷 시간표로 2.5D clips/ 조각을 만듭니다."""
    project_dir = Path(project_dir)
    data = load_project_json(project_dir)
    photos = {item.get("preprocessed_name"): item for item in (data.get("photos") or [])}
    cuts = list((data.get("audio") or {}).get("cuts") or [])
    notes: list[str] = list(data.get("notes") or [])
    if not cuts:
        notes.append("컷 시간표가 없어 2.5D 영상을 만들지 못했습니다.")
        data["notes"] = notes
        save_project_json(project_dir, data)
        return data

    preset = get_preset(preset_name or (data.get("video") or {}).get("preset"))
    aspect = project_aspect(data, preset)
    width, height = output_size(aspect)
    xfade = float(preset.get("xfade_sec") or 0.6)
    size, size_note = choose_depth_model(depth_model)
    lama_ok, lama_note = lama_status()
    requested_inpaint = "lama" if inpaint_mode == "lama" else "opencv"
    if requested_inpaint == "lama" and not lama_ok:
        notes.append(lama_note)

    previous_clips = {
        item.get("file"): item
        for item in ((data.get("video") or {}).get("motion_clips") or [])
    }
    clips_dir = project_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    estimator: DepthEstimator | None = None
    rendered: list[dict[str, Any]] = []
    reused_count = 0
    processed_count = 0

    try:
        for index, cut in enumerate(cuts):
            photo_name = str(cut.get("photo"))
            photo_info = photos.get(photo_name) or {}
            photo_path = project_dir / "preprocessed" / photo_name
            if not photo_path.is_file():
                notes.append(f"전처리 사진이 없습니다: {photo_name}")
                continue
            duration = float(cut.get("duration") or 3.0)
            if index < len(cuts) - 1:
                duration += xfade
            out_name = f"clip_{index:03d}.mp4"
            clip_path = clips_dir / out_name
            prev = previous_clips.get(out_name)
            wanted_inpaint = requested_inpaint if lama_ok or requested_inpaint != "lama" else "opencv"
            if reuse and _clip_reusable(
                clip_path, prev, photo_name, width, height, virtual_focus, wanted_inpaint
            ):
                info = dict(prev or {})
                info["reused"] = True
                rendered.append(info)
                reused_count += 1
                continue

            if estimator is None:
                estimator = DepthEstimator(size)
            focus_x = float(
                cut.get("focus_x") if cut.get("focus_x") is not None else photo_info.get("focus_x") or 0.5
            )
            focus_y = float(
                cut.get("focus_y") if cut.get("focus_y") is not None else photo_info.get("focus_y") or 0.5
            )
            camera = pick_auto_camera(
                index,
                int(photo_info.get("width") or width),
                int(photo_info.get("height") or height),
                focus_x,
                focus_y,
                str(photo_info.get("focus_method") or "") == "face",
            )
            info = render_25d_clip(
                photo_path,
                clip_path,
                duration,
                focus_x,
                focus_y,
                width,
                height,
                estimator,
                requested_inpaint,
                virtual_focus,
                camera=camera,
                grain=int(preset.get("grain") or 8),
                vignette=float(preset.get("vignette") or 0.35),
            )
            info["index"] = index
            info["photo"] = photo_name
            info["width"] = width
            info["height"] = height
            info["timeline_start"] = cut.get("start")
            info["timeline_end"] = cut.get("end")
            info["fit_mode"] = fit_mode
            rendered.append(info)
            processed_count += 1
            if info.get("inpaint_note") and info.get("inpaint") != "lama" and requested_inpaint == "lama":
                notes.append(str(info["inpaint_note"]))
    except MemoryError:
        notes.append("메모리가 부족해 2.5D 처리를 끝내지 못했습니다.")
        data["notes"] = _unique(notes)
        save_project_json(project_dir, data)
        raise
    finally:
        if estimator is not None:
            estimator.close()
        _release_memory()

    video = dict(data.get("video") or {})
    video["preset"] = preset["name"]
    video["fit_mode"] = fit_mode
    video["cut_mode"] = "25d"
    video["aspect"] = aspect
    video["width"] = width
    video["height"] = height
    video["fps"] = FPS
    video["xfade_sec"] = xfade
    video["transition"] = preset.get("transition")
    video["motion_clips"] = rendered
    video["depth"] = {
        "model_size": size,
        "model_id": MODEL_IDS[size],
        "model_note": size_note,
        "device": "mps",
        "inpaint_requested": requested_inpaint,
        "lama_available": lama_ok,
        "lama_note": lama_note,
        "virtual_focus": bool(virtual_focus),
        "reused": reused_count,
        "processed": processed_count,
    }
    # 컷이 새로 만들어졌으면 색보정을 다시 해야 합니다.
    if processed_count:
        video["pass1"] = {"done": False, "clips": {}}
        video["pass2"] = {"done": False}
    data["video"] = video
    data["status"] = "motion"
    notes.append(size_note)
    # 이전 실행에서 LaMa 가 실패했던 안내는, 이번에 성공하면 지웁니다.
    if lama_ok and any(item.get("inpaint") == "lama" for item in rendered):
        notes = [
            note
            for note in notes
            if "OpenCV 인페인팅으로 되돌립니다" not in str(note)
        ]
        notes.append(lama_note)
    data["notes"] = _unique(notes)
    save_project_json(project_dir, data)
    return data


def _unique(notes: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for note in notes:
        if note and note not in seen:
            seen.add(note)
            result.append(note)
    return result
