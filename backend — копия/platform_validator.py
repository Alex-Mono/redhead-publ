"""
Валидация видео под требования платформ.
Широкие допуски аспектов + категории vertical/square/horizontal.
"""
import subprocess
import json
from pathlib import Path
from dataclasses import dataclass
from typing import List


@dataclass
class VideoInfo:
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    aspect_ratio: str
    aspect_category: str
    ratio_value: float = 0.0


def get_video_info(video_path: Path) -> VideoInfo:
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(video_path)
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            raise RuntimeError(res.stderr[:500])
        data = json.loads(res.stdout)
    except FileNotFoundError:
        raise RuntimeError("ffprobe не найден. Установи FFmpeg и добавь в PATH.")

    duration = float(data.get("format", {}).get("duration", 0))
    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise RuntimeError("В файле нет видеопотока")

    width = int(v_stream.get("width", 0))
    height = int(v_stream.get("height", 0))
    fps_str = v_stream.get("avg_frame_rate", "0/1")
    try:
        num, den = fps_str.split("/")
        fps = float(num) / float(den) if float(den) else 0
    except Exception:
        fps = 0

    r = width / height if height else 0

    # Допуск ±10% от эталонных значений
    if 0.50 <= r <= 0.62:
        ratio_label = "9:16"
    elif 0.90 <= r <= 1.10:
        ratio_label = "1:1"
    elif 1.60 <= r <= 1.96:
        ratio_label = "16:9"
    elif 1.20 <= r <= 1.45:
        ratio_label = "4:3"
    elif r < 0.90:
        ratio_label = "vertical"
    else:
        ratio_label = "horizontal"

    if r < 0.90:
        category = "vertical"
    elif r > 1.10:
        category = "horizontal"
    else:
        category = "square"

    return VideoInfo(
        duration=duration, width=width, height=height, fps=fps,
        has_audio=a_stream is not None, aspect_ratio=ratio_label,
        aspect_category=category, ratio_value=r,
    )


@dataclass
class PlatformRequirements:
    name: str
    display_name: str
    icon: str
    allowed_categories: List[str]
    max_duration: float
    min_duration: float
    recommended_resolution: tuple
    description: str


PLATFORMS = {
    "tiktok": PlatformRequirements(
        name="tiktok", display_name="TikTok", icon="🎵",
        allowed_categories=["vertical", "square"],
        max_duration=600, min_duration=3,
        recommended_resolution=(1080, 1920),
        description="Вертикальное видео до 10 минут",
    ),
    "youtube_shorts": PlatformRequirements(
        name="youtube_shorts", display_name="YouTube Shorts", icon="⚡",
        allowed_categories=["vertical"],
        max_duration=60, min_duration=3,
        recommended_resolution=(1080, 1920),
        description="Строго вертикальное, до 60 секунд",
    ),
    "youtube": PlatformRequirements(
        name="youtube", display_name="YouTube", icon="📺",
        allowed_categories=["horizontal", "vertical", "square"],
        max_duration=28800, min_duration=1,
        recommended_resolution=(1920, 1080),
        description="Любой формат, до 8 часов",
    ),
}


def validate_video(video_info: VideoInfo, platform: str) -> dict:
    if platform not in PLATFORMS:
        return {"valid": False, "errors": [f"Неизвестная платформа: {platform}"],
                "warnings": [], "suggestions": []}

    req = PLATFORMS[platform]
    errors, warnings, suggestions = [], [], []

    if video_info.aspect_category not in req.allowed_categories:
        errors.append(
            f"Формат {video_info.aspect_ratio} ({video_info.width}×{video_info.height}) "
            f"не подходит. Нужно: {', '.join(req.allowed_categories)}"
        )
        target = req.allowed_categories[0]
        target_ratio = {"vertical": "9:16", "square": "1:1", "horizontal": "16:9"}[target]
        suggestions.append({
            "action": "resize", "target_ratio": target_ratio,
            "label": f"Изменить формат на {target_ratio}"
        })

    if video_info.duration > req.max_duration:
        errors.append(
            f"Длительность {video_info.duration:.1f}с > лимита {req.max_duration}с"
        )
        suggestions.append({
            "action": "trim", "max_duration": req.max_duration,
            "label": f"Обрезать до {req.max_duration}с"
        })
    elif video_info.duration < req.min_duration:
        errors.append(f"Длительность {video_info.duration:.1f}с < минимума {req.min_duration}с")

    if not video_info.has_audio:
        warnings.append("Нет аудио — охват может быть ниже")
    if video_info.fps and video_info.fps < 24:
        warnings.append(f"Низкий FPS ({video_info.fps:.1f}) — рекомендуется 30+")

    rec_w, rec_h = req.recommended_resolution
    if video_info.width < rec_w * 0.7:
        warnings.append(f"Низкое разрешение {video_info.width}×{video_info.height}")

    return {
        "valid": len(errors) == 0,
        "errors": errors, "warnings": warnings, "suggestions": suggestions,
        "platform": {
            "name": req.name, "display_name": req.display_name,
            "icon": req.icon, "description": req.description,
        }
    }


def get_all_platforms() -> list:
    return [
        {
            "name": p.name, "display_name": p.display_name,
            "icon": p.icon, "description": p.description,
            "max_duration": p.max_duration, "allowed_categories": p.allowed_categories,
        }
        for p in PLATFORMS.values()
    ]