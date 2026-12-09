import os
import json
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

PROJECT_ROOT = Path(__file__).parent.parent

app = FastAPI(title="RedHead publ", version="1.0.0")

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

UPLOADS_DIR = PROJECT_ROOT / "backend" / "uploads"
PROCESSED_DIR = PROJECT_ROOT / "backend" / "processed"
PUBLISHED_DIR = PROJECT_ROOT / "backend" / "published"
THUMBS_DIR = PROJECT_ROOT / "backend" / "thumbnails"
MUSIC_DIR = PROJECT_ROOT / "backend" / "music"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

for d in [UPLOADS_DIR, PROCESSED_DIR, PUBLISHED_DIR, THUMBS_DIR, MUSIC_DIR]:
    d.mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
app.mount("/thumbnails", StaticFiles(directory=str(THUMBS_DIR)), name="thumbnails")


import secrets
from datetime import datetime, timedelta

# ============ АВТОРИЗАЦИЯ ============
ADMIN_CREDENTIALS = {"login": "admin", "password": "admin"}
SESSIONS: dict = {}


def create_session(login: str) -> str:
    """Создаёт новую сессию и возвращает токен."""
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = {
        "login": login,
        "created_at": datetime.now().isoformat(),
        "expires_at": (datetime.now() + timedelta(hours=24)).isoformat(),
    }
    return token


def validate_token(token: str) -> dict:
    """Проверяет токен. Возвращает сессию или None."""
    if not token or token not in SESSIONS:
        return None
    session = SESSIONS[token]
    expires = datetime.fromisoformat(session["expires_at"])
    if datetime.now() > expires:
        del SESSIONS[token]
        return None
    return session


