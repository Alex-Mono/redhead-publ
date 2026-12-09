"""
Публикация в TikTok.
Пока — генерация быстрых ссылок для ручной публикации.
Полная API интеграция требует одобрения приложения на developers.tiktok.com.
"""
from pathlib import Path
from urllib.parse import quote


def get_tiktok_upload_url() -> str:
    """Прямая ссылка на загрузку в TikTok."""
    return "https://www.tiktok.com/upload?lang=ru"


def get_youtube_shorts_upload_url() -> str:
    """Ссылка на загрузку Shorts."""
    return "https://studio.youtube.com/channel/UC/videos/upload"


def generate_quick_publish_package(video_path: Path, platform: str,
                                    title: str, description: str,
                                    hashtags: list) -> dict:
    """
    Генерирует пакет для быстрой публикации:
    - Ссылка на загрузку
    - Скопированный текст с хештегами
    - Путь к файлу
    """
    hashtags_str = " ".join(f"#{h}" for h in hashtags)
    full_description = f"{description}\n\n{hashtags_str}" if hashtags else description

    urls = {
        "tiktok": "https://www.tiktok.com/upload?lang=ru",
        "youtube_shorts": "https://studio.youtube.com/channel/UC/videos/upload",
        "youtube": "https://studio.youtube.com/channel/UC/videos/upload",
    }

    return {
        "platform": platform,
        "upload_url": urls.get(platform, ""),
        "video_path": str(video_path),
        "title": title,
        "description": full_description,
        "hashtags": hashtags,
        "copy_text": f"{title}\n\n{full_description}",
    }