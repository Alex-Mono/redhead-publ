"""
AI генерация метаданных ТОЛЬКО по содержимому видео.
Имя файла игнорируется — анализируем пиксели.
"""
import random
from pathlib import Path
from platform_validator import VideoInfo

try:
    import cv2
    import numpy as np
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False


def analyze_visual(video_path: Path, num_samples: int = 12) -> dict:
    default = {
        "brightness": 128.0, "saturation": 80.0, "hue": 60.0,
        "motion": 20.0, "faces": 0, "warmth": 0.5,
        "scene_changes": 0, "green_ratio": 0.0, "blue_ratio": 0.0,
        "red_ratio": 0.0, "dark_ratio": 0.0, "bright_ratio": 0.0,
    }
    if not CV2_AVAILABLE:
        return default

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return default

    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 100
    indices = np.linspace(0, max(total - 1, 0), num_samples, dtype=int)

    brightness, saturation, hue = [], [], []
    motion, green_r, blue_r, red_r = [], [], [], []
    dark_r, bright_r = [], []
    faces = 0
    prev = None
    scene_changes = 0

    cascade = None
    try:
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(cascade_path)
    except Exception:
        pass

    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ret, frame = cap.read()
        if not ret:
            continue

        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        brightness.append(float(np.mean(hsv[:, :, 2])))
        saturation.append(float(np.mean(hsv[:, :, 1])))
        hue.append(float(np.mean(hsv[:, :, 0])))

        h = hsv[:, :, 0]
        s = hsv[:, :, 1]
        v = hsv[:, :, 2]
        mask_colored = (s > 60) & (v > 60)
        total_px = max(mask_colored.sum(), 1)

        green_mask = ((h >= 35) & (h <= 85)) & mask_colored
        blue_mask = ((h >= 90) & (h <= 130)) & mask_colored
        red_mask = (((h <= 15) | (h >= 165)) & mask_colored)
        dark_mask = (v < 60)
        bright_mask = (v > 200)

        green_r.append(float(green_mask.sum() / total_px))
        blue_r.append(float(blue_mask.sum() / total_px))
        red_r.append(float(red_mask.sum() / total_px))
        dark_r.append(float(dark_mask.sum() / gray.size))
        bright_r.append(float(bright_mask.sum() / gray.size))

        if prev is not None:
            diff = float(np.mean(cv2.absdiff(frame, prev)))
            motion.append(diff)
            if diff > 35:
                scene_changes += 1

        if cascade is not None:
            detected = cascade.detectMultiScale(gray, 1.3, 5)
            faces = max(faces, len(detected))

        prev = frame

    cap.release()

    def avg(lst, d=0.0):
        return float(np.mean(lst)) if lst else d

    avg_h = avg(hue, 60)
    warmth = 1.0 if (avg_h < 30 or avg_h > 160) else 0.3

    return {
        "brightness": avg(brightness, 128),
        "saturation": avg(saturation, 80),
        "hue": avg_h,
        "motion": avg(motion, 20),
        "faces": faces,
        "warmth": warmth,
        "scene_changes": scene_changes,
        "green_ratio": avg(green_r, 0),
        "blue_ratio": avg(blue_r, 0),
        "red_ratio": avg(red_r, 0),
        "dark_ratio": avg(dark_r, 0),
        "bright_ratio": avg(bright_r, 0),
    }