def get_token_from_request(request: Request) -> str:
    """Извлекает токен из заголовка Authorization."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None


def require_auth(request: Request):
    """Проверяет авторизацию. Возвращает сессию или raises HTTPException."""
    token = get_token_from_request(request)
    session = validate_token(token)
    if not session:
        raise HTTPException(status_code=401, detail="Не авторизован")
    return session
    
# ============ СХЕМЫ ============
class LoginReq(BaseModel):
    login: str
    password: str


class ProcessConfig(BaseModel):
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    aspect_ratio: str = "9:16"
    speed: float = 1.0
    music_path: Optional[str] = None
    music_volume: float = 0.35
    music_offset: float = 0.0
    mute_original: bool = False


class PublishReq(BaseModel):
    filename: str
    platform: str
    title: str
    description: str
    hashtags: List[str]


class ScheduleReq(BaseModel):
    video_filename: str
    platform: str
    title: str
    description: str
    hashtags: List[str]
    scheduled_at: str


# ============ СТРАНИЦЫ ============
# ============ МАРШРУТЫ АВТОРИЗАЦИИ ============
@app.post("/api/auth/login")
async def login(req: dict):
    """Вход в систему."""
    login = req.get("login", "")
    password = req.get("password", "")
    
    if login != ADMIN_CREDENTIALS["login"] or password != ADMIN_CREDENTIALS["password"]:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    
    token = create_session(login)
    return {
        "success": True,
        "token": token,
        "login": login,
    }


@app.post("/api/auth/logout")
async def logout(request: Request):
    """Выход из системы."""
    token = get_token_from_request(request)
    if token and token in SESSIONS:
        del SESSIONS[token]
    return {"success": True, "message": "Вы вышли из системы"}


@app.get("/api/auth/me")
async def me(request: Request):
    """Текущий пользователь."""
    session = require_auth(request)
    return {
        "login": session["login"],
        "expires_at": session["expires_at"]
    }

@app.get("/")
async def root():
    p = FRONTEND_DIR / "index.html"
    return HTMLResponse(content=p.read_text(encoding="utf-8")) if p.exists() else HTMLResponse("<h1>Not found</h1>")

# ============ АВТОРИЗАЦИЯ API ============
@app.post("/api/auth/login")
async def login(req: LoginReq):
    if req.login != ADMIN["login"] or req.password != ADMIN["password"]:
        raise HTTPException(401, "Неверный логин или пароль")
    token = create_session(req.login)
    return {"success": True, "token": token, "login": req.login}


@app.post("/api/auth/logout")
async def logout(request: Request):
    token = get_token(request)
    if token and token in SESSIONS:
        del SESSIONS[token]
    return {"success": True}


@app.get("/api/auth/me")
async def me(request: Request):
    s = validate_token(get_token(request))
    if not s:
        raise HTTPException(401, "Не авторизован")
    return {"login": s["login"]}

    @app.get("/login", response_class=HTMLResponse)
async def login_page():
    """Страница входа."""
    login_path = FRONTEND_DIR / "login.html"
    if not login_path.exists():
        return HTMLResponse("<h1>Ошибка: login.html не найден</h1>")
    return HTMLResponse(content=login_path.read_text(encoding="utf-8"))


# ============ ВИДЕО ============
@app.post("/api/upload")
async def upload_video(file: UploadFile = File(...), request: Request = None):
    require_auth(request)
    content = await file.read()
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe = "".join(c for c in file.filename if c.isalnum() or c in '.-_')
    path = UPLOADS_DIR / f"{ts}_{safe}"
    with open(path, "wb") as f:
        f.write(content)
    return {"success": True, "filename": path.name, "size": len(content)}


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
    raise HTTPException(404, "Not found")


@app.delete("/api/video/{filename}")
async def delete_video(filename: str, request: Request):
    require_auth(request)
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            p.unlink()
            return {"success": True}
    raise HTTPException(404, "Not found")


# ============ ОБРАБОТКА ============
@app.post("/api/video/{filename}/process")
async def process_video(filename: str, config: ProcessConfig, request: Request):
    require_auth(request)
    from video_processor import VideoProcessor
    proc = VideoProcessor(PROCESSED_DIR)
    
    input_path = None
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            input_path = p
            break
    if not input_path:
        raise HTTPException(404, "Video not found")
    
    music_path = None
    if config.music_path:
        music_path = MUSIC_DIR / config.music_path
        if not music_path.exists():
            raise HTTPException(400, "Music not found")
    
    try:
        out = proc.process_single(
            input_path=input_path,
            start_time=config.start_time,
            end_time=config.end_time,
            aspect_ratio=config.aspect_ratio,
            speed=config.speed,
            music_path=music_path,
            music_volume=config.music_volume,
            music_offset=config.music_offset,
            mute_original=config.mute_original,
        )
        return {"success": True, "output_filename": out.name}
    except Exception as e:
        raise HTTPException(500, str(e))


# ============ МУЗЫКА ============
@app.post("/api/upload-music")
async def upload_music(file: UploadFile = File(...), request: Request = None):
    require_auth(request)
    content = await file.read()
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe = "".join(c for c in file.filename if c.isalnum() or c in '.-_')
    path = MUSIC_DIR / f"{ts}_{safe}"
    with open(path, "wb") as f:
        f.write(content)
    return {"success": True, "music_id": path.name, "filename": path.name, "size": len(content)}


@app.get("/api/music")
async def list_music(request: Request):
    require_auth(request)
    music = []
    for f in MUSIC_DIR.glob("*"):
        if f.suffix.lower() in ['.mp3', '.wav', '.m4a', '.aac', '.ogg']:
            music.append({"music_id": f.name, "filename": f.name, "size": f.stat().st_size})
    return {"music": music, "count": len(music)}


@app.get("/api/music/{music_id}")
async def get_music(music_id: str):
    p = MUSIC_DIR / music_id
    if not p.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(p, media_type="audio/mpeg")


@app.delete("/api/music/{music_id}")
async def delete_music(music_id: str, request: Request):
    require_auth(request)
    p = MUSIC_DIR / music_id
    if p.exists():
        p.unlink()
        return {"success": True}
    raise HTTPException(404, "Not found")


# ============ ПУБЛИКАЦИЯ ============
@app.post("/api/publish")
async def publish(req: PublishReq, request: Request):
    require_auth(request)
    video_path = None
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / req.filename
        if p.exists():
            video_path = p
            break
    if not video_path:
        raise HTTPException(404, "Video not found")
    
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    pub_dir = PUBLISHED_DIR / f"{ts}_{req.platform}"
    pub_dir.mkdir(parents=True, exist_ok=True)
    
    shutil.copy2(video_path, pub_dir / req.filename)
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
    return {"success": True, "platform": req.platform, "message": f"✅ Опубликовано на {req.platform}"}


# ============ РАСПИСАНИЕ ============
SCHEDULED = []


@app.post("/api/schedule")
async def schedule(req: ScheduleReq, request: Request):
    require_auth(request)
    try:
        scheduled_at = datetime.fromisoformat(req.scheduled_at)
    except:
        raise HTTPException(400, "Invalid date")
    
    video_path = None
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / req.video_filename
        if p.exists():
            video_path = p
            break
    if not video_path:
        raise HTTPException(404, "Video not found")
    
    post = {
        "id": len(SCHEDULED) + 1,
        "video_path": str(video_path),
        "platform": req.platform,
        "title": req.title,
        "description": req.description,
        "hashtags": req.hashtags,
        "scheduled_at": scheduled_at.isoformat(),
        "status": "scheduled",
    }
    SCHEDULED.append(post)
    return {"success": True, "post_id": post["id"], "scheduled_at": scheduled_at.isoformat()}


@app.get("/api/schedule")
async def list_schedule(request: Request):
    require_auth(request)
    return {"posts": SCHEDULED, "count": len(SCHEDULED)}


@app.delete("/api/schedule/{post_id}")
async def cancel_schedule(post_id: int, request: Request):
    require_auth(request)
    global SCHEDULED
    SCHEDULED = [p for p in SCHEDULED if p["id"] != post_id]
    return {"success": True}


# ============ HEALTH ============
@app.get("/api/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}


# ============ ЗАПУСК ============
if __name__ == "__main__":
    port = int(os.getenv("PORT", 10000))
    print(f"🚀 RedHead publ running on port {port}")
    uvicorn.run(app, host="0.0.0.0", port=port)