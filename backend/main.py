"""
RedHead publ — главный файл сервера
AI-powered видео редактор и мультиплатформенная публикация
"""

# ==================== ИМПОРТЫ ====================
import os
import json
import shutil
import secrets
import subprocess
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Optional

from database import SessionLocal, ScheduledPost, TikTokAccount
from scheduler import publish_scheduler
from tiktok_api import tiktok_api
from apscheduler.triggers.date import DateTrigger
from datetime import datetime, timedelta

from fastapi import FastAPI, UploadFile, File, HTTPException, Form, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
import uvicorn

# Локальные модули
from video_processor import VideoProcessor

# Опциональные модули (если нет — работаем без них)
try:
    from platform_validator import get_video_info, validate_video, get_all_platforms
    HAS_VALIDATOR = True
except ImportError:
    HAS_VALIDATOR = False

try:
    from ai_metadata import generate_metadata
    HAS_AI = True
except ImportError:
    HAS_AI = False

try:
    from youtube_publisher import upload_to_youtube, is_youtube_configured
    HAS_YOUTUBE = True
except ImportError:
    HAS_YOUTUBE = False

try:
    from tiktok_publisher import generate_quick_publish_package
    HAS_TIKTOK = True
except ImportError:
    HAS_TIKTOK = False

try:
    import yt_dlp
    HAS_YTDLP = True
except ImportError:
    HAS_YTDLP = False


# ==================== НАСТРОЙКА ПУТЕЙ ====================
PROJECT_ROOT = Path(__file__).parent.parent
load_dotenv(dotenv_path=PROJECT_ROOT / ".env")

# Директории проекта
UPLOADS_DIR = PROJECT_ROOT / "uploads"
PROCESSED_DIR = PROJECT_ROOT / "processed"
PUBLISHED_DIR = PROJECT_ROOT / "published"
THUMBS_DIR = PROJECT_ROOT / "thumbnails"
MUSIC_DIR = PROJECT_ROOT / "music"
LOGS_DIR = PROJECT_ROOT / "logs"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

for directory in [UPLOADS_DIR, PROCESSED_DIR, PUBLISHED_DIR,
                  THUMBS_DIR, MUSIC_DIR, LOGS_DIR]:
    directory.mkdir(exist_ok=True)