def infer_topic(video_info: VideoInfo, v: dict) -> str:
    scores = {t: 0.0 for t in [
        "travel", "food", "fitness", "tech", "beauty",
        "comedy", "nature", "music", "pets", "tutorial", "general"
    ]}

    if v["warmth"] > 0.7: scores["travel"] += 2
    if v["saturation"] > 100: scores["travel"] += 1.5
    if v["scene_changes"] >= 3: scores["travel"] += 2
    if 80 < v["brightness"] < 200: scores["travel"] += 1
    if v["green_ratio"] > 0.15 and v["blue_ratio"] > 0.1: scores["travel"] += 1.5

    if v["red_ratio"] > 0.15 and v["warmth"] > 0.8: scores["food"] += 2.5
    if v["saturation"] > 130: scores["food"] += 1.5
    if v["faces"] == 0: scores["food"] += 1
    if 100 < v["brightness"] < 180: scores["food"] += 1

    if v["motion"] > 40: scores["fitness"] += 2.5
    if 1 <= v["faces"] <= 2: scores["fitness"] += 1.5
    if v["brightness"] > 120: scores["fitness"] += 1
    if v["scene_changes"] >= 2: scores["fitness"] += 1

    if v["blue_ratio"] > 0.2 and v["warmth"] < 0.4: scores["tech"] += 2.5
    if v["saturation"] < 70: scores["tech"] += 1.5
    if v["motion"] < 20: scores["tech"] += 1
    if v["dark_ratio"] > 0.3: scores["tech"] += 1.5

    if v["faces"] == 1: scores["beauty"] += 2
    if v["brightness"] > 160: scores["beauty"] += 2
    if 60 < v["saturation"] < 130: scores["beauty"] += 1
    if v["warmth"] > 0.6: scores["beauty"] += 1

    if v["faces"] >= 2: scores["comedy"] += 2.5
    if v["motion"] > 30: scores["comedy"] += 2
    if v["scene_changes"] >= 3: scores["comedy"] += 1.5
    if 100 < v["brightness"] < 180: scores["comedy"] += 1

    if v["green_ratio"] > 0.25: scores["nature"] += 2.5
    if v["blue_ratio"] > 0.25: scores["nature"] += 2
    if v["motion"] < 15: scores["nature"] += 2
    if v["faces"] == 0: scores["nature"] += 1.5
    if v["scene_changes"] <= 1: scores["nature"] += 1

    if v["motion"] > 35 and v["dark_ratio"] > 0.4: scores["music"] += 2.5
    if v["saturation"] > 100 and v["faces"] <= 1: scores["music"] += 1.5

    if 1 <= v["faces"] <= 2 and v["warmth"] > 0.7: scores["pets"] += 2
    if v["motion"] < 25 and v["faces"] >= 1: scores["pets"] += 1.5

    if v["faces"] == 1 and v["scene_changes"] >= 2: scores["tutorial"] += 2
    if v["motion"] < 20 and 100 < v["brightness"] < 180: scores["tutorial"] += 1.5

    scores["general"] = 0.5
    return max(scores, key=scores.get)


