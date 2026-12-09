import os
import shutil
from pathlib import Path
from datetime import datetime
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

PROJECT_ROOT = Path(__file__).parent.parent

app = FastAPI(title="RedHead publ")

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


@app.get("/")
async def root():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>frontend/index.html not found</h1>")
    return HTMLResponse(content=index_path.read_text(encoding="utf-8"))


@app.post("/api/upload")
async def upload_video(file: UploadFile = File(...)):
    content = await file.read()
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_name = "".join(c for c in file.filename if c.isalnum() or c in '.-_')
    file_path = UPLOADS_DIR / f"{timestamp}_{safe_name}"
    with open(file_path, "wb") as buffer:
        buffer.write(content)
    return {"success": True, "filename": file_path.name, "size": len(content)}


@app.get("/api/videos")
async def list_videos():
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
    raise HTTPException(404, "Video not found")


@app.delete("/api/video/{filename}")
async def delete_video(filename: str):
    for d in [PROCESSED_DIR, UPLOADS_DIR]:
        p = d / filename
        if p.exists():
            p.unlink()
            return {"success": True}
    raise HTTPException(404, "Video not found")


if __name__ == "__main__":
    port = int(os.getenv("PORT", 10000))
    print(f"🚀 RedHead publ running on port {port}")
    uvicorn.run(app, host="0.0.0.0", port=port)