# ==================== ПРИЛОЖЕНИЕ ====================
app = FastAPI(
    title="RedHead publ",
    description="AI-powered видео редактор и мультиплатформенная публикация",
    version="0.6.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Статика
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
app.mount("/thumbnails", StaticFiles(directory=str(THUMBS_DIR)), name="thumbnails")

# Процессор видео
video_processor = VideoProcessor(PROCESSED_DIR)


# ==================== АВТОРИЗАЦИЯ ====================
ADMIN_CREDENTIALS = {"login": "admin", "password": "admin"}
ACTIVE_SESSIONS: dict = {}
SESSION_LIFETIME_HOURS = 24


def create_session(login: str) -> str:
    """Создаёт новую сессию и возвращает токен."""
    token = secrets.token_urlsafe(32)
    ACTIVE_SESSIONS[token] = {
        "login": login,
        "created_at": datetime.now().isoformat(),
        "expires_at": (datetime.now() + timedelta(hours=SESSION_LIFETIME_HOURS)).isoformat(),
    }
    return token


def validate_token(token: Optional[str]) -> Optional[dict]:
    """Проверяет токен. Возвращает сессию или None."""
    if not token:
        return None
    session = ACTIVE_SESSIONS.get(token)
    if not session:
        return None
    expires = datetime.fromisoformat(session["expires_at"])
    if datetime.now() > expires:
        del ACTIVE_SESSIONS[token]
        return None
    return session


def get_token_from_request(request: Request) -> Optional[str]:
    """Извлекает токен из заголовка Authorization."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None


def require_auth(request: Request) -> dict:
    """Проверяет авторизацию. Возвращает сессию или raises HTTPException."""
    token = get_token_from_request(request)
    session = validate_token(token)
    if not session:
        raise HTTPException(status_code=401, detail="Не авторизован")
    return session


def cleanup_expired_sessions():
    """Удаляет просроченные сессии."""
    expired = [
        t for t, s in ACTIVE_SESSIONS.items()
        if datetime.now() > datetime.fromisoformat(s["expires_at"])
    ]
    for t in expired:
        del ACTIVE_SESSIONS[t]


# ==================== PYDANTIC СХЕМЫ ====================

class SchedulePostRequest(BaseModel):
    video_filename: str
    platform: str
    title: str
    description: str
    hashtags: List[str]
    scheduled_at: str  # ISO формат: "2026-12-10T15:30:00"


class TikTokCallbackRequest(BaseModel):
    code: str
    state: str

class LoginRequest(BaseModel):
    login: str
    password: str


class ProcessConfig(BaseModel):
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    aspect_ratio: str = "9:16"
    music_path: Optional[str] = None
    music_volume: float = 0.35
    music_offset: float = 0.0
    mute_original: bool = False


class AIMetadataRequest(BaseModel):
    filename: str
    platform: str


class PublishRequest(BaseModel):
    filename: str
    platform: str
    title: str
    description: str
    hashtags: List[str]


class YouTubePublishRequest(BaseModel):
    filename: str
    title: str
    description: str
    hashtags: List[str]
    privacy: str = "private"
    category_id: str = "22"


# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
def find_video_path(filename: str) -> Path:
    """Ищет видео в processed, потом в uploads."""
    for directory in [PROCESSED_DIR, UPLOADS_DIR]:
        path = directory / filename
        if path.exists():
            return path
    raise HTTPException(status_code=404, detail="Видео не найдено")


def get_dir_size(path: Path) -> int:
    """Считает размер папки в байтах."""
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def count_files(path: Path, extensions: Optional[List[str]] = None) -> int:
    """Считает файлы в папке, опционально фильтруя по расширениям."""
    if not path.exists():
        return 0
    count = 0
    for f in path.glob("*"):
        if f.is_file():
            if extensions is None or f.suffix.lower() in extensions:
                count += 1
    return count


# ==================== МАРШРУТЫ: АВТОРИЗАЦИЯ ====================
@app.post("/api/auth/login")
async def login(req: LoginRequest):
    """Вход в систему."""
    if req.login != ADMIN_CREDENTIALS["login"] or req.password != ADMIN_CREDENTIALS["password"]:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = create_session(req.login)
    return {
        "success": True,
        "token": token,
        "login": req.login,
        "expires_at": ACTIVE_SESSIONS[token]["expires_at"]
    }


@app.post("/api/auth/logout")
async def logout(request: Request):
    """Выход из системы."""
    token = get_token_from_request(request)
    if token and token in ACTIVE_SESSIONS:
        del ACTIVE_SESSIONS[token]
    return {"success": True, "message": "Вы вышли из системы"}


@app.get("/api/auth/me")
async def me(request: Request):
    """Информация о текущем пользователе."""
    session = require_auth(request)
    return {
        "login": session["login"],
        "created_at": session["created_at"],
        "expires_at": session["expires_at"]
    }


# ==================== МАРШРУТЫ: СТРАНИЦЫ ====================
@app.get("/", response_class=HTMLResponse)
async def root():
    """Главная страница — всегда отдаём index.html. Проверка авторизации в JS."""
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Ошибка: frontend/index.html не найден</h1>")
    return HTMLResponse(content=index_path.read_text(encoding="utf-8"))


@app.get("/login", response_class=HTMLResponse)
async def login_page():
    """Страница входа."""
    login_path = FRONTEND_DIR / "login.html"
    if not login_path.exists():
        return HTMLResponse("<h1>Ошибка: login.html не найден</h1>")
    return HTMLResponse(content=login_path.read_text(encoding="utf-8"))


# ==================== МАРШРУТЫ: TOOLBAR ====================
@app.get("/api/toolbar/stats")
async def toolbar_stats(request: Request):
    """Статистика для toolbar."""
    require_auth(request)
    return {
        "uploads": {
            "count": count_files(UPLOADS_DIR, ['.mp4', '.mov', '.avi', '.webm', '.mkv']),
            "size": get_dir_size(UPLOADS_DIR)
        },
        "processed": {
            "count": count_files(PROCESSED_DIR, ['.mp4', '.mov']),
            "size": get_dir_size(PROCESSED_DIR)
        },
        "published": {
            "count": count_files(PUBLISHED_DIR),
            "size": get_dir_size(PUBLISHED_DIR)
        },
        "thumbnails": {
            "count": count_files(THUMBS_DIR, ['.jpg', '.png']),
            "size": get_dir_size(THUMBS_DIR)
        },
        "total_size": (
            get_dir_size(UPLOADS_DIR) + get_dir_size(PROCESSED_DIR) +
            get_dir_size(PUBLISHED_DIR) + get_dir_size(THUMBS_DIR)
        ),
        "sessions": len(ACTIVE_SESSIONS),
        "server_time": datetime.now().isoformat(),
    }


@app.post("/api/toolbar/clear")
async def toolbar_clear(folder: str, request: Request):
    """Очистить папку."""
    require_auth(request)
    allowed = {
        "uploads": UPLOADS_DIR,
        "processed": PROCESSED_DIR,
        "published": PUBLISHED_DIR,
        "thumbnails": THUMBS_DIR,
        "logs": LOGS_DIR,
    }
    if folder not in allowed:
        raise HTTPException(status_code=400, detail=f"Неизвестная папка: {folder}")

    target = allowed[folder]
    count = 0
    for f in target.glob("*"):
        if f.is_file():
            f.unlink()
            count += 1
        elif f.is_dir():
            shutil.rmtree(f)
            count += 1
    return {"success": True, "folder": folder, "deleted": count}


@app.get("/api/toolbar/api-list")
async def toolbar_api_list(request: Request):
    """Список всех API endpoints."""
    require_auth(request)
    routes = []
    for route in app.routes:
        if hasattr(route, "methods") and hasattr(route, "path"):
            for method in route.methods:
                routes.append({
                    "method": method,
                    "path": route.path,
                    "name": getattr(route, "name", ""),
                })
    return {"routes": routes, "count": len(routes)}


@app.post("/api/toolbar/restart")
async def toolbar_restart(request: Request):
    """Очистить кэш превью."""
    require_auth(request)
    for f in THUMBS_DIR.glob("*"):
        f.unlink(missing_ok=True)
    return {"success": True, "message": "Кэш превью очищен"}


# ==================== МАРШРУТЫ: ВИДЕО ====================
@app.post("/api/upload")
async def upload_video(file: UploadFile = File(...), request: Request = None):
    """Загрузка видео."""
    require_auth(request)
    allowed_types = ["video/mp4", "video/quicktime", "video/x-msvideo", "video/webm"]
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail=f"Неподдерживаемый тип: {file.content_type}")

    content = await file.read()
    if len(content) > 500 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Файл слишком большой (макс. 500MB)")

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_filename = "".join(c for c in file.filename if c.isalnum() or c in '.-_')
    file_path = UPLOADS_DIR / f"{timestamp}_{safe_filename}"

    with open(file_path, "wb") as buffer:
        buffer.write(content)

    return {
        "success": True,
        "filename": file_path.name,
        "path": str(file_path),
        "size": len(content),
        "status": "uploaded"
    }


@app.get("/api/videos")
async def list_videos(request: Request):
    """Список всех видео."""
    require_auth(request)
    videos = []
    for f in UPLOADS_DIR.glob("*"):
        if f.suffix.lower() in ['.mp4', '.mov', '.avi', '.webm', '.mkv']:
            videos.append({
                "filename": f.name,
                "size": f.stat().st_size,
                "type": "original",
                "created_at": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
            })
    for f in PROCESSED_DIR.glob("*"):
        if f.suffix.lower() in ['.mp4', '.mov']:
            videos.append({
                "filename": f.name,
                "size": f.stat().st_size,
                "type": "processed",
                "created_at": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
            })
    videos.sort(key=lambda x: x["created_at"], reverse=True)
    return {"videos": videos, "count": len(videos)}


@app.get("/api/video/{filename}")
async def get_video(filename: str):
    """Отдать видеофайл (без авторизации — нужно для тега <video>)."""
    path = find_video_path(filename)
    return FileResponse(path, media_type="video/mp4", filename=filename)


@app.delete("/api/video/{filename}")
async def delete_video(filename: str, request: Request):
    """Удалить видео."""
    require_auth(request)
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            p.unlink()
            thumb = THUMBS_DIR / f"{Path(filename).stem}.jpg"
            if thumb.exists():
                thumb.unlink()
            return {"success": True, "message": "Видео удалено"}
    raise HTTPException(status_code=404, detail="Видео не найдено")


@app.get("/api/video/{filename}/info")
async def video_info(filename: str, request: Request):
    """Метаданные видео."""
    require_auth(request)
    if not HAS_VALIDATOR:
        raise HTTPException(500, "Модуль platform_validator не установлен")
    path = find_video_path(filename)
    try:
        info = get_video_info(path)
        return {
            "filename": filename,
            "duration": info.duration,
            "width": info.width,
            "height": info.height,
            "fps": info.fps,
            "aspect_ratio": info.aspect_ratio,
            "aspect_category": info.aspect_category,
            "has_audio": info.has_audio,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/video/{filename}/thumbnail")
async def get_thumbnail(filename: str):
    """Превью-кадр видео (без авторизации — для тега <img>)."""
    stem = Path(filename).stem
    thumb_path = THUMBS_DIR / f"{stem}.jpg"
    if thumb_path.exists():
        return FileResponse(thumb_path, media_type="image/jpeg")

    try:
        path = find_video_path(filename)
        if HAS_VALIDATOR:
            info = get_video_info(path)
            seek = min(1.0, info.duration / 3) if info.duration > 0 else 0.5
        else:
            seek = 0.5
    except Exception:
        seek = 0.5

    cmd = [
        "ffmpeg", "-y", "-ss", str(seek),
        "-i", str(path),
        "-vframes", "1",
        "-vf", "scale=360:-1",
        "-q:v", "3",
        str(thumb_path)
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=30)
        if res.returncode != 0 or not thumb_path.exists():
            raise RuntimeError("ffmpeg thumbnail failed")
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="FFmpeg не найден")

    return FileResponse(thumb_path, media_type="image/jpeg")


@app.get("/api/video/{filename}/storyboard")
async def get_storyboard(filename: str, request: Request):
    """Раскадровка видео."""
    require_auth(request)
    path = find_video_path(filename)
    try:
        frames = video_processor.generate_storyboard(path, num_frames=20)
        return {"frames": frames, "count": len(frames)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== МАРШРУТЫ: ОБРАБОТКА ====================
@app.post("/api/video/{filename}/process")
async def process_video(filename: str, config: ProcessConfig, request: Request):
    """Обработать видео (обрезка, формат, музыка)."""
    require_auth(request)
    input_path = find_video_path(filename)

    music_path = None
    if config.music_path:
        music_path = MUSIC_DIR / config.music_path
        if not music_path.exists():
            raise HTTPException(status_code=400, detail=f"Музыка не найдена: {config.music_path}")

    try:
        output = video_processor.process_single(
            input_path=input_path,
            start_time=config.start_time,
            end_time=config.end_time,
            aspect_ratio=config.aspect_ratio,
            music_path=music_path,
            music_volume=config.music_volume,
            music_offset=config.music_offset,
            mute_original=config.mute_original,
        )
        return {"success": True, "output_filename": output.name}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== МАРШРУТЫ: МУЗЫКА ====================
@app.post("/api/upload-music")
async def upload_music(file: UploadFile = File(...), request: Request = None):
    """Загрузка музыкального файла."""
    require_auth(request)
    allowed_types = ["audio/mpeg", "audio/mp3", "audio/wav", "audio/mp4", "audio/aac", "audio/x-m4a", "audio/ogg"]
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail=f"Неподдерживаемый аудиоформат: {file.content_type}")

    content = await file.read()
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Файл слишком большой (макс. 100MB)")

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_name = "".join(c for c in file.filename if c.isalnum() or c in '.-_')
    file_path = MUSIC_DIR / f"{timestamp}_{safe_name}"

    with open(file_path, "wb") as buffer:
        buffer.write(content)

    return {
        "success": True,
        "music_id": file_path.name,
        "filename": file_path.name,
        "size": len(content)
    }


@app.get("/api/music")
async def list_music(request: Request):
    """Список загруженной музыки."""
    require_auth(request)
    music_files = []
    for f in MUSIC_DIR.glob("*"):
        if f.suffix.lower() in ['.mp3', '.wav', '.m4a', '.aac', '.ogg']:
            music_files.append({
                "music_id": f.name,
                "filename": f.name,
                "size": f.stat().st_size,
                "created_at": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
            })
    music_files.sort(key=lambda x: x["created_at"], reverse=True)
    return {"music": music_files, "count": len(music_files)}


@app.get("/api/music/{music_id}")
async def get_music(music_id: str):
    """Отдать музыкальный файл."""
    path = MUSIC_DIR / music_id
    if not path.exists():
        raise HTTPException(status_code=404, detail="Музыка не найдена")
    return FileResponse(path, media_type="audio/mpeg", filename=music_id)


@app.delete("/api/music/{music_id}")
async def delete_music(music_id: str, request: Request):
    """Удалить музыкальный файл."""
    require_auth(request)
    path = MUSIC_DIR / music_id
    if path.exists():
        path.unlink()
        return {"success": True}
    raise HTTPException(status_code=404, detail="Музыка не найдена")


@app.post("/api/youtube-audio")
async def download_youtube_audio(req: dict, request: Request):
    """Скачать аудио с YouTube по ссылке."""
    require_auth(request)
    if not HAS_YTDLP:
        raise HTTPException(500, "yt-dlp не установлен")

    url = req.get("url", "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL не указан")
    if "youtube.com" not in url and "youtu.be" not in url:
        raise HTTPException(status_code=400, detail="Поддерживаются только ссылки на YouTube")

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    output_template = str(MUSIC_DIR / f"yt_{timestamp}_%(title).50s.%(ext)s")

    try:
        ydl_opts = {
            'format': 'bestaudio/best',
            'outtmpl': output_template,
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }],
            'quiet': True,
            'no_warnings': True,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get('title', 'Unknown')
            duration = info.get('duration', 0)

        downloaded = list(MUSIC_DIR.glob(f"yt_{timestamp}_*.mp3"))
        if not downloaded:
            raise RuntimeError("Файл не был сохранён")

        music_file = downloaded[0]
        return {
            "success": True,
            "music_id": music_file.name,
            "title": title,
            "duration": duration,
            "size": music_file.stat().st_size
        }
    except yt_dlp.utils.DownloadError as e:
        raise HTTPException(status_code=400, detail=f"Ошибка скачивания: {str(e)[:200]}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка: {str(e)[:200]}")


# ==================== МАРШРУТЫ: ВАЛИДАЦИЯ ====================
@app.post("/api/video/{filename}/validate")
async def validate_for_platform(filename: str, platform: str, request: Request):
    """Проверить соответствие видео требованиям платформы."""
    require_auth(request)
    if not HAS_VALIDATOR:
        raise HTTPException(500, "Модуль platform_validator не установлен")

    path = find_video_path(filename)
    try:
        info = get_video_info(path)
        result = validate_video(info, platform)
        result["video_info"] = {
            "duration": info.duration,
            "width": info.width,
            "height": info.height,
            "fps": info.fps,
            "aspect_ratio": info.aspect_ratio,
            "aspect_category": info.aspect_category,
        }
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/platforms")
async def list_platforms(request: Request):
    """Список доступных платформ."""
    require_auth(request)
    if not HAS_VALIDATOR:
        return {"platforms": []}
    return {"platforms": get_all_platforms()}


# ==================== МАРШРУТЫ: AI ====================
@app.post("/api/ai/metadata")
async def generate_ai_metadata(req: AIMetadataRequest, request: Request):
    """AI генерация title, description, hashtags по содержимому видео."""
    require_auth(request)
    if not HAS_AI:
        raise HTTPException(500, "Модуль ai_metadata не установлен")

    path = find_video_path(req.filename)
    try:
        info = get_video_info(path)
        meta = generate_metadata(path, req.platform, info)
        return meta
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== МАРШРУТЫ: ПУБЛИКАЦИЯ ====================
@app.post("/api/publish")
async def publish_video(req: PublishRequest, request: Request):
    """Быстрая публикация (копирует видео + метаданные в published/)."""
    require_auth(request)
    path = find_video_path(req.filename)

    # Валидация если есть модуль
    if HAS_VALIDATOR:
        try:
            info = get_video_info(path)
            validation = validate_video(info, req.platform)
            if not validation["valid"]:
                raise HTTPException(400, {
                    "message": "Видео не соответствует платформе",
                    "errors": validation["errors"],
                    "suggestions": validation["suggestions"],
                })
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # Сохраняем в published/
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pub_dir = PUBLISHED_DIR / f"{stamp}_{req.platform}"
    pub_dir.mkdir(parents=True, exist_ok=True)

    target = pub_dir / req.filename
    shutil.copy2(path, target)

    (pub_dir / "metadata.json").write_text(
        json.dumps({
            "platform": req.platform,
            "title": req.title,
            "description": req.description,
            "hashtags": req.hashtags,
            "published_at": datetime.now().isoformat(),
        }, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    return {
        "success": True,
        "platform": req.platform,
        "published_path": str(target),
        "message": f"✅ Опубликовано на {req.platform}",
    }


@app.get("/api/youtube/status")
async def youtube_status(request: Request):
    """Проверяет настроен ли YouTube API."""
    require_auth(request)
    if not HAS_YOUTUBE:
        return {"configured": False, "reason": "youtube_publisher не установлен"}
    return {
        "configured": is_youtube_configured(),
        "credentials_exist": (PROJECT_ROOT / "client_secrets.json").exists(),
        "token_exist": (PROJECT_ROOT / "youtube_token.json").exists(),
    }


@app.post("/api/publish/youtube")
async def publish_to_youtube(req: YouTubePublishRequest, request: Request):
    """Реальная публикация на YouTube через API."""
    require_auth(request)
    if not HAS_YOUTUBE:
        raise HTTPException(500, "YouTube API не установлен")

    path = find_video_path(req.filename)
    try:
        result = upload_to_youtube(
            video_path=path,
            title=req.title,
            description=req.description,
            tags=req.hashtags,
            category_id=req.category_id,
            privacy=req.privacy,
        )
        return {"success": True, "platform": "youtube", **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка публикации: {str(e)}")


# ==================== МАРШРУТЫ: MONTAGE ====================
@app.post("/api/montage")
async def make_montage(
    videos: List[UploadFile] = File(...),
    music: UploadFile = File(None),
    music_volume: float = Form(0.35),
    keep_original_audio: bool = Form(False),
    request: Request = None,
):
    """Монтаж нескольких видео в одно + музыка."""
    require_auth(request)
    if len(videos) < 1:
        raise HTTPException(status_code=400, detail="Добавь хотя бы одно видео")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    work = UPLOADS_DIR / f"montage_{stamp}"
    work.mkdir(exist_ok=True)

    paths = []
    for v in videos:
        p = work / v.filename
        with open(p, "wb") as f:
            f.write(await v.read())
        paths.append(p)

    music_path = None
    if music and music.filename:
        music_path = work / music.filename
        with open(music_path, "wb") as f:
            f.write(await music.read())

    try:
        out = video_processor.montage(
            video_paths=paths,
            music_path=music_path,
            music_volume=music_volume,
            keep_original_audio=keep_original_audio,
        )
        for p in paths:
            p.unlink(missing_ok=True)
        if music_path:
            music_path.unlink(missing_ok=True)
        work.rmdir()
        return {"success": True, "output_filename": out.name}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== HEALTH CHECK ====================
@app.get("/api/health")
async def health_check():
    """Проверка работоспособности."""
    return {
        "status": "ok",
        "version": "0.6.0",
        "modules": {
            "validator": HAS_VALIDATOR,
            "ai": HAS_AI,
            "youtube": HAS_YOUTUBE,
            "yt_dlp": HAS_YTDLP,
        },
        "timestamp": datetime.now().isoformat()
    }

# ==================== TIKTOK OAUTH ====================
@app.get("/api/tiktok/auth")
async def tiktok_auth(request: Request):
    """Начинает OAuth авторизацию TikTok."""
    require_auth(request)
    if not tiktok_api.is_configured():
        raise HTTPException(500, "TikTok API не настроен. Добавь TIKTOK_CLIENT_KEY в .env")
    
    auth_url = tiktok_api.get_auth_url(state="redhead_auth")
    return {"auth_url": auth_url}


@app.get("/api/tiktok/callback")
async def tiktok_callback(code: str, state: str):
    """Callback после OAuth авторизации TikTok."""
    try:
        token_data = tiktok_api.exchange_code_for_token(code)
        
        access_token = token_data['access_token']
        refresh_token = token_data.get('refresh_token', '')
        expires_in = token_data.get('expires_in', 7200)
        
        # Получаем информацию о пользователе
        user_info = tiktok_api.get_user_info(access_token)
        username = user_info.get('display_name', 'Unknown')
        
        # Сохраняем в БД
        db = SessionLocal()
        try:
            # Удаляем старый аккаунт если есть
            db.query(TikTokAccount).delete()
            
            account = TikTokAccount(
                username=username,
                access_token=access_token,
                refresh_token=refresh_token,
                token_expires_at=datetime.utcnow() + timedelta(seconds=expires_in)
            )
            db.add(account)
            db.commit()
            
            return HTMLResponse("""
                <html>
                <head><title>TikTok подключён</title></head>
                <body style="font-family:Arial; text-align:center; padding:50px;">
                    <h1>✅ TikTok аккаунт подключён!</h1>
                    <p>Пользователь: <strong>{username}</strong></p>
                    <p>Можешь закрыть это окно и вернуться на сайт.</p>
                    <script>setTimeout(() => window.close(), 3000);</script>
                </body>
                </html>
            """.format(username=username))
        finally:
            db.close()
    
    except Exception as e:
        return HTMLResponse(f"<h1>❌ Ошибка авторизации</h1><p>{str(e)}</p>")


@app.get("/api/tiktok/account")
async def get_tiktok_account(request: Request):
    """Информация о подключённом TikTok аккаунте."""
    require_auth(request)
    db = SessionLocal()
    try:
        account = db.query(TikTokAccount).first()
        if account:
            return {
                "connected": True,
                "username": account.username,
                "token_expires_at": account.token_expires_at.isoformat()
            }
        return {"connected": False}
    finally:
        db.close()


@app.delete("/api/tiktok/account")
async def disconnect_tiktok(request: Request):
    """Отключить TikTok аккаунт."""
    require_auth(request)
    db = SessionLocal()
    try:
        db.query(TikTokAccount).delete()
        db.commit()
        return {"success": True}
    finally:
        db.close()


# ==================== SCHEDULED POSTS ====================
@app.post("/api/schedule")
async def schedule_post(req: SchedulePostRequest, request: Request):
    """Запланировать публикацию."""
    require_auth(request)
    
    # Парсим время
    try:
        scheduled_at = datetime.fromisoformat(req.scheduled_at)
    except ValueError:
        raise HTTPException(400, "Неверный формат времени. Используй ISO: 2026-12-10T15:30:00")
    
    if scheduled_at <= datetime.utcnow():
        raise HTTPException(400, "Время публикации должно быть в будущем")
    
    # Находим видео
    video_path = find_video_path(req.video_filename)
    
    # Создаём запись в БД
    db = SessionLocal()
    try:
        post = ScheduledPost(
            video_path=str(video_path),
            platform=req.platform,
            title=req.title,
            description=req.description,
            hashtags=req.hashtags,
            scheduled_at=scheduled_at,
            status='scheduled'
        )
        db.add(post)
        db.commit()
        db.refresh(post)
        
        # Добавляем в планировщик
        publish_scheduler.add_publish_job(post.id, scheduled_at)
        
        return {
            "success": True,
            "post_id": post.id,
            "scheduled_at": scheduled_at.isoformat(),
            "message": f"✅ Публикация запланирована на {scheduled_at.strftime('%d.%m.%Y %H:%M')}"
        }
    finally:
        db.close()


@app.get("/api/schedule")
async def list_scheduled_posts(request: Request):
    """Список запланированных публикаций."""
    require_auth(request)
    db = SessionLocal()
    try:
        posts = db.query(ScheduledPost).order_by(ScheduledPost.scheduled_at.desc()).all()
        return {
            "posts": [
                {
                    "id": p.id,
                    "video_path": p.video_path,
                    "platform": p.platform,
                    "title": p.title,
                    "scheduled_at": p.scheduled_at.isoformat(),
                    "status": p.status,
                    "error_message": p.error_message,
                    "published_at": p.published_at.isoformat() if p.published_at else None,
                }
                for p in posts
            ],
            "count": len(posts)
        }
    finally:
        db.close()


@app.delete("/api/schedule/{post_id}")
async def cancel_scheduled_post(post_id: int, request: Request):
    """Отменить запланированную публикацию."""
    require_auth(request)
    db = SessionLocal()
    try:
        post = db.query(ScheduledPost).filter(ScheduledPost.id == post_id).first()
        if not post:
            raise HTTPException(404, "Публикация не найдена")
        
        if post.status != 'scheduled':
            raise HTTPException(400, f"Нельзя отменить публикацию со статусом: {post.status}")
        
        post.status = 'cancelled'
        db.commit()
        
        # Удаляем из планировщика
        publish_scheduler.remove_publish_job(post_id)
        
        return {"success": True, "message": "Публикация отменена"}
    finally:
        db.close()


@app.get("/api/scheduler/jobs")
async def list_scheduler_jobs(request: Request):
    """Список активных задач планировщика."""
    require_auth(request)
    return {"jobs": publish_scheduler.get_scheduled_jobs()}
    
# ==================== ЗАПУСК ====================
if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    debug = os.getenv("DEBUG", "true").lower() == "true"

    print(f"\n🦊 RedHead publ запускается...")
    print(f"📍 Адрес: http://localhost:{port}")
    print(f"🔐 Логин: admin / Пароль: admin")
    print(f"📁 Корень: {PROJECT_ROOT}")
    print(f"📁 Uploads: {UPLOADS_DIR}")
    print(f"📁 Processed: {PROCESSED_DIR}")
    print(f"📁 Music: {MUSIC_DIR}")
    print(f"🔧 Debug: {debug}")
    print(f"⏹️  Ctrl+C для остановки\n")

    uvicorn.run("main:app", host=host, port=port, reload=debug)