TITLE_POOL = {
    "tiktok": {
        "travel": ["Этот закат сразит тебя 🔥", "Место, где хочется остаться", "Куда сбежать на выходные ✈️", "Я нашёл рай 🌴", "Природа, которая лечит"],
        "food": ["Рецепт за 30 секунд 🍳", "Так вкусно — не оторваться!", "Готовлю как шеф 👨‍🍳", "Этот соус — бомба 🔥", "Попробуй и не пожалеешь"],
        "fitness": ["3 упражнения — и ты в форме 💪", "Тренировка без инвентаря", "Это изменит твоё тело", "Секрет кубиков пресса", "10 минут — и результат"],
        "tech": ["Лайфхак, который сэкономит час ⚡", "Я был в шоке от этого", "Секрет, о котором молчат 🤫", "Это нужно каждому", "Почему я раньше не знал?"],
        "beauty": ["Макияж за 5 минут ✨", "Этот трюк изменит всё", "Секрет идеальной кожи", "Бьюти-лайфхак дня", "Я в восторге от результата"],
        "comedy": ["Смотри до конца 😂", "Не смог удержаться от смеха", "Это нужно каждому", "Когда друг сказал...", "POV: ты и твои друзья"],
        "nature": ["Тишина, которую ты заслужил 🌿", "Место силы", "Природа, которая вдохновляет", "Этот вид — бесценен", "Утеки от суеты"],
        "music": ["Этот бит не отпускает 🎵", "Включи на полную громкость", "Музыка для души", "Трек дня 🔥", "Звук, который лечит"],
        "pets": ["Самый милый момент дня 🐾", "Он это сделал 😍", "Кто тут самый красивый?", "Лапа дня", "Мой питомец — гений"],
        "tutorial": ["Как это сделать за минуту 💡", "Инструкция, которая работает", "Просто и понятно", "Раз, два — и готово", "Секрет мастера"],
        "general": ["Этот момент изменит всё 🔥", "Не верь своим глазам 👀", "Смотри до конца", "Я в шоке", "Это нужно каждому"],
    },
    "youtube_shorts": {
        "travel": ["Путешествие, которое вдохновит", "Куда поехать в 2026", "Место мечты", "Закат, ради которого стоит жить"],
        "food": ["Блюдо за 60 секунд", "Рецепт, который покорит", "Готовим вместе", "Секрет идеального вкуса"],
        "fitness": ["Тренировка за минуту", "Упражнение дня", "Фитнес без зала", "Секрет формы"],
        "tech": ["Техно-лайфхак", "Гаджет, который нужен", "Обзор за секунды", "Секрет технологий"],
        "beauty": ["Бьюти-секрет", "Макияж за минуту", "Уход, который работает", "Секрет красоты"],
        "comedy": ["Смешной момент", "Прикол дня", "Коротко и смешно", "Смотри до конца"],
        "nature": ["Красота природы", "Закат, который лечит", "Тишина и покой", "Место силы"],
        "music": ["Минута музыки", "Хит дня", "Вайб на минуту", "Трек который зацепил"],
        "pets": ["Милые питомцы", "Смешной кот", "Лапа дня", "Питомец мечты"],
        "tutorial": ["Как сделать за минуту", "Быстрый урок", "Совет дня", "Секрет мастера"],
        "general": ["Коротко о главном", "Смотри до конца", "Это нужно знать", "Секрет, который открыли"],
    },
    "youtube": {
        "travel": ["Полный гид по путешествиям", "Как спланировать поездку мечты", "Топ мест, которые изменят тебя", "Секреты путешественников"],
        "food": ["Рецепт, который покорит всех", "Готовим как шеф: пошагово", "Секреты идеального блюда", "Кухня, которую ты полюбишь"],
        "fitness": ["Программа тренировок для новичков", "Как получить форму мечты", "Тренировка без зала: полный гайд", "Секреты фитнеса раскрыты"],
        "tech": ["Полный обзор технологий", "Как это работает: подробно", "Секреты, о которых молчат", "Техно-разбор дня"],
        "beauty": ["Урок макияжа: полный разбор", "Секреты идеальной кожи", "Бьюти-гайд для всех", "Красота без фильтров"],
        "comedy": ["Лучшие моменты: подборка", "Смешно и точно", "Юмор, который лечит", "Подборка лучших приколов"],
        "nature": ["Природа в деталях", "Путешествие в мир красоты", "Тишина, которая вдохновляет", "Самые красивые места"],
        "music": ["Музыка, которая лечит душу", "Плейлист для настроения", "Хиты, которые зацепили", "Звуки, которые вдохновляют"],
        "pets": ["Милые моменты с питомцами", "Питомцы, которые покорят", "Самые смешные животные", "Мир глазами питомца"],
        "tutorial": ["Полный курс: с нуля до профи", "Как освоить за час", "Инструкция, которая работает", "Урок, который изменит всё"],
        "general": ["Всё, что нужно знать", "Полный разбор темы", "Секреты, которые изменят тебя", "Главное в одном видео"],
    },
}


