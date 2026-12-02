"""
TikTok Factory - главный файл сервера
"""

import os
import shutil
from pathlib import Path
from datetime import datetime
from typing import List

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import uvicorn

# ==================== НАСТРОЙКА ПУТЕЙ ====================
# ВАЖНО: PROJECT_ROOT - это корень проекта (на уровень выше backend/)
PROJECT_ROOT = Path(__file__).parent.parent

# Загружаем .env из корня проекта
load_dotenv(dotenv_path=PROJECT_ROOT / ".env")

# Создаём приложение FastAPI
app = FastAPI(
    title="TikTok Factory",
    description="AI-powered video editing and publishing",
    version="0.1.0"
)

# Разрешаем CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Пути к папкам (в корне проекта, а не в backend!)
UPLOADS_DIR = PROJECT_ROOT / "uploads"
PROCESSED_DIR = PROJECT_ROOT / "processed"
LOGS_DIR = PROJECT_ROOT / "logs"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

UPLOADS_DIR.mkdir(exist_ok=True)
PROCESSED_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)

# Монтируем статические файлы
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


# ==================== МАРШРУТЫ ====================

@app.get("/", response_class=HTMLResponse)
async def root():
    """Главная страница"""
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Ошибка: frontend/index.html не найден</h1>")
    return HTMLResponse(content=index_path.read_text(encoding="utf-8"))


@app.post("/api/upload")
async def upload_video(file: UploadFile = File(...)):
    """Загрузка видео"""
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
async def list_videos():
    """Список всех видео"""
    videos = []
    
    for f in UPLOADS_DIR.glob("*"):
        if f.suffix.lower() in ['.mp4', '.mov', '.avi', '.webm', '.mkv']:
            videos.append({
                "filename": f.name,
                "path": str(f),
                "size": f.stat().st_size,
                "type": "original",
                "created_at": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
            })
    
    for f in PROCESSED_DIR.glob("*"):
        if f.suffix.lower() in ['.mp4', '.mov']:
            videos.append({
                "filename": f.name,
                "path": str(f),
                "size": f.stat().st_size,
                "type": "processed",
                "created_at": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
            })
    
    videos.sort(key=lambda x: x["created_at"], reverse=True)
    return {"videos": videos, "count": len(videos)}


@app.get("/api/video/{filename}")
async def get_video(filename: str):
    """Получить видеофайл"""
    processed_path = PROCESSED_DIR / filename
    if processed_path.exists():
        return FileResponse(processed_path, media_type="video/mp4", filename=filename)
    
    uploads_path = UPLOADS_DIR / filename
    if uploads_path.exists():
        return FileResponse(uploads_path, media_type="video/mp4", filename=filename)
    
    raise HTTPException(status_code=404, detail="Видео не найдено")


@app.delete("/api/video/{filename}")
async def delete_video(filename: str):
    """Удалить видео"""
    processed_path = PROCESSED_DIR / filename
    if processed_path.exists():
        processed_path.unlink()
        return {"success": True, "message": "Видео удалено"}
    
    uploads_path = UPLOADS_DIR / filename
    if uploads_path.exists():
        uploads_path.unlink()
        return {"success": True, "message": "Видео удалено"}
    
    raise HTTPException(status_code=404, detail="Видео не найдено")


@app.get("/api/health")
async def health_check():
    """Проверка работоспособности"""
    return {
        "status": "ok",
        "version": "0.1.0",
        "timestamp": datetime.now().isoformat()
    }


# ==================== ЗАПУСК ====================

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    debug = os.getenv("DEBUG", "true").lower() == "true"
    
    print(f"\n🚀 TikTok Factory запускается...")
    print(f"📍 Адрес: http://localhost:{port}")
    print(f"📁 Корень проекта: {PROJECT_ROOT}")
    print(f"📁 Uploads: {UPLOADS_DIR}")
    print(f"📁 Processed: {PROCESSED_DIR}")
    print(f"🔧 Debug режим: {debug}")
    print(f"⏹️  Для остановки нажми Ctrl+C\n")
    
    uvicorn.run(
        "main:app",
        host=host,
        port=port,
        reload=debug
    )