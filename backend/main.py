"""
RedHead publ - главный файл сервера
"""
import os
import secrets
import shutil
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Optional
from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

from video_processor import VideoProcessor

# ==================== НАСТРОЙКА ПУТЕЙ ====================
PROJECT_ROOT = Path(__file__).parent.parent

app = FastAPI(title="RedHead publ", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOADS_DIR = PROJECT_ROOT / "backend" / "uploads"
PROCESSED_DIR = PROJECT_ROOT / "backend" / "processed"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

for d in [UPLOADS_DIR, PROCESSED_DIR]:
    d.mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

video_processor = VideoProcessor(PROCESSED_DIR)

# ==================== АВТОРИЗАЦИЯ ====================
ADMIN_CREDENTIALS = {"login": "admin", "password": "admin"}
SESSIONS: dict = {}


def create_session(login: str) -> str:
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = {
        "login": login,
        "expires_at": (datetime.now() + timedelta(hours=24)).isoformat(),
    }
    return token


def validate_token(token: str) -> Optional[dict]:
    if not token or token not in SESSIONS:
        return None
    session = SESSIONS[token]
    expires = datetime.fromisoformat(session["expires_at"])
    if datetime.now() > expires:
        del SESSIONS[token]
        return None
    return session


def get_token_from_request(request: Request) -> Optional[str]:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None


def require_auth(request: Request):
    token = get_token_from_request(request)
    session = validate_token(token)
    if not session:
        raise HTTPException(status_code=401, detail="Не авторизован")
    return session


# ==================== СХЕМЫ ====================
class LoginRequest(BaseModel):
    login: str
    password: str


# ==================== МАРШРУТЫ АВТОРИЗАЦИИ ====================
@app.post("/api/auth/login")
async def login(req: LoginRequest):
    if req.login != ADMIN_CREDENTIALS["login"] or req.password != ADMIN_CREDENTIALS["password"]:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = create_session(req.login)
    return {"success": True, "token": token, "login": req.login}


@app.post("/api/auth/logout")
async def logout(request: Request):
    token = get_token_from_request(request)
    if token and token in SESSIONS:
        del SESSIONS[token]
    return {"success": True}


@app.get("/api/auth/me")
async def me(request: Request):
    session = require_auth(request)
    return {"login": session["login"]}


# ==================== СТРАНИЦЫ ====================
@app.get("/", response_class=HTMLResponse)
async def root():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Ошибка: frontend/index.html не найден</h1>")
    return HTMLResponse(content=index_path.read_text(encoding="utf-8"))


@app.get("/login", response_class=HTMLResponse)
async def login_page():
    login_path = FRONTEND_DIR / "login.html"
    if not login_path.exists():
        return HTMLResponse("<h1>Ошибка: login.html не найден</h1>")
    return HTMLResponse(content=login_path.read_text(encoding="utf-8"))


# ==================== ВИДЕО ====================
@app.post("/api/upload")
async def upload_video(file: UploadFile = File(...), request: Request = None):
    require_auth(request)
    content = await file.read()
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_filename = "".join(c for c in file.filename if c.isalnum() or c in '.-_')
    file_path = UPLOADS_DIR / f"{timestamp}_{safe_filename}"
    with open(file_path, "wb") as buffer:
        buffer.write(content)
    return {"success": True, "filename": file_path.name, "size": len(content)}


@app.get("/api/videos")
async def list_videos(request: Request):
    require_auth(request)
    videos = []
    for f in UPLOADS_DIR.glob("*"):
        if f.suffix.lower() in ['.mp4', '.mov', '.avi', '.webm', '.mkv']:
            videos.append({"filename": f.name, "size": f.stat().st_size, "type": "original"})
    for f in PROCESSED_DIR.glob("*"):
        if f.suffix.lower() in ['.mp4', '.mov']:
            videos.append({"filename": f.name, "size": f.stat().st_size, "type": "processed"})
    return {"videos": videos, "count": len(videos)}


@app.get("/api/video/{filename}")
async def get_video(filename: str):
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            return FileResponse(p, media_type="video/mp4")
    raise HTTPException(404, "Видео не найдено")


@app.delete("/api/video/{filename}")
async def delete_video(filename: str, request: Request):
    require_auth(request)
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            p.unlink()
            return {"success": True}
    raise HTTPException(404, "Видео не найдено")


# ==================== ОБРАБОТКА ====================
@app.post("/api/video/{filename}/process")
async def process_video(filename: str, config: dict, request: Request):
    require_auth(request)
    input_path = None
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            input_path = p
            break
    if not input_path:
        raise HTTPException(404, "Видео не найдено")
    
    try:
        output = video_processor.process_single(
            input_path=input_path,
            start_time=config.get("start_time"),
            end_time=config.get("end_time"),
            aspect_ratio=config.get("aspect_ratio", "9:16"),
            speed=config.get("speed", 1.0),
        )
        return {"success": True, "output_filename": output.name}
    except Exception as e:
        raise HTTPException(500, str(e))


# ==================== МОНТАЖ ====================
@app.post("/api/montage")
async def make_montage(
    videos: List[UploadFile] = File(...),
    music: UploadFile = File(None),
    music_volume: float = 0.35,
    keep_original_audio: bool = False,
    request: Request = None,
):
    require_auth(request)
    if len(videos) < 1:
        raise HTTPException(400, "Добавь хотя бы одно видео")
    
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
        raise HTTPException(500, str(e))


# ==================== HEALTH ====================
@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": "1.0.0"}

# ==================== AI МЕТАДАННЫЕ ====================
from ai_metadata import generate_metadata
from platform_validator import get_video_info

@app.post("/api/ai/metadata")
async def api_ai_metadata(req: dict, request: Request):
    require_auth(request)
    filename = req.get("filename")
    platform = req.get("platform", "tiktok")
    
    video_path = None
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            video_path = p
            break
            
    if not video_path:
        raise HTTPException(404, "Видео не найдено")
        
    try:
        info = get_video_info(video_path)
        # Здесь мы вызываем наш генератор
        metadata = generate_metadata(video_path, platform, info)
        return metadata
    except Exception as e:
        raise HTTPException(500, str(e))

# ==================== ПЛАНИРОВЩИК ====================
from database import SessionLocal, ScheduledPost
from scheduler import publish_scheduler

@app.post("/api/schedule")
async def api_schedule_post(req: dict, request: Request):
    require_auth(request)
    
    db = SessionLocal()
    try:
        # Ищем файл
        video_path = None
        for d in [PROCESSED_DIR, UPLOADS_DIR]:
            p = d / req["video_filename"]
            if p.exists():
                video_path = p
                break
                
        if not video_path:
            raise HTTPException(404, "Файл не найден")

        post = ScheduledPost(
            video_path=str(video_path),
            platform=req["platform"],
            title=req["title"],
            description=req["description"],
            hashtags=req["hashtags"],
            scheduled_at=datetime.fromisoformat(req["scheduled_at"].replace('Z', '+00:00'))
        )
        db.add(post)
        db.commit()
        db.refresh(post)
        
        # Добавляем в APScheduler
        publish_scheduler.add_publish_job(post.id, post.scheduled_at)
        
        return {"success": True, "message": f"Публикация #{post.id} запланирована", "id": post.id}
    finally:
        db.close()

@app.get("/api/schedule")
async def api_get_scheduled(request: Request):
    require_auth(request)
    db = SessionLocal()
    try:
        posts = db.query(ScheduledPost).order_by(ScheduledPost.scheduled_at).all()
        return {
            "posts": [
                {
                    "id": p.id,
                    "title": p.title,
                    "platform": p.platform,
                    "hashtags": p.hashtags,
                    "scheduled_at": p.scheduled_at.isoformat(),
                    "status": p.status,
                    "error_message": p.error_message
                } for p in posts
            ]
        }
    finally:
        db.close()

@app.delete("/api/schedule/{post_id}")
async def api_cancel_schedule(post_id: int, request: Request):
    require_auth(request)
    db = SessionLocal()
    try:
        post = db.query(ScheduledPost).filter(ScheduledPost.id == post_id).first()
        if not post:
            raise HTTPException(404, "Не найдено")
        post.status = 'cancelled'
        db.commit()
        publish_scheduler.remove_publish_job(post_id)
        return {"success": True}
    finally:
        db.close()

# ==================== ВАЛИДАЦИЯ ====================
from platform_validator import validate_video

@app.post("/api/video/{filename}/validate")
async def api_validate_video(filename: str, platform: str, request: Request):
    require_auth(request)
    
    video_path = None
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            video_path = p
            break
            
    if not video_path:
        raise HTTPException(404, "Видео не найдено")
        
    info = get_video_info(video_path)
    result = validate_video(info, platform)
    
    # Добавляем инфу о видео в ответ, чтобы фронтенд её показал
    result["video_info"] = {
        "width": info.width, "height": info.height, 
        "duration": info.duration, "aspect_ratio": info.aspect_ratio
    }
    return result
    
# ==================== ЗАПУСК ====================
if __name__ == "__main__":
    port = int(os.getenv("PORT", 10000))
    print(f"\n🚀 RedHead publ запускается...")
    print(f"📍 Адрес: http://0.0.0.0:{port}")
    print(f"📁 Корень: {PROJECT_ROOT}")
    print(f"⏹️  Ctrl+C для остановки\n")
    uvicorn.run("main:app", host="0.0.0.0", port=port)