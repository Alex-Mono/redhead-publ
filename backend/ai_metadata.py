"""
AI генерация метаданных.
Использует ОБЛАЧНУЮ модель Google Gemini (gemini-2.0-flash / gemini-1.5-flash).
Если API недоступен или ключ не задан — откат на эвристику OpenCV.
"""
import base64
import json
import os
import random
from pathlib import Path
from platform_validator import VideoInfo

# --- Импорт Gemini SDK ---
try:
    from google import genai
    from google.genai import types
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

try:
    import cv2
    import numpy as np
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False

# ==================== НАСТРОЙКИ GEMINI ====================
GEMINI_API_KEY = os.getenv("AQ.Ab8RN6KHDtUAK3ySpyFpd3v1daPiAf4VSqXsV_m8Zls9_tFpMg", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")


# ==================== РАБОТА С КАДРАМИ ====================
def extract_frames_base64(video_path: Path, num_frames: int = 3) -> list:
    """Извлекает N равномерно распределённых кадров и кодирует в base64."""
    if not CV2_AVAILABLE:
        return []

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []

    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    indices = np.linspace(0, max(total - 1, 0), num_frames, dtype=int)

    frames_b64 = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ret, frame = cap.read()
        if not ret:
            continue

        # Уменьшаем до 720px — API быстрее и дешевле, информации достаточно
        h, w = frame.shape[:2]
        if w > 720:
            scale = 720 / w
            frame = cv2.resize(frame, (int(w * scale), int(h * scale)))

        _, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        frames_b64.append(base64.b64encode(buffer).decode("utf-8"))

    cap.release()
    return frames_b64


# ==================== ПРОВЕРКА ДОСТУПНОСТИ ====================
def is_gemini_available() -> bool:
    """Проверяет, задан ли API-ключ и установлен ли SDK."""
    return GEMINI_AVAILABLE and bool(GEMINI_API_KEY)


# ==================== ГЕНЕРАЦИЯ ЧЕРЕЗ GEMINI ====================
PLATFORM_NAMES = {
    "tiktok": "TikTok",
    "youtube_shorts": "YouTube Shorts",
    "youtube": "YouTube",
}


def generate_with_gemini(frames_b64: list, platform: str, video_info: VideoInfo) -> dict | None:
    """Отправляет кадры в Gemini и парсит JSON-ответ."""
    if not frames_b64:
        return None

    dur = int(video_info.duration)
    mins, secs = divmod(dur, 60)
    dur_str = f"{mins}:{secs:02d}" if mins else f"{secs}с"
    platform_name = PLATFORM_NAMES.get(platform, platform)

    system_prompt = "Ты профессиональный SMM-менеджер. Ты анализируешь кадры из видео и придумываешь вирусный контент для соцсетей. Отвечай ТОЛЬКО валидным JSON."

    user_text = f"""Проанализируй эти кадры из видео и придумай контент для платформы {platform_name}.

Характеристики видео:
- Длительность: {dur_str}
- Разрешение: {video_info.width}×{video_info.height}
- Формат: {video_info.aspect_ratio}

Ответь СТРОГО валидным JSON следующей структуры:
{{
  "title": "Короткий вирусный заголовок до 60 символов, с эмодзи",
  "description": "Цепляющее описание до 150 символов",
  "hashtags": ["тег1", "тег2", "тег3", "тег4", "тег5"],
  "topic": "travel"
}}

Правила:
- topic строго одно из: travel, food, fitness, tech, beauty, comedy, nature, music, pets, tutorial, general
- hashtags — на английском, БЕЗ знака #, релевантные содержимому
- Заголовок должен вызывать эмоции и провоцировать клик
- Ответ — ТОЛЬКО JSON, ничего кроме JSON"""

    try:
        client = genai.Client(api_key=GEMINI_API_KEY)

        # Формируем содержимое: текст + изображения
        contents = [user_text]
        for b64 in frames_b64:
            contents.append(
                types.Part.from_bytes(
                    data=base64.b64decode(b64),
                    mime_type="image/jpeg"
                )
            )

        # Определяем схему для строгого JSON
        response_schema = {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING"},
                "description": {"type": "STRING"},
                "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
                "topic": {"type": "STRING"},
            },
            "required": ["title", "description", "hashtags", "topic"],
        }

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.85,
                max_output_tokens=400,
                response_mime_type="application/json",
                response_schema=response_schema,
            ),
        )

        # SDK сразу возвращает распарсенный объект, если задана схема
        parsed = response.parsed
        if parsed is None:
            # На случай, если парсинг не удался, пробуем распарсить текст
            text = response.text.strip()
            start = text.find("{")
            end = text.rfind("}") + 1
            if start >= 0 and end > start:
                text = text[start:end]
            parsed = json.loads(text)

        # Валидация полей
        title = (parsed.get("title") or "").strip()
        if not title:
            return None

        hashtags = parsed.get("hashtags") or []
        if not isinstance(hashtags, list):
            hashtags = []
        hashtags = [
            str(h).lstrip("#").strip()
            for h in hashtags
            if str(h).strip()
        ][:8]

        topic = parsed.get("topic", "general")
        valid_topics = {
            "travel", "food", "fitness", "tech", "beauty", "comedy",
            "nature", "music", "pets", "tutorial", "general",
        }
        if topic not in valid_topics:
            topic = "general"

        return {
            "title": title[:60],
            "description": (parsed.get("description") or "")[:180],
            "hashtags": hashtags,
            "topic": topic,
        }

    except Exception as e:
        print(f"⚠️ Gemini API error: {e}")
        return None


# ==================== РЕЗЕРВНАЯ ЭВРИСТИКА (старая логика) ====================
# ... (Блок с analyze_visual, infer_topic, TITLE_POOL, DESC_POOL,
#      generate_hashtags_fallback, generate_metadata_fallback остается БЕЗ ИЗМЕНЕНИЙ.
#      Скопируй его из предыдущей версии файла) ...

# ==================== ГЛАВНАЯ ФУНКЦИЯ ====================
def generate_metadata(video_path: Path, platform: str, video_info: VideoInfo) -> dict:
    """
    Генерирует метаданные.
    1. Пробует Google Gemini (если задан ключ и установлен SDK).
    2. Если API не отвечает — откат на эвристику.
    """
    if is_gemini_available():
        print(f"🤖 Gemini доступен, используем модель: {GEMINI_MODEL}")
        frames = extract_frames_base64(video_path, num_frames=3)
        if frames:
            result = generate_with_gemini(frames, platform, video_info)
            if result:
                print(f"✅ Gemini сгенерировал: {result['title']}")
                return {
                    "title": result["title"],
                    "description": result["description"],
                    "hashtags": result["hashtags"],
                    "topic": result["topic"],
                    "engine": f"gemini:{GEMINI_MODEL}",
                }
            print("⚠️ Gemini не вернул валидный ответ, откат на эвристику")
        else:
            print("⚠️ Не удалось извлечь кадры, откат на эвристику")
    else:
        print("⚠️ GEMINI_API_KEY не задан или SDK не установлен, откат на эвристику")

    return generate_metadata_fallback(video_path, platform, video_info)