DESC_POOL = {
    "tiktok": {
        "travel": "Природа, которая вдохновляет 🌍 Смотри до конца!",
        "food": "Рецепт, который покорит тебя с первой ложки 🍳",
        "fitness": "Тренировка, которая реально работает 💪",
        "tech": "Лайфхак, о котором молчат все 🤫",
        "beauty": "Секрет, который изменит твой уход ✨",
        "comedy": "Смех, который ты заслужил 😂",
        "nature": "Тишина, которая лечит душу 🌿",
        "music": "Звук, который не отпускает 🎵",
        "pets": "Милота, которая растопит сердце 🐾",
        "tutorial": "Просто и понятно — за минуту 💡",
        "general": "Момент, который изменит всё 🔥",
    },
    "youtube_shorts": {
        "travel": "Коротко о путешествиях, которые вдохновляют.",
        "food": "Рецепт за минуту — попробуй сам!",
        "fitness": "Быстрая тренировка для каждого.",
        "tech": "Техно-лайфхак, который пригодится.",
        "beauty": "Бьюти-секрет в одном видео.",
        "comedy": "Смешной момент, который разрядит.",
        "nature": "Красота природы за 60 секунд.",
        "music": "Трек дня — включи и кайфуй.",
        "pets": "Милый питомец в коротком видео.",
        "tutorial": "Быстрый урок — всё понятно.",
        "general": "Коротко о главном — смотри до конца.",
    },
    "youtube": {
        "travel": "Полный гид по путешествиям: что смотреть, куда ехать, как сэкономить.",
        "food": "Пошаговый рецепт с секретами шефа. Готовим вкусно и просто.",
        "fitness": "Полная программа тренировок с объяснением каждого упражнения.",
        "tech": "Подробный обзор технологий: как работает и зачем нужно.",
        "beauty": "Урок с разбором всех этапов. Подходит для новичков.",
        "comedy": "Подборка лучших моментов. Смотри до конца!",
        "nature": "Красота природы в деталях. Релакс и вдохновение.",
        "music": "Музыкальный разбор с историей и интересными фактами.",
        "pets": "Самые милые моменты с питомцами. Поднимет настроение.",
        "tutorial": "Полный курс с примерами. Освоишь за один просмотр.",
        "general": "Разбор темы со всех сторон. Полезно для каждого.",
    },
}


def generate_title(video_info: VideoInfo, topic: str, platform: str) -> str:
    pool = TITLE_POOL.get(platform, {}).get(topic, [])
    if not pool:
        pool = TITLE_POOL.get(platform, {}).get("general", ["Видео"])
    title = random.choice(pool)
    return title[:60]


def generate_description(video_info: VideoInfo, v: dict, topic: str, platform: str) -> str:
    base = DESC_POOL.get(platform, {}).get(topic, "Смотри до конца!")
    dur = int(video_info.duration)
    mins, secs = divmod(dur, 60)
    dur_str = f"{mins}:{secs:02d}" if mins else f"{secs}с"

    if platform == "youtube":
        extras = f" ⏱️ {dur_str} | {video_info.width}×{video_info.height}"
    elif platform in ("tiktok", "youtube_shorts"):
        extras = f" • {dur_str}"
    else:
        extras = ""

    result = base + extras
    return result[:180]


def generate_hashtags(platform: str, topic: str, count: int = 6) -> list:
    base = {
        "tiktok": ["fyp", "viral", "foryou", "trending"],
        "youtube_shorts": ["shorts", "viral", "trending", "youtubeshorts"],
        "youtube": ["youtube", "video", "subscribe", "new"],
    }[platform]

    topic_tags = {
        "travel": ["travel", "wanderlust", "adventure", "explore"],
        "food": ["food", "recipe", "cooking", "yummy"],
        "fitness": ["fitness", "gym", "workout", "health"],
        "tech": ["tech", "coding", "gadgets", "ai"],
        "beauty": ["beauty", "makeup", "skincare", "style"],
        "comedy": ["funny", "comedy", "lol", "humor"],
        "nature": ["nature", "relax", "peaceful", "scenery"],
        "music": ["music", "vibes", "song", "dance"],
        "pets": ["pets", "cute", "animals", "dog", "cat"],
        "tutorial": ["tutorial", "howto", "learn", "tips"],
        "general": ["video", "content", "creator", "viral"],
    }.get(topic, ["video"])

    result = topic_tags + base
    seen, unique = set(), []
    for h in result:
        if h not in seen:
            seen.add(h)
            unique.append(h)
    return unique[:count]


def generate_metadata(video_path: Path, platform: str, video_info: VideoInfo) -> dict:
    """Полная генерация метаданных. Имя файла НЕ используется."""
    v = analyze_visual(video_path)
    topic = infer_topic(video_info, v)

    title = generate_title(video_info, topic, platform)
    description = generate_description(video_info, v, topic, platform)
    hashtags = generate_hashtags(platform, topic)

    return {
        "title": title,
        "description": description,
        "hashtags": hashtags,
        "topic": topic,
        "platform": platform,
        "visual_analysis": {
            "brightness": round(v["brightness"], 1),
            "saturation": round(v["saturation"], 1),
            "motion": round(v["motion"], 1),
            "faces": v["faces"],
            "scene_changes": v["scene_changes"],
            "warmth": round(v["warmth"], 2),
        }
    }