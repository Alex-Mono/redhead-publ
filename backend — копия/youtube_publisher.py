"""
Публикация в YouTube через YouTube Data API v3.
"""
import os
import json
from pathlib import Path
from datetime import datetime

try:
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    YOUTUBE_AVAILABLE = True
except ImportError:
    YOUTUBE_AVAILABLE = False


# OAuth scope для загрузки видео
YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
                  "https://www.googleapis.com/auth/youtube"]
TOKEN_FILE = Path(__file__).parent.parent / "youtube_token.json"
CREDENTIALS_FILE = Path(__file__).parent.parent / "client_secrets.json"


def get_youtube_service() -> object:
    """Получает авторизованный YouTube сервис."""
    if not YOUTUBE_AVAILABLE:
        raise RuntimeError("YouTube API библиотеки не установлены. "
                          "Выполни: pip install google-api-python-client google-auth-oauthlib")

    creds = None

    # Загружаем сохранённые токены
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), YOUTUBE_SCOPES)

    # Если токенов нет или они истекли — запускаем OAuth
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_FILE.exists():
                raise RuntimeError(
                    "Файл client_secrets.json не найден!\n"
                    "1. Зайди на https://console.cloud.google.com\n"
                    "2. Создай проект → включи YouTube Data API v3\n"
                    "3. Создай OAuth 2.0 Client ID (Desktop app)\n"
                    "4. Скачай JSON и сохрани как client_secrets.json в корне проекта"
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE), YOUTUBE_SCOPES
            )
            creds = flow.run_local_server(port=8090)

        # Сохраняем токены
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())

    return build("youtube", "v3", credentials=creds)


def upload_to_youtube(video_path: Path, title: str, description: str,
                      tags: list, category_id: str = "22", privacy: str = "private") -> dict:
    """
    Загружает видео на YouTube.
    privacy: 'public', 'private', 'unlisted'
    category_id: 22 = People & Blogs, 24 = Entertainment, 1 = Film & Animation
    """
    service = get_youtube_service()

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags[:30],
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        }
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)

    request = service.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media
    )

    response = request.execute()

    return {
        "video_id": response["id"],
        "url": f"https://youtube.com/watch?v={response['id']}",
        "title": response["snippet"]["title"],
        "status": response["status"]["privacyStatus"],
    }


def is_youtube_configured() -> bool:
    """Проверяет настроен ли YouTube."""
    return CREDENTIALS_FILE.exists() and TOKEN_FILE.exists()


def get_auth_url() -> str:
    """Возвращает URL для начала OAuth авторизации."""
    return "http://localhost:8000/api/youtube/